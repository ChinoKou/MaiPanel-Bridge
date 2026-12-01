"""基于 SQLAlchemy 2.0 ORM 与 SQLite WAL 的插件异步状态和业务配置持久化存储。"""

import asyncio
import secrets
from pathlib import Path
from time import time

from pydantic import ValidationError
from sqlalchemy import Engine, delete, func, select
from sqlalchemy.orm import Session, sessionmaker

from ..core.config import BridgeSettings, TunnelFlags
from ..core.peer_uri import normalize_peer_list
from .models import (
    AuthorizedDeviceOrm,
    AuthorizedDeviceRecord,
    BinaryIntegrityManifestOrm,
    BinaryIntegrityRecord,
    BridgeIdentityOrm,
    BridgeIdentityRecord,
    BridgeSettingsOrm,
    ConfiguredPeerOrm,
    PeerSelectionRecord,
    PublicNodeDirectorySnapshot,
    PublicNodeOrm,
    PublicNodeRow,
    PublicNodeSyncMetaOrm,
)
from .schema import initialize_database_engine


def _is_valid_hex_key(raw: str, expected_len: int) -> bool:
    if len(raw) != expected_len:
        return False
    try:
        bytes.fromhex(raw)
    except ValueError:
        return False
    return True


def _device_orm_to_record(row: AuthorizedDeviceOrm) -> AuthorizedDeviceRecord:
    return AuthorizedDeviceRecord(
        device_id=row.device_id,
        device_name=row.device_name,
        public_key_spki_b64=row.public_key_spki_b64,
        created_at=float(row.created_at),
        last_seen_at=float(row.last_seen_at),
        revoked=bool(row.revoked),
        session_version=max(1, int(row.session_version)),
    )


def _public_node_orm_to_row(row: PublicNodeOrm) -> PublicNodeRow:
    return PublicNodeRow(
        address=row.address,
        node_id=int(row.node_id),
        name=row.name,
        version=row.version,
        description=row.description,
        allow_relay=bool(row.allow_relay),
        is_online=bool(row.is_online),
        load_available=bool(row.load_available),
        current_connections=int(row.current_connections),
        max_connections=int(row.max_connections),
        uptime_24h=float(row.uptime_24h) if row.uptime_24h is not None else None,
        uptime_30d=float(row.uptime_30d) if row.uptime_30d is not None else None,
        tags=row.tags,
        secure_mode=bool(row.secure_mode),
        original_index=int(row.original_index),
        response_time_ms=int(row.response_time_ms) if row.response_time_ms is not None else None,
    )


def _public_node_row_to_orm(node: PublicNodeRow) -> PublicNodeOrm:
    return PublicNodeOrm(
        address=node.address,
        node_id=node.node_id,
        name=node.name,
        version=node.version,
        description=node.description,
        allow_relay=node.allow_relay,
        is_online=node.is_online,
        load_available=node.load_available,
        current_connections=node.current_connections,
        max_connections=node.max_connections,
        uptime_24h=node.uptime_24h,
        uptime_30d=node.uptime_30d,
        tags=node.tags,
        secure_mode=node.secure_mode,
        original_index=node.original_index,
        response_time_ms=node.response_time_ms,
    )


class BridgeStateStore:
    """使用宿主授予 data_dir 下的 SQLite WAL 文件以 SQLAlchemy ORM 持久化全部插件状态与配置。"""

    def __init__(self, database_path: Path) -> None:
        self.database_path = database_path
        self._engine: Engine | None = None
        self._session_factory: sessionmaker[Session] | None = None
        self._lock = asyncio.Lock()
        self._closed = False

    async def open(self) -> None:
        """按需打开数据库并初始化表结构。"""
        async with self._lock:
            await self._ensure_open_locked()

    async def close(self) -> None:
        """释放数据库引擎连接池并标记为已关闭。"""
        async with self._lock:
            engine = self._engine
            self._engine = None
            self._session_factory = None
            self._closed = True
            if engine is not None:
                await asyncio.to_thread(engine.dispose)

    async def load_or_create_identity(self, *, now: float | None = None) -> BridgeIdentityRecord:
        """读取或首次生成隧道网络身份并原子落盘。"""
        current_time = time() if now is None else now
        async with self._lock:
            factory = await self._ensure_open_locked()
            return await asyncio.to_thread(self._load_or_create_identity_sync, factory, current_time)

    async def save_identity_cert_binding(
        self,
        *,
        cert_overlay_host: str,
        cert_sni_host: str,
        now: float | None = None,
    ) -> None:
        """更新当前证书绑定的主机参数。"""
        updated_at = time() if now is None else now
        async with self._lock:
            factory = await self._ensure_open_locked()
            await asyncio.to_thread(
                self._save_identity_cert_binding_sync,
                factory,
                cert_overlay_host,
                cert_sni_host,
                updated_at,
            )

    async def list_devices(self) -> list[AuthorizedDeviceRecord]:
        """按创建时间倒序读取全部已登记设备。"""
        async with self._lock:
            factory = await self._ensure_open_locked()
            return await asyncio.to_thread(self._list_devices_sync, factory)

    async def upsert_device(self, record: AuthorizedDeviceRecord) -> AuthorizedDeviceRecord:
        """新增或更新单台已授权设备记录；重配已有设备时自动递增 session_version。"""
        async with self._lock:
            factory = await self._ensure_open_locked()
            return await asyncio.to_thread(self._upsert_device_sync, factory, record)

    async def touch_device_last_seen(self, device_id: str, last_seen_at: float) -> None:
        """更新指定设备的最近活跃时间戳。"""
        async with self._lock:
            factory = await self._ensure_open_locked()
            await asyncio.to_thread(self._touch_device_last_seen_sync, factory, device_id, last_seen_at)

    async def set_device_authorized(self, device_id: str, authorized: bool) -> bool:
        """设置指定设备的授权状态；关闭授权时在同一事务内递增 session_version。"""
        async with self._lock:
            factory = await self._ensure_open_locked()
            return await asyncio.to_thread(self._set_device_authorized_sync, factory, device_id, authorized)

    async def bump_device_session_version(self, device_id: str) -> int | None:
        """递增指定设备的 session_version 使其历史会话密文立即失效，返回新版本号。"""
        async with self._lock:
            factory = await self._ensure_open_locked()
            return await asyncio.to_thread(self._bump_device_session_version_sync, factory, device_id)

    async def rename_device(self, device_id: str, device_name: str) -> bool:
        """更新插件端管理的设备显示名称。"""
        async with self._lock:
            factory = await self._ensure_open_locked()
            return await asyncio.to_thread(self._rename_device_sync, factory, device_id, device_name)

    async def revoke_device(self, device_id: str) -> bool:
        """将指定设备标记为未授权状态并返回是否命中记录。"""
        return await self.set_device_authorized(device_id, False)

    async def remove_device(self, device_id: str) -> bool:
        """删除指定设备记录并返回是否实际删除。"""
        return await self.remove_devices([device_id]) > 0

    async def remove_devices(self, device_ids: list[str]) -> int:
        """批量删除指定设备记录并返回实际删除条数。"""
        cleaned = [item.strip() for item in device_ids if item.strip()]
        if not cleaned:
            return 0
        async with self._lock:
            factory = await self._ensure_open_locked()
            return await asyncio.to_thread(self._remove_devices_sync, factory, cleaned)

    async def load_peer_selection(self) -> PeerSelectionRecord | None:
        """读取持久化的节点选择；表为空时返回 None。"""
        async with self._lock:
            factory = await self._ensure_open_locked()
            return await asyncio.to_thread(self._load_peer_selection_sync, factory)

    async def save_peer_selection(
        self,
        selected_peers: list[str],
        custom_peers: list[str],
        *,
        now: float | None = None,
    ) -> PeerSelectionRecord:
        """原子替换 configured_peers 表中的公共节点与自定义节点选择。"""
        updated_at = time() if now is None else now
        cleaned_selected = normalize_peer_list(selected_peers)
        cleaned_custom = [addr for addr in normalize_peer_list(custom_peers) if addr not in cleaned_selected]
        async with self._lock:
            factory = await self._ensure_open_locked()
            await asyncio.to_thread(
                self._save_peer_selection_sync,
                factory,
                cleaned_selected,
                cleaned_custom,
                updated_at,
            )
        return PeerSelectionRecord(
            selected_peers=cleaned_selected,
            custom_peers=cleaned_custom,
            updated_at=updated_at,
        )

    async def load_settings(self) -> BridgeSettings:
        """读取业务配置；首次使用或字段校验异常时返回默认配置。"""
        async with self._lock:
            factory = await self._ensure_open_locked()
            return await asyncio.to_thread(self._load_settings_sync, factory)

    async def save_settings(self, settings: BridgeSettings, *, now: float | None = None) -> BridgeSettings:
        """原子落盘完整业务配置到独立列。"""
        updated_at = time() if now is None else now
        validated = BridgeSettings.model_validate(settings.model_dump())
        async with self._lock:
            factory = await self._ensure_open_locked()
            await asyncio.to_thread(self._save_settings_sync, factory, validated, updated_at)
        return validated

    async def load_public_nodes(self) -> PublicNodeDirectorySnapshot | None:
        """读取 public_nodes 表与同步元数据。"""
        async with self._lock:
            factory = await self._ensure_open_locked()
            return await asyncio.to_thread(self._load_public_nodes_sync, factory)

    async def seed_public_nodes_if_empty(
        self,
        *,
        nodes: list[PublicNodeRow],
        now: float | None = None,
    ) -> bool:
        """当 public_nodes 表为空时写入内建节点列表；已有记录则跳过。"""
        updated_at = time() if now is None else now
        async with self._lock:
            factory = await self._ensure_open_locked()
            inserted = await asyncio.to_thread(
                self._seed_public_nodes_if_empty_sync,
                factory,
                nodes,
                updated_at,
            )
            return inserted > 0

    async def replace_public_nodes(
        self,
        *,
        nodes: list[PublicNodeRow],
        server_info: str,
        fetched_at: float,
        now: float | None = None,
    ) -> None:
        """在同一事务中用最新拉取的目录节点全量替换 public_nodes 表并更新同步元数据。"""
        updated_at = time() if now is None else now
        async with self._lock:
            factory = await self._ensure_open_locked()
            await asyncio.to_thread(
                self._replace_public_nodes_sync,
                factory,
                nodes,
                server_info,
                fetched_at,
                updated_at,
            )

    async def load_binary_integrity_manifest(self) -> dict[str, BinaryIntegrityRecord]:
        """读取全部已登记的 EasyTier 二进制与运行库完整性清单。"""
        async with self._lock:
            factory = await self._ensure_open_locked()
            return await asyncio.to_thread(self._load_binary_integrity_manifest_sync, factory)

    async def replace_binary_integrity_manifest(self, records: list[BinaryIntegrityRecord]) -> None:
        """在同一事务中全量替换 EasyTier 二进制与运行库完整性清单。"""
        async with self._lock:
            factory = await self._ensure_open_locked()
            await asyncio.to_thread(self._replace_binary_integrity_manifest_sync, factory, records)

    async def _ensure_open_locked(self) -> sessionmaker[Session]:
        if self._closed:
            raise RuntimeError("插件状态存储已关闭")
        if self._session_factory is None:
            engine = await asyncio.to_thread(initialize_database_engine, self.database_path)
            self._engine = engine
            self._session_factory = sessionmaker(bind=engine, expire_on_commit=False)
        return self._session_factory

    @staticmethod
    def _load_or_create_identity_sync(factory: sessionmaker[Session], now: float) -> BridgeIdentityRecord:
        with factory() as session:
            row = session.get(BridgeIdentityOrm, 1)
            if row is not None and _is_valid_hex_key(row.net_id_hex, 32) and _is_valid_hex_key(row.net_secret_hex, 64):
                if not _is_valid_hex_key(row.session_master_key_hex, 64):
                    row.session_master_key_hex = secrets.token_hex(32)
                    row.updated_at = now
                    session.commit()
                return BridgeIdentityRecord(
                    net_id_hex=row.net_id_hex,
                    net_secret_hex=row.net_secret_hex,
                    cert_overlay_host=row.cert_overlay_host,
                    cert_sni_host=row.cert_sni_host,
                    updated_at=float(row.updated_at),
                    session_master_key_hex=row.session_master_key_hex,
                )

            identity = BridgeIdentityRecord(
                net_id_hex=secrets.token_hex(16),
                net_secret_hex=secrets.token_hex(32),
                cert_overlay_host="",
                cert_sni_host="",
                updated_at=now,
                session_master_key_hex=secrets.token_hex(32),
            )
            session.merge(
                BridgeIdentityOrm(
                    singleton_id=1,
                    net_id_hex=identity.net_id_hex,
                    net_secret_hex=identity.net_secret_hex,
                    cert_overlay_host=identity.cert_overlay_host,
                    cert_sni_host=identity.cert_sni_host,
                    session_master_key_hex=identity.session_master_key_hex,
                    updated_at=identity.updated_at,
                )
            )
            session.commit()
            return identity

    @staticmethod
    def _save_identity_cert_binding_sync(
        factory: sessionmaker[Session],
        cert_overlay_host: str,
        cert_sni_host: str,
        updated_at: float,
    ) -> None:
        with factory() as session:
            row = session.get(BridgeIdentityOrm, 1)
            if row is not None:
                row.cert_overlay_host = cert_overlay_host
                row.cert_sni_host = cert_sni_host
                row.updated_at = updated_at
                session.commit()

    @staticmethod
    def _list_devices_sync(factory: sessionmaker[Session]) -> list[AuthorizedDeviceRecord]:
        with factory() as session:
            rows = session.scalars(select(AuthorizedDeviceOrm).order_by(AuthorizedDeviceOrm.created_at.desc())).all()
            return [_device_orm_to_record(row) for row in rows]

    @staticmethod
    def _upsert_device_sync(
        factory: sessionmaker[Session],
        record: AuthorizedDeviceRecord,
    ) -> AuthorizedDeviceRecord:
        with factory() as session:
            existing = session.get(AuthorizedDeviceOrm, record.device_id)
            if existing is None:
                entity = AuthorizedDeviceOrm(
                    device_id=record.device_id,
                    device_name=record.device_name,
                    public_key_spki_b64=record.public_key_spki_b64,
                    created_at=record.created_at,
                    last_seen_at=record.last_seen_at,
                    revoked=record.revoked,
                    session_version=max(1, record.session_version),
                )
                session.add(entity)
                session.commit()
                return _device_orm_to_record(entity)

            existing.device_name = record.device_name
            existing.public_key_spki_b64 = record.public_key_spki_b64
            existing.last_seen_at = record.last_seen_at
            existing.revoked = record.revoked
            existing.session_version = max(1, int(existing.session_version)) + 1
            session.commit()
            return _device_orm_to_record(existing)

    @staticmethod
    def _touch_device_last_seen_sync(factory: sessionmaker[Session], device_id: str, last_seen_at: float) -> None:
        with factory() as session:
            row = session.get(AuthorizedDeviceOrm, device_id)
            if row is not None:
                row.last_seen_at = last_seen_at
                session.commit()

    @staticmethod
    def _set_device_authorized_sync(factory: sessionmaker[Session], device_id: str, authorized: bool) -> bool:
        with factory() as session:
            row = session.get(AuthorizedDeviceOrm, device_id)
            if row is None:
                return False
            if authorized:
                row.revoked = False
            else:
                row.revoked = True
                row.session_version = max(1, int(row.session_version)) + 1
            session.commit()
            return True

    @staticmethod
    def _bump_device_session_version_sync(factory: sessionmaker[Session], device_id: str) -> int | None:
        with factory() as session:
            row = session.get(AuthorizedDeviceOrm, device_id)
            if row is None:
                return None
            row.session_version = max(1, int(row.session_version)) + 1
            session.commit()
            return int(row.session_version)

    @staticmethod
    def _rename_device_sync(factory: sessionmaker[Session], device_id: str, device_name: str) -> bool:
        with factory() as session:
            row = session.get(AuthorizedDeviceOrm, device_id)
            if row is None:
                return False
            row.device_name = device_name
            session.commit()
            return True

    @staticmethod
    def _remove_devices_sync(factory: sessionmaker[Session], device_ids: list[str]) -> int:
        with factory() as session:
            rows = session.scalars(
                select(AuthorizedDeviceOrm).where(AuthorizedDeviceOrm.device_id.in_(device_ids))
            ).all()
            for row in rows:
                session.delete(row)
            session.commit()
            return len(rows)

    @staticmethod
    def _load_peer_selection_sync(factory: sessionmaker[Session]) -> PeerSelectionRecord | None:
        with factory() as session:
            rows = session.scalars(
                select(ConfiguredPeerOrm).order_by(ConfiguredPeerOrm.source.asc(), ConfiguredPeerOrm.sort_order.asc())
            ).all()
            if not rows:
                return None
            selected: list[str] = []
            custom: list[str] = []
            latest_updated = 0.0
            for row in rows:
                latest_updated = max(latest_updated, float(row.updated_at))
                if row.source == "public":
                    selected.append(row.address)
                else:
                    custom.append(row.address)
            return PeerSelectionRecord(
                selected_peers=normalize_peer_list(selected),
                custom_peers=normalize_peer_list(custom),
                updated_at=latest_updated,
            )

    @staticmethod
    def _save_peer_selection_sync(
        factory: sessionmaker[Session],
        selected_peers: list[str],
        custom_peers: list[str],
        updated_at: float,
    ) -> None:
        entities: list[ConfiguredPeerOrm] = [
            ConfiguredPeerOrm(address=addr, source="public", sort_order=idx, updated_at=updated_at)
            for idx, addr in enumerate(selected_peers)
        ]
        entities.extend(
            ConfiguredPeerOrm(address=addr, source="custom", sort_order=idx, updated_at=updated_at)
            for idx, addr in enumerate(custom_peers)
        )
        with factory() as session:
            session.execute(delete(ConfiguredPeerOrm))
            if entities:
                session.add_all(entities)
            session.commit()

    @staticmethod
    def _load_settings_sync(factory: sessionmaker[Session]) -> BridgeSettings:
        with factory() as session:
            row = session.get(BridgeSettingsOrm, 1)
            if row is None:
                return BridgeSettings()
            try:
                flags = TunnelFlags.model_validate(
                    {
                        "default_protocol": row.flag_default_protocol,
                        "mtu": int(row.flag_mtu),
                        "latency_first": bool(row.flag_latency_first),
                        "enable_ipv6": bool(row.flag_enable_ipv6),
                        "multi_thread": bool(row.flag_multi_thread),
                        "enable_kcp_proxy": bool(row.flag_enable_kcp_proxy),
                        "enable_quic_proxy": bool(row.flag_enable_quic_proxy),
                        "enable_udp_fec": bool(row.flag_enable_udp_fec),
                        "enable_udp_fec_kcp": bool(row.flag_enable_udp_fec_kcp),
                        "enable_udp_fec_quic": bool(row.flag_enable_udp_fec_quic),
                        "data_compress_algo": row.flag_data_compress_algo,
                        "encryption_algorithm": row.flag_encryption_algorithm,
                        "disable_p2p": bool(row.flag_disable_p2p),
                        "disable_udp_hole_punching": bool(row.flag_disable_udp_hole_punching),
                        "disable_tcp_hole_punching": bool(row.flag_disable_tcp_hole_punching),
                        "disable_sym_hole_punching": bool(row.flag_disable_sym_hole_punching),
                    }
                )
                return BridgeSettings.model_validate(
                    {
                        "service_enabled": bool(row.service_enabled),
                        "overlay_ipv4": row.overlay_ipv4,
                        "proxy_port": int(row.proxy_port),
                        "sni_host": row.sni_host,
                        "upstream_url": row.upstream_url,
                        "custom_mirror_url": row.custom_mirror_url,
                        "log_level": row.log_level,
                        "nodes_poll_enabled": bool(row.nodes_poll_enabled),
                        "nodes_poll_interval_minutes": int(row.nodes_poll_interval_minutes),
                        "nodes_api_url": row.nodes_api_url,
                        "session_ttl_hours": int(row.session_ttl_hours),
                        "tunnel_flags": flags.model_dump(),
                    }
                )
            except (ValueError, ValidationError):
                return BridgeSettings()

    @staticmethod
    def _save_settings_sync(factory: sessionmaker[Session], settings: BridgeSettings, updated_at: float) -> None:
        flags = settings.tunnel_flags
        with factory() as session:
            session.merge(
                BridgeSettingsOrm(
                    singleton_id=1,
                    service_enabled=settings.service_enabled,
                    overlay_ipv4=settings.overlay_ipv4,
                    proxy_port=settings.proxy_port,
                    sni_host=settings.sni_host,
                    upstream_url=settings.upstream_url,
                    custom_mirror_url=settings.custom_mirror_url,
                    log_level=settings.log_level,
                    nodes_poll_enabled=settings.nodes_poll_enabled,
                    nodes_poll_interval_minutes=settings.nodes_poll_interval_minutes,
                    nodes_api_url=settings.nodes_api_url,
                    session_ttl_hours=settings.session_ttl_hours,
                    flag_default_protocol=flags.default_protocol,
                    flag_mtu=flags.mtu,
                    flag_latency_first=flags.latency_first,
                    flag_enable_ipv6=flags.enable_ipv6,
                    flag_multi_thread=flags.multi_thread,
                    flag_enable_kcp_proxy=flags.enable_kcp_proxy,
                    flag_enable_quic_proxy=flags.enable_quic_proxy,
                    flag_enable_udp_fec=flags.enable_udp_fec,
                    flag_enable_udp_fec_kcp=flags.enable_udp_fec_kcp,
                    flag_enable_udp_fec_quic=flags.enable_udp_fec_quic,
                    flag_data_compress_algo=flags.data_compress_algo,
                    flag_encryption_algorithm=flags.encryption_algorithm,
                    flag_disable_p2p=flags.disable_p2p,
                    flag_disable_udp_hole_punching=flags.disable_udp_hole_punching,
                    flag_disable_tcp_hole_punching=flags.disable_tcp_hole_punching,
                    flag_disable_sym_hole_punching=flags.disable_sym_hole_punching,
                    updated_at=updated_at,
                )
            )
            session.commit()

    @staticmethod
    def _load_public_nodes_sync(factory: sessionmaker[Session]) -> PublicNodeDirectorySnapshot | None:
        with factory() as session:
            rows = session.scalars(select(PublicNodeOrm).order_by(PublicNodeOrm.original_index.asc())).all()
            if not rows:
                return None
            meta = session.get(PublicNodeSyncMetaOrm, 1)
            return PublicNodeDirectorySnapshot(
                nodes=[_public_node_orm_to_row(row) for row in rows],
                source=meta.source if meta is not None else "seed",
                server_info=meta.server_info if meta is not None else "",
                fetched_at=float(meta.fetched_at) if meta is not None else 0.0,
                updated_at=float(meta.updated_at) if meta is not None else 0.0,
            )

    @staticmethod
    def _seed_public_nodes_if_empty_sync(
        factory: sessionmaker[Session],
        nodes: list[PublicNodeRow],
        updated_at: float,
    ) -> int:
        with factory() as session:
            existing_count = session.scalar(select(func.count()).select_from(PublicNodeOrm))
            if existing_count is not None and int(existing_count) > 0:
                return 0
            seen_addresses: set[str] = set()
            entities: list[PublicNodeOrm] = []
            for node in nodes:
                if node.address in seen_addresses:
                    continue
                seen_addresses.add(node.address)
                entities.append(_public_node_row_to_orm(node))
            if entities:
                session.add_all(entities)
            if session.get(PublicNodeSyncMetaOrm, 1) is None:
                session.add(
                    PublicNodeSyncMetaOrm(
                        singleton_id=1,
                        source="seed",
                        server_info="",
                        fetched_at=0.0,
                        updated_at=updated_at,
                    )
                )
            session.commit()
            return len(entities)

    @staticmethod
    def _replace_public_nodes_sync(
        factory: sessionmaker[Session],
        nodes: list[PublicNodeRow],
        server_info: str,
        fetched_at: float,
        updated_at: float,
    ) -> None:
        with factory() as session:
            session.execute(delete(PublicNodeOrm))
            if nodes:
                session.add_all([_public_node_row_to_orm(node) for node in nodes])
            session.merge(
                PublicNodeSyncMetaOrm(
                    singleton_id=1,
                    source="live",
                    server_info=server_info,
                    fetched_at=fetched_at,
                    updated_at=updated_at,
                )
            )
            session.commit()

    @staticmethod
    def _load_binary_integrity_manifest_sync(factory: sessionmaker[Session]) -> dict[str, BinaryIntegrityRecord]:
        with factory() as session:
            rows = session.scalars(select(BinaryIntegrityManifestOrm)).all()
            return {
                row.filename: BinaryIntegrityRecord(
                    filename=row.filename,
                    sha256=row.sha256,
                    asset_name=row.asset_name,
                    easytier_version=row.easytier_version,
                    updated_at=float(row.updated_at),
                )
                for row in rows
            }

    @staticmethod
    def _replace_binary_integrity_manifest_sync(
        factory: sessionmaker[Session],
        records: list[BinaryIntegrityRecord],
    ) -> None:
        with factory() as session:
            session.execute(delete(BinaryIntegrityManifestOrm))
            if records:
                session.add_all(
                    [
                        BinaryIntegrityManifestOrm(
                            filename=item.filename,
                            sha256=item.sha256.lower(),
                            asset_name=item.asset_name,
                            easytier_version=item.easytier_version,
                            updated_at=item.updated_at,
                        )
                        for item in records
                    ]
                )
            session.commit()
