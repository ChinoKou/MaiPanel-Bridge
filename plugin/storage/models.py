"""SQLite 关系型持久化层领域记录数据模型。"""

from dataclasses import dataclass


@dataclass(slots=True)
class BridgeIdentityRecord:
    """隧道网络身份与证书绑定元数据。"""

    net_id_hex: str
    net_secret_hex: str
    cert_overlay_host: str
    cert_sni_host: str
    updated_at: float


@dataclass(slots=True)
class AuthorizedDeviceRecord:
    """已授权客户端设备的持久化记录。"""

    device_id: str
    device_name: str
    public_key_spki_b64: str
    created_at: float
    last_seen_at: float
    revoked: bool = False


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
