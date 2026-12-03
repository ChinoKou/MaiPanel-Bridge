"""SQLAlchemy 2.0 ORM 表模型与持久化层领域记录数据模型。"""

from dataclasses import dataclass

from sqlalchemy import Boolean, CheckConstraint, Float, Index, Integer, String, text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class BridgeBase(DeclarativeBase):
    """MaiPanel Bridge 插件 SQLite 持久化 ORM 基类。"""


class BridgeIdentityOrm(BridgeBase):
    """隧道网络身份、证书绑定参数与会话封装主密钥单例表。"""

    __tablename__ = "bridge_identity"
    __table_args__ = (CheckConstraint("singleton_id = 1", name="ck_bridge_identity_singleton"),)

    singleton_id: Mapped[int] = mapped_column(Integer, primary_key=True, default=1)
    net_id_hex: Mapped[str] = mapped_column(String, nullable=False)
    net_secret_hex: Mapped[str] = mapped_column(String, nullable=False)
    cert_overlay_host: Mapped[str] = mapped_column(String, nullable=False, default="", server_default="")
    cert_sni_host: Mapped[str] = mapped_column(String, nullable=False, default="", server_default="")
    session_master_key_hex: Mapped[str] = mapped_column(String, nullable=False, default="", server_default="")
    updated_at: Mapped[float] = mapped_column(Float, nullable=False)


class BridgeSettingsOrm(BridgeBase):
    """隧道与网关业务配置单例表。"""

    __tablename__ = "bridge_settings"
    __table_args__ = (CheckConstraint("singleton_id = 1", name="ck_bridge_settings_singleton"),)

    singleton_id: Mapped[int] = mapped_column(Integer, primary_key=True, default=1)
    service_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="0")
    overlay_ipv4: Mapped[str] = mapped_column(
        String,
        nullable=False,
        default="10.168.126.1",
        server_default="10.168.126.1",
    )
    proxy_port: Mapped[int] = mapped_column(Integer, nullable=False, default=18443, server_default="18443")
    sni_host: Mapped[str] = mapped_column(
        String,
        nullable=False,
        default="bridge.maipanel.internal",
        server_default="bridge.maipanel.internal",
    )
    upstream_url: Mapped[str] = mapped_column(String, nullable=False, default="", server_default="")
    custom_mirror_url: Mapped[str] = mapped_column(String, nullable=False, default="", server_default="")
    log_level: Mapped[str] = mapped_column(String, nullable=False, default="INFO", server_default="INFO")
    nodes_poll_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="0")
    nodes_poll_interval_minutes: Mapped[int] = mapped_column(Integer, nullable=False, default=15, server_default="15")
    nodes_api_url: Mapped[str] = mapped_column(
        String,
        nullable=False,
        default="https://ruixuan.online/uptime/easytierv2/api/nodes?page=1&per_page=100",
        server_default="https://ruixuan.online/uptime/easytierv2/api/nodes?page=1&per_page=100",
    )
    session_ttl_hours: Mapped[int] = mapped_column(Integer, nullable=False, default=168, server_default="168")
    flag_default_protocol: Mapped[str] = mapped_column(String, nullable=False, default="tcp", server_default="tcp")
    flag_mtu: Mapped[int] = mapped_column(Integer, nullable=False, default=1380, server_default="1380")
    flag_latency_first: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="0")
    flag_enable_ipv6: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default="1")
    flag_multi_thread: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default="1")
    flag_enable_kcp_proxy: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="0")
    flag_enable_quic_proxy: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="0")
    flag_enable_udp_fec: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="0")
    flag_enable_udp_fec_kcp: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="0")
    flag_enable_udp_fec_quic: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="0")
    flag_data_compress_algo: Mapped[str] = mapped_column(String, nullable=False, default="None", server_default="None")
    flag_encryption_algorithm: Mapped[str] = mapped_column(
        String,
        nullable=False,
        default="aes-gcm",
        server_default="aes-gcm",
    )
    flag_disable_p2p: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="0")
    flag_disable_udp_hole_punching: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        server_default="0",
    )
    flag_disable_tcp_hole_punching: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        server_default="0",
    )
    flag_disable_sym_hole_punching: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        server_default="0",
    )
    updated_at: Mapped[float] = mapped_column(Float, nullable=False)


class AuthorizedDeviceOrm(BridgeBase):
    """已授权客户端设备表。"""

    __tablename__ = "authorized_devices"
    __table_args__ = (Index("authorized_devices_created_idx", text("created_at DESC")),)

    device_id: Mapped[str] = mapped_column(String, primary_key=True)
    device_name: Mapped[str] = mapped_column(String, nullable=False)
    public_key_spki_b64: Mapped[str] = mapped_column(String, nullable=False)
    created_at: Mapped[float] = mapped_column(Float, nullable=False)
    last_seen_at: Mapped[float] = mapped_column(Float, nullable=False)
    revoked: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="0")
    session_version: Mapped[int] = mapped_column(Integer, nullable=False, default=1, server_default="1")


class ConfiguredPeerOrm(BridgeBase):
    """用户选择的公共节点与自定义节点表。"""

    __tablename__ = "configured_peers"
    __table_args__ = (
        CheckConstraint("source IN ('public', 'custom')", name="ck_configured_peers_source"),
        Index("configured_peers_source_order_idx", "source", "sort_order"),
    )

    address: Mapped[str] = mapped_column(String, primary_key=True)
    source: Mapped[str] = mapped_column(String, nullable=False)
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    updated_at: Mapped[float] = mapped_column(Float, nullable=False)


class PublicNodeOrm(BridgeBase):
    """公共节点目录缓存表。"""

    __tablename__ = "public_nodes"
    __table_args__ = (Index("public_nodes_order_idx", "original_index"),)

    address: Mapped[str] = mapped_column(String, primary_key=True)
    node_id: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    name: Mapped[str] = mapped_column(String, nullable=False)
    version: Mapped[str] = mapped_column(String, nullable=False, default="", server_default="")
    description: Mapped[str] = mapped_column(String, nullable=False, default="", server_default="")
    allow_relay: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="0")
    is_online: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default="1")
    load_available: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="0")
    current_connections: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    max_connections: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    uptime_24h: Mapped[float | None] = mapped_column(Float, nullable=True)
    uptime_30d: Mapped[float | None] = mapped_column(Float, nullable=True)
    tags: Mapped[str] = mapped_column(String, nullable=False, default="", server_default="")
    secure_mode: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="0")
    original_index: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    response_time_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)


class PublicNodeSyncMetaOrm(BridgeBase):
    """公共节点目录同步元数据单例表。"""

    __tablename__ = "public_node_sync_meta"
    __table_args__ = (
        CheckConstraint("singleton_id = 1", name="ck_public_node_sync_meta_singleton"),
        CheckConstraint("source IN ('seed', 'live')", name="ck_public_node_sync_meta_source"),
    )

    singleton_id: Mapped[int] = mapped_column(Integer, primary_key=True, default=1)
    source: Mapped[str] = mapped_column(String, nullable=False, default="seed", server_default="seed")
    server_info: Mapped[str] = mapped_column(String, nullable=False, default="", server_default="")
    fetched_at: Mapped[float] = mapped_column(Float, nullable=False, default=0.0, server_default="0.0")
    updated_at: Mapped[float] = mapped_column(Float, nullable=False)


class BinaryIntegrityManifestOrm(BridgeBase):
    """官方 EasyTier 压缩包解压产物 SHA-256 清单表。"""

    __tablename__ = "binary_integrity_manifest"

    filename: Mapped[str] = mapped_column(String, primary_key=True)
    sha256: Mapped[str] = mapped_column(String, nullable=False)
    asset_name: Mapped[str] = mapped_column(String, nullable=False)
    easytier_version: Mapped[str] = mapped_column(String, nullable=False)
    updated_at: Mapped[float] = mapped_column(Float, nullable=False)


@dataclass(slots=True)
class BridgeIdentityRecord:
    """隧道网络身份、证书绑定元数据与会话封装主密钥。"""

    net_id_hex: str
    net_secret_hex: str
    cert_overlay_host: str
    cert_sni_host: str
    updated_at: float
    session_master_key_hex: str = ""


@dataclass(slots=True)
class AuthorizedDeviceRecord:
    """已授权客户端设备的持久化记录。"""

    device_id: str
    device_name: str
    public_key_spki_b64: str
    created_at: float
    last_seen_at: float
    revoked: bool = False
    session_version: int = 1


@dataclass(slots=True)
class BinaryIntegrityRecord:
    """官方 EasyTier 压缩包解压产物的 SHA-256 完整性清单记录。"""

    filename: str
    sha256: str
    asset_name: str
    easytier_version: str
    updated_at: float


@dataclass(slots=True)
class PeerSelectionRecord:
    """用户持久化的公共节点与自定义节点选择。"""

    selected_peers: list[str]
    custom_peers: list[str]
    updated_at: float


@dataclass(slots=True)
class PublicNodeRow:
    """持久化在 public_nodes 表中的单条公共节点记录。"""

    address: str
    node_id: int
    name: str
    version: str
    description: str
    allow_relay: bool
    is_online: bool
    load_available: bool
    current_connections: int
    max_connections: int
    uptime_24h: float | None
    uptime_30d: float | None
    tags: str
    secure_mode: bool
    original_index: int
    response_time_ms: int | None = None


@dataclass(slots=True)
class PublicNodeDirectorySnapshot:
    """公共节点目录表与同步元数据的完整快照。"""

    nodes: list[PublicNodeRow]
    source: str
    server_info: str
    fetched_at: float
    updated_at: float
