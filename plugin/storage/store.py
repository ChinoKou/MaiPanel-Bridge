"""基于 SQLite WAL 的插件异步状态与业务配置关系型持久化存储。"""

import asyncio
import secrets
import sqlite3
from pathlib import Path
from time import time

from pydantic import ValidationError

from ..core.config import BridgeSettings, TunnelFlags
from ..core.peer_uri import normalize_peer_list
from .models import (
    AuthorizedDeviceRecord,
    BridgeIdentityRecord,
    PeerSelectionRecord,
    PublicNodeDirectorySnapshot,
    PublicNodeRow,
)
from .schema import initialize_database_connection


class BridgeStateStore:
    """使用宿主授予 data_dir 下的 SQLite WAL 文件以关系型表结构持久化全部插件状态与配置。"""

    def __init__(self, database_path: Path) -> None:
        self.database_path = database_path
        self._connection: sqlite3.Connection | None = None
        self._lock = asyncio.Lock()
        self._closed = False

    async def open(self) -> None:
        """按需打开数据库并初始化表结构。"""
        async with self._lock:
            await self._ensure_open_locked()

    async def close(self) -> None:
        """关闭数据库连接并标记为已关闭。"""
        async with self._lock:
            connection = self._connection
            self._connection = None
            self._closed = True
            if connection is not None:
                await asyncio.to_thread(connection.close)

    async def load_or_create_identity(self, *, now: float | None = None) -> BridgeIdentityRecord:
        """读取或首次生成隧道网络身份并原子落盘。"""
        current_time = time() if now is None else now
        async with self._lock:
            connection = await self._ensure_open_locked()
            return await asyncio.to_thread(self._load_or_create_identity_sync, connection, current_time)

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
            connection = await self._ensure_open_locked()
            await asyncio.to_thread(
                self._save_identity_cert_binding_sync,
                connection,
                cert_overlay_host,
                cert_sni_host,
                updated_at,
            )

    async def list_devices(self) -> list[AuthorizedDeviceRecord]:
        """按创建时间倒序读取全部已登记设备。"""
        async with self._lock:
            connection = await self._ensure_open_locked()
            return await asyncio.to_thread(self._list_devices_sync, connection)

    async def upsert_device(self, record: AuthorizedDeviceRecord) -> None:
        """新增或更新单台已授权设备记录。"""
        async with self._lock:
            connection = await self._ensure_open_locked()
            await asyncio.to_thread(self._upsert_device_sync, connection, record)

    async def touch_device_last_seen(self, device_id: str, last_seen_at: float) -> None:
        """更新指定设备的最近活跃时间戳。"""
        async with self._lock:
            connection = await self._ensure_open_locked()
            await asyncio.to_thread(self._touch_device_last_seen_sync, connection, device_id, last_seen_at)

    async def set_device_authorized(self, device_id: str, authorized: bool) -> bool:
        """设置指定设备的授权状态（True 允许接入，False 拦截）。"""
        async with self._lock:
            connection = await self._ensure_open_locked()
            changed = await asyncio.to_thread(self._set_device_authorized_sync, connection, device_id, authorized)
            return changed > 0

    async def rename_device(self, device_id: str, device_name: str) -> bool:
        """更新插件端管理的设备显示名称。"""
        async with self._lock:
            connection = await self._ensure_open_locked()
            changed = await asyncio.to_thread(self._rename_device_sync, connection, device_id, device_name)
            return changed > 0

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
            connection = await self._ensure_open_locked()
            return await asyncio.to_thread(self._remove_devices_sync, connection, cleaned)

    async def load_peer_selection(self) -> PeerSelectionRecord | None:
        """读取持久化的节点选择；表为空时返回 None。"""
        async with self._lock:
            connection = await self._ensure_open_locked()
            return await asyncio.to_thread(self._load_peer_selection_sync, connection)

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
            connection = await self._ensure_open_locked()
            await asyncio.to_thread(
                self._save_peer_selection_sync,
                connection,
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
            connection = await self._ensure_open_locked()
            return await asyncio.to_thread(self._load_settings_sync, connection)

    async def save_settings(self, settings: BridgeSettings, *, now: float | None = None) -> BridgeSettings:
        """原子落盘完整业务配置到独立列。"""
        updated_at = time() if now is None else now
        validated = BridgeSettings.model_validate(settings.model_dump())
        async with self._lock:
            connection = await self._ensure_open_locked()
            await asyncio.to_thread(self._save_settings_sync, connection, validated, updated_at)
        return validated

    async def load_public_nodes(self) -> PublicNodeDirectorySnapshot | None:
        """读取 public_nodes 表与同步元数据。"""
        async with self._lock:
            connection = await self._ensure_open_locked()
            return await asyncio.to_thread(self._load_public_nodes_sync, connection)

    async def seed_public_nodes_if_empty(
        self,
        *,
        nodes: list[PublicNodeRow],
        now: float | None = None,
    ) -> bool:
        """当 public_nodes 表为空时写入内建节点列表；已有记录则跳过。"""
        updated_at = time() if now is None else now
        async with self._lock:
            connection = await self._ensure_open_locked()
            inserted = await asyncio.to_thread(
                self._seed_public_nodes_if_empty_sync,
                connection,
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
            connection = await self._ensure_open_locked()
            await asyncio.to_thread(
                self._replace_public_nodes_sync,
                connection,
                nodes,
                server_info,
                fetched_at,
                updated_at,
            )

    async def _ensure_open_locked(self) -> sqlite3.Connection:
        if self._closed:
            raise RuntimeError("插件状态存储已关闭")
        if self._connection is None:
            self._connection = await asyncio.to_thread(initialize_database_connection, self.database_path)
        return self._connection

    @staticmethod
    def _load_or_create_identity_sync(connection: sqlite3.Connection, now: float) -> BridgeIdentityRecord:
        row = connection.execute(
            """
            SELECT net_id_hex, net_secret_hex, cert_overlay_host, cert_sni_host, updated_at
            FROM bridge_identity
            WHERE singleton_id = 1
            """
        ).fetchone()
        if row is not None and len(str(row["net_id_hex"])) == 32 and len(str(row["net_secret_hex"])) == 64:
            return BridgeIdentityRecord(
                net_id_hex=str(row["net_id_hex"]),
                net_secret_hex=str(row["net_secret_hex"]),
                cert_overlay_host=str(row["cert_overlay_host"]),
                cert_sni_host=str(row["cert_sni_host"]),
                updated_at=float(row["updated_at"]),
            )
        identity = BridgeIdentityRecord(
            net_id_hex=secrets.token_hex(16),
            net_secret_hex=secrets.token_hex(32),
            cert_overlay_host="",
            cert_sni_host="",
            updated_at=now,
        )
        with connection:
            connection.execute(
                """
                INSERT INTO bridge_identity (
                    singleton_id, net_id_hex, net_secret_hex, cert_overlay_host, cert_sni_host, updated_at
                )
                VALUES (1, ?, ?, ?, ?, ?)
                ON CONFLICT(singleton_id) DO UPDATE SET
                    net_id_hex = excluded.net_id_hex,
                    net_secret_hex = excluded.net_secret_hex,
                    cert_overlay_host = excluded.cert_overlay_host,
                    cert_sni_host = excluded.cert_sni_host,
                    updated_at = excluded.updated_at
                """,
                (
                    identity.net_id_hex,
                    identity.net_secret_hex,
                    identity.cert_overlay_host,
                    identity.cert_sni_host,
                    identity.updated_at,
                ),
            )
        return identity

    @staticmethod
    def _save_identity_cert_binding_sync(
        connection: sqlite3.Connection,
        cert_overlay_host: str,
        cert_sni_host: str,
        updated_at: float,
    ) -> None:
        with connection:
            connection.execute(
                """
                UPDATE bridge_identity
                SET cert_overlay_host = ?, cert_sni_host = ?, updated_at = ?
                WHERE singleton_id = 1
                """,
                (cert_overlay_host, cert_sni_host, updated_at),
            )

    @staticmethod
    def _list_devices_sync(connection: sqlite3.Connection) -> list[AuthorizedDeviceRecord]:
        rows = connection.execute(
            """
            SELECT device_id, device_name, public_key_spki_b64, created_at, last_seen_at, revoked
            FROM authorized_devices
            ORDER BY created_at DESC
            """
        ).fetchall()
        return [
            AuthorizedDeviceRecord(
                device_id=str(row["device_id"]),
                device_name=str(row["device_name"]),
                public_key_spki_b64=str(row["public_key_spki_b64"]),
                created_at=float(row["created_at"]),
                last_seen_at=float(row["last_seen_at"]),
                revoked=bool(row["revoked"]),
            )
            for row in rows
        ]

    @staticmethod
    def _upsert_device_sync(connection: sqlite3.Connection, record: AuthorizedDeviceRecord) -> None:
        with connection:
            connection.execute(
                """
                INSERT INTO authorized_devices (
                    device_id, device_name, public_key_spki_b64, created_at, last_seen_at, revoked
                )
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(device_id) DO UPDATE SET
                    device_name = excluded.device_name,
                    public_key_spki_b64 = excluded.public_key_spki_b64,
                    last_seen_at = excluded.last_seen_at,
                    revoked = excluded.revoked
                """,
                (
                    record.device_id,
                    record.device_name,
                    record.public_key_spki_b64,
                    record.created_at,
                    record.last_seen_at,
                    1 if record.revoked else 0,
                ),
            )

    @staticmethod
    def _touch_device_last_seen_sync(connection: sqlite3.Connection, device_id: str, last_seen_at: float) -> None:
        with connection:
            connection.execute(
                "UPDATE authorized_devices SET last_seen_at = ? WHERE device_id = ?",
                (last_seen_at, device_id),
            )

    @staticmethod
    def _set_device_authorized_sync(connection: sqlite3.Connection, device_id: str, authorized: bool) -> int:
        with connection:
            cursor = connection.execute(
                "UPDATE authorized_devices SET revoked = ? WHERE device_id = ?",
                (0 if authorized else 1, device_id),
            )
        return cursor.rowcount

    @staticmethod
    def _rename_device_sync(connection: sqlite3.Connection, device_id: str, device_name: str) -> int:
        with connection:
            cursor = connection.execute(
                "UPDATE authorized_devices SET device_name = ? WHERE device_id = ?",
                (device_name, device_id),
            )
        return cursor.rowcount

    @staticmethod
    def _remove_devices_sync(connection: sqlite3.Connection, device_ids: list[str]) -> int:
        placeholders = ",".join("?" for _ in device_ids)
        with connection:
            cursor = connection.execute(
                f"DELETE FROM authorized_devices WHERE device_id IN ({placeholders})",
                device_ids,
            )
        return cursor.rowcount

    @staticmethod
    def _load_peer_selection_sync(connection: sqlite3.Connection) -> PeerSelectionRecord | None:
        rows = connection.execute(
            """
            SELECT address, source, sort_order, updated_at
            FROM configured_peers
            ORDER BY source ASC, sort_order ASC
            """
        ).fetchall()
        if not rows:
            return None
        selected: list[str] = []
        custom: list[str] = []
        latest_updated = 0.0
        for row in rows:
            addr = str(row["address"])
            src = str(row["source"])
            latest_updated = max(latest_updated, float(row["updated_at"]))
            if src == "public":
                selected.append(addr)
            else:
                custom.append(addr)
        return PeerSelectionRecord(
            selected_peers=normalize_peer_list(selected),
            custom_peers=normalize_peer_list(custom),
            updated_at=latest_updated,
        )

    @staticmethod
    def _save_peer_selection_sync(
        connection: sqlite3.Connection,
        selected_peers: list[str],
        custom_peers: list[str],
        updated_at: float,
    ) -> None:
        records: list[tuple[str, str, int, float]] = [
            (addr, "public", idx, updated_at) for idx, addr in enumerate(selected_peers)
        ]
        records.extend((addr, "custom", idx, updated_at) for idx, addr in enumerate(custom_peers))
        with connection:
            connection.execute("DELETE FROM configured_peers")
            if records:
                connection.executemany(
                    """
                    INSERT INTO configured_peers (address, source, sort_order, updated_at)
                    VALUES (?, ?, ?, ?)
                    """,
                    records,
                )

    @staticmethod
    def _load_settings_sync(connection: sqlite3.Connection) -> BridgeSettings:
        row = connection.execute(
            """
            SELECT
                service_enabled,
                overlay_ipv4,
                proxy_port,
                sni_host,
                upstream_url,
                custom_mirror_url,
                log_level,
                nodes_poll_enabled,
                nodes_poll_interval_minutes,
                nodes_api_url,
                flag_default_protocol,
                flag_mtu,
                flag_latency_first,
                flag_enable_ipv6,
                flag_multi_thread,
                flag_enable_kcp_proxy,
                flag_enable_quic_proxy,
                flag_enable_udp_fec,
                flag_enable_udp_fec_kcp,
                flag_enable_udp_fec_quic,
                flag_data_compress_algo,
                flag_encryption_algorithm,
                flag_disable_p2p,
                flag_disable_udp_hole_punching,
                flag_disable_tcp_hole_punching,
                flag_disable_sym_hole_punching
            FROM bridge_settings
            WHERE singleton_id = 1
            """
        ).fetchone()
        if row is None:
            return BridgeSettings()
        try:
            flags = TunnelFlags.model_validate(
                {
                    "default_protocol": str(row["flag_default_protocol"]),
                    "mtu": int(row["flag_mtu"]),
                    "latency_first": bool(row["flag_latency_first"]),
                    "enable_ipv6": bool(row["flag_enable_ipv6"]),
                    "multi_thread": bool(row["flag_multi_thread"]),
                    "enable_kcp_proxy": bool(row["flag_enable_kcp_proxy"]),
                    "enable_quic_proxy": bool(row["flag_enable_quic_proxy"]),
                    "enable_udp_fec": bool(row["flag_enable_udp_fec"]),
                    "enable_udp_fec_kcp": bool(row["flag_enable_udp_fec_kcp"]),
                    "enable_udp_fec_quic": bool(row["flag_enable_udp_fec_quic"]),
                    "data_compress_algo": str(row["flag_data_compress_algo"]),
                    "encryption_algorithm": str(row["flag_encryption_algorithm"]),
                    "disable_p2p": bool(row["flag_disable_p2p"]),
                    "disable_udp_hole_punching": bool(row["flag_disable_udp_hole_punching"]),
                    "disable_tcp_hole_punching": bool(row["flag_disable_tcp_hole_punching"]),
                    "disable_sym_hole_punching": bool(row["flag_disable_sym_hole_punching"]),
                }
            )
            return BridgeSettings.model_validate(
                {
                    "service_enabled": bool(row["service_enabled"]),
                    "overlay_ipv4": str(row["overlay_ipv4"]),
                    "proxy_port": int(row["proxy_port"]),
                    "sni_host": str(row["sni_host"]),
                    "upstream_url": str(row["upstream_url"]),
                    "custom_mirror_url": str(row["custom_mirror_url"]),
                    "log_level": str(row["log_level"]),
                    "nodes_poll_enabled": bool(row["nodes_poll_enabled"]),
                    "nodes_poll_interval_minutes": int(row["nodes_poll_interval_minutes"]),
                    "nodes_api_url": str(row["nodes_api_url"]),
                    "tunnel_flags": flags.model_dump(),
                }
            )
        except (ValueError, ValidationError):
            return BridgeSettings()

    @staticmethod
    def _save_settings_sync(connection: sqlite3.Connection, settings: BridgeSettings, updated_at: float) -> None:
        flags = settings.tunnel_flags
        with connection:
            connection.execute(
                """
                INSERT INTO bridge_settings (
                    singleton_id,
                    service_enabled,
                    overlay_ipv4,
                    proxy_port,
                    sni_host,
                    upstream_url,
                    custom_mirror_url,
                    log_level,
                    nodes_poll_enabled,
                    nodes_poll_interval_minutes,
                    nodes_api_url,
                    flag_default_protocol,
                    flag_mtu,
                    flag_latency_first,
                    flag_enable_ipv6,
                    flag_multi_thread,
                    flag_enable_kcp_proxy,
                    flag_enable_quic_proxy,
                    flag_enable_udp_fec,
                    flag_enable_udp_fec_kcp,
                    flag_enable_udp_fec_quic,
                    flag_data_compress_algo,
                    flag_encryption_algorithm,
                    flag_disable_p2p,
                    flag_disable_udp_hole_punching,
                    flag_disable_tcp_hole_punching,
                    flag_disable_sym_hole_punching,
                    updated_at
                )
                VALUES (
                    1, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?,
                    ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?
                )
                ON CONFLICT(singleton_id) DO UPDATE SET
                    service_enabled = excluded.service_enabled,
                    overlay_ipv4 = excluded.overlay_ipv4,
                    proxy_port = excluded.proxy_port,
                    sni_host = excluded.sni_host,
                    upstream_url = excluded.upstream_url,
                    custom_mirror_url = excluded.custom_mirror_url,
                    log_level = excluded.log_level,
                    nodes_poll_enabled = excluded.nodes_poll_enabled,
                    nodes_poll_interval_minutes = excluded.nodes_poll_interval_minutes,
                    nodes_api_url = excluded.nodes_api_url,
                    flag_default_protocol = excluded.flag_default_protocol,
                    flag_mtu = excluded.flag_mtu,
                    flag_latency_first = excluded.flag_latency_first,
                    flag_enable_ipv6 = excluded.flag_enable_ipv6,
                    flag_multi_thread = excluded.flag_multi_thread,
                    flag_enable_kcp_proxy = excluded.flag_enable_kcp_proxy,
                    flag_enable_quic_proxy = excluded.flag_enable_quic_proxy,
                    flag_enable_udp_fec = excluded.flag_enable_udp_fec,
                    flag_enable_udp_fec_kcp = excluded.flag_enable_udp_fec_kcp,
                    flag_enable_udp_fec_quic = excluded.flag_enable_udp_fec_quic,
                    flag_data_compress_algo = excluded.flag_data_compress_algo,
                    flag_encryption_algorithm = excluded.flag_encryption_algorithm,
                    flag_disable_p2p = excluded.flag_disable_p2p,
                    flag_disable_udp_hole_punching = excluded.flag_disable_udp_hole_punching,
                    flag_disable_tcp_hole_punching = excluded.flag_disable_tcp_hole_punching,
                    flag_disable_sym_hole_punching = excluded.flag_disable_sym_hole_punching,
                    updated_at = excluded.updated_at
                """,
                (
                    1 if settings.service_enabled else 0,
                    settings.overlay_ipv4,
                    settings.proxy_port,
                    settings.sni_host,
                    settings.upstream_url,
                    settings.custom_mirror_url,
                    settings.log_level,
                    1 if settings.nodes_poll_enabled else 0,
                    settings.nodes_poll_interval_minutes,
                    settings.nodes_api_url,
                    flags.default_protocol,
                    flags.mtu,
                    1 if flags.latency_first else 0,
                    1 if flags.enable_ipv6 else 0,
                    1 if flags.multi_thread else 0,
                    1 if flags.enable_kcp_proxy else 0,
                    1 if flags.enable_quic_proxy else 0,
                    1 if flags.enable_udp_fec else 0,
                    1 if flags.enable_udp_fec_kcp else 0,
                    1 if flags.enable_udp_fec_quic else 0,
                    flags.data_compress_algo,
                    flags.encryption_algorithm,
                    1 if flags.disable_p2p else 0,
                    1 if flags.disable_udp_hole_punching else 0,
                    1 if flags.disable_tcp_hole_punching else 0,
                    1 if flags.disable_sym_hole_punching else 0,
                    updated_at,
                ),
            )

    @staticmethod
    def _load_public_nodes_sync(connection: sqlite3.Connection) -> PublicNodeDirectorySnapshot | None:
        rows = connection.execute(
            """
            SELECT
                address,
                node_id,
                name,
                version,
                description,
                allow_relay,
                is_online,
                load_available,
                current_connections,
                max_connections,
                uptime_24h,
                uptime_30d,
                tags,
                secure_mode,
                original_index,
                response_time_ms
            FROM public_nodes
            ORDER BY original_index ASC
            """
        ).fetchall()
        if not rows:
            return None
        meta = connection.execute(
            """
            SELECT source, server_info, fetched_at, updated_at
            FROM public_node_sync_meta
            WHERE singleton_id = 1
            """
        ).fetchone()
        nodes = [
            PublicNodeRow(
                address=str(row["address"]),
                node_id=int(row["node_id"]),
                name=str(row["name"]),
                version=str(row["version"]),
                description=str(row["description"]),
                allow_relay=bool(row["allow_relay"]),
                is_online=bool(row["is_online"]),
                load_available=bool(row["load_available"]),
                current_connections=int(row["current_connections"]),
                max_connections=int(row["max_connections"]),
                uptime_24h=float(row["uptime_24h"]) if row["uptime_24h"] is not None else None,
                uptime_30d=float(row["uptime_30d"]) if row["uptime_30d"] is not None else None,
                tags=str(row["tags"]),
                secure_mode=bool(row["secure_mode"]),
                original_index=int(row["original_index"]),
                response_time_ms=int(row["response_time_ms"]) if row["response_time_ms"] is not None else None,
            )
            for row in rows
        ]
        return PublicNodeDirectorySnapshot(
            nodes=nodes,
            source=str(meta["source"]) if meta is not None else "seed",
            server_info=str(meta["server_info"]) if meta is not None else "",
            fetched_at=float(meta["fetched_at"]) if meta is not None else 0.0,
            updated_at=float(meta["updated_at"]) if meta is not None else 0.0,
        )

    @staticmethod
    def _public_node_params(nodes: list[PublicNodeRow]) -> list[tuple[object, ...]]:
        return [
            (
                node.address,
                node.node_id,
                node.name,
                node.version,
                node.description,
                1 if node.allow_relay else 0,
                1 if node.is_online else 0,
                1 if node.load_available else 0,
                node.current_connections,
                node.max_connections,
                node.uptime_24h,
                node.uptime_30d,
                node.tags,
                1 if node.secure_mode else 0,
                node.original_index,
                node.response_time_ms,
            )
            for node in nodes
        ]

    @classmethod
    def _seed_public_nodes_if_empty_sync(
        cls,
        connection: sqlite3.Connection,
        nodes: list[PublicNodeRow],
        updated_at: float,
    ) -> int:
        existing_row = connection.execute("SELECT COUNT(*) AS cnt FROM public_nodes").fetchone()
        if existing_row is not None and int(existing_row["cnt"]) > 0:
            return 0
        params = cls._public_node_params(nodes)
        with connection:
            if params:
                connection.executemany(
                    """
                    INSERT OR IGNORE INTO public_nodes (
                        address, node_id, name, version, description,
                        allow_relay, is_online, load_available,
                        current_connections, max_connections,
                        uptime_24h, uptime_30d, tags, secure_mode, original_index, response_time_ms
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    params,
                )
            connection.execute(
                """
                INSERT OR IGNORE INTO public_node_sync_meta (
                    singleton_id, source, server_info, fetched_at, updated_at
                )
                VALUES (1, 'seed', '', 0.0, ?)
                """,
                (updated_at,),
            )
        return len(params)

    @classmethod
    def _replace_public_nodes_sync(
        cls,
        connection: sqlite3.Connection,
        nodes: list[PublicNodeRow],
        server_info: str,
        fetched_at: float,
        updated_at: float,
    ) -> None:
        params = cls._public_node_params(nodes)
        with connection:
            connection.execute("DELETE FROM public_nodes")
            if params:
                connection.executemany(
                    """
                    INSERT INTO public_nodes (
                        address, node_id, name, version, description,
                        allow_relay, is_online, load_available,
                        current_connections, max_connections,
                        uptime_24h, uptime_30d, tags, secure_mode, original_index, response_time_ms
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    params,
                )
            connection.execute(
                """
                INSERT INTO public_node_sync_meta (
                    singleton_id, source, server_info, fetched_at, updated_at
                )
                VALUES (1, 'live', ?, ?, ?)
                ON CONFLICT(singleton_id) DO UPDATE SET
                    source = excluded.source,
                    server_info = excluded.server_info,
                    fetched_at = excluded.fetched_at,
                    updated_at = excluded.updated_at
                """,
                (server_info, fetched_at, updated_at),
            )
