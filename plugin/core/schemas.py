"""MaiPanel Bridge 全局类型别名与 TypedDict 数据契约定义。"""

from typing import Literal, TypedDict

type DefaultProtocol = Literal["tcp", "udp", "wg", "ws", "wss"]
type CompressAlgo = Literal["None", "Zstd", "Lzo"]
type EncryptionAlgo = Literal["aes-gcm", "aes-256-gcm", "chacha20"]
type NodeDirectorySource = Literal["live", "cache", "seed"]
type StatusTone = Literal["neutral", "success", "warning", "error"]


class TunnelFlagsDict(TypedDict):
    default_protocol: DefaultProtocol
    mtu: int
    latency_first: bool
    enable_ipv6: bool
    multi_thread: bool
    enable_kcp_proxy: bool
    enable_quic_proxy: bool
    enable_udp_fec: bool
    enable_udp_fec_kcp: bool
    enable_udp_fec_quic: bool
    data_compress_algo: CompressAlgo
    encryption_algorithm: EncryptionAlgo
    disable_p2p: bool
    disable_udp_hole_punching: bool
    disable_tcp_hole_punching: bool
    disable_sym_hole_punching: bool


class BridgeSettingsDict(TypedDict):
    service_enabled: bool
    overlay_ipv4: str
    proxy_port: int
    sni_host: str
    upstream_url: str
    custom_mirror_url: str
    log_level: str
    nodes_poll_enabled: bool
    nodes_poll_interval_minutes: int
    nodes_api_url: str
    session_ttl_hours: int
    tunnel_flags: TunnelFlagsDict


class LogEntryDict(TypedDict):
    timestamp: float
    level: str
    message: str


class DeviceSummaryDict(TypedDict):
    device_id: str
    device_name: str
    public_key_short: str
    created_at: float
    last_seen_at: float
    revoked: bool
    session_version: int


class PairedDeviceEventDict(TypedDict):
    pairing_id: str
    device_id: str
    device_name: str
    public_key_short: str
    server_cert_short: str
    paired_at: float


class DownloadProgressDict(TypedDict):
    running: bool
    phase: str
    progress: float
    downloaded_bytes: int
    total_bytes: int
    mirror: str
    error: str


class BinaryStatusDict(TypedDict):
    version: str
    platform: str
    asset_name: str
    expected_sha256: str
    installed: bool
    cli_installed: bool
    missing_runtime_files: list[str]
    binary_path: str
    cli_path: str
    binary_sha256: str
    download: DownloadProgressDict


class TunnelConnectorDict(TypedDict):
    url: str
    status: Literal["connected", "disconnected", "connecting", "unknown"]


class TunnelPeerDict(TypedDict):
    ipv4: str
    hostname: str
    is_local: bool
    is_public_server: bool
    route_type: Literal["local", "p2p", "relay"]
    cost: str
    lat_ms: str
    loss_rate: str
    rx_bytes: str
    tx_bytes: str
    tunnel_proto: str
    nat_type: str
    version: str


class TunnelTelemetrySummaryDict(TypedDict):
    connected_connectors: int
    total_connectors: int
    connected_clients: int
    p2p_clients: int
    relay_clients: int


class TunnelTelemetryDict(TypedDict):
    available: bool
    cli_available: bool
    uptime_seconds: float
    rpc_port: int
    virtual_ipv4: str
    hostname: str
    easytier_version: str
    udp_nat_type: str
    tcp_nat_type: str
    connectors: list[TunnelConnectorDict]
    peers: list[TunnelPeerDict]
    summary: TunnelTelemetrySummaryDict
    collected_at: float
    error: str


class PublicNodeDict(TypedDict):
    id: int
    name: str
    address: str
    protocol: str
    host_display: str
    version: str
    description: str
    allow_relay: bool
    is_online: bool
    load_available: bool
    current_connections: int
    max_connections: int
    load_ratio: float | None
    response_time_ms: int | None
    uptime_24h: float | None
    uptime_30d: float | None
    tags: list[str]
    secure_mode: bool


class PollStatusDict(TypedDict):
    enabled: bool
    interval_minutes: int
    retry_count: int
    retry_delay_seconds: int
    running: bool
    current_attempt: int
    last_attempt_at: float
    next_poll_at: float
    api_url: str


class NodesPageDict(TypedDict):
    nodes: list[PublicNodeDict]
    total: int
    source: NodeDirectorySource
    fetched_at: float
    server_info: str
    fetch_error: str
    poll: PollStatusDict


class RuntimeBridgeProfileDict(TypedDict):
    peers: list[str]
    tunnel_flags: TunnelFlagsDict


class PairingPayloadDict(TypedDict):
    pairing_id: str
    pairing_code: str
    qr_svg: str
    created_at: float
    expires_at: float
    ttl_seconds: float
    stage: str
    pending_device_id: str
    pending_device_model: str
    pending_key_short: str


class UpstreamOverviewDict(TypedDict):
    base_url: str
    source: str
    loopback_allowed: bool
    warning: str


class DirectorySummaryDict(TypedDict):
    total: int
    source: str
    fetched_at: float
    fetch_error: str
    poll: PollStatusDict


class BridgeOverviewDict(TypedDict):
    state: str
    uptime_seconds: float
    settings: BridgeSettingsDict
    cert_fingerprint_short: str
    selected_peers: list[str]
    custom_peers: list[str]
    effective_peers: list[str]
    relay_warning: bool
    active_device_count: int
    devices: list[DeviceSummaryDict]
    upstream: UpstreamOverviewDict
    last_error: str
    binary: BinaryStatusDict
    telemetry: TunnelTelemetryDict
    pairing: PairingPayloadDict | None
    last_paired_event: PairedDeviceEventDict | None
    directory_summary: DirectorySummaryDict


class CustomPeerEntryDict(TypedDict):
    address: str
    protocol: str
    host_display: str


class NodesListResponseDict(NodesPageDict):
    selected_peers: list[str]
    custom_peers: list[str]
    custom_peer_entries: list[CustomPeerEntryDict]
    relay_warning: bool


class PeersSavedDict(TypedDict):
    selected_peers: list[str]
    custom_peers: list[str]
    effective_peers: list[str]
    relay_warning: bool


class SettingsSavedDict(TypedDict):
    settings: BridgeSettingsDict
    restart_required: bool


class ApiErrorDict(TypedDict):
    ok: Literal[False]
    error: str
