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
    peer_id: int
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


class ClientReportedLinkDict(TypedDict):
    remote_peer_id: int | None
    remote_hostname: str
    remote_ipv4: str
    is_public_server: bool
    tunnel_protos: list[str]
    latency_ms: float | None
    loss_rate: float | None
    rx_bytes: int
    tx_bytes: int
    fec_active: bool


class ClientTelemetryReportDict(TypedDict):
    device_id: str
    local_peer_id: int | None
    local_virtual_ipv4: str
    local_udp_nat_type: str
    local_tcp_nat_type: str
    route_mode: Literal["p2p", "relay", "connecting"]
    host_next_hop_peer_id: int | None
    direct_links: list[ClientReportedLinkDict]
    reported_at: float


class TopologyConnDetailDict(TypedDict):
    conn_id: str
    tunnel_type: str
    local_addr: str
    remote_addr: str
    latency_ms: float | None
    loss_rate: float | None
    rx_bytes: int
    tx_bytes: int
    rx_packets: int
    tx_packets: int
    is_client: bool
    fec_active: bool
    fec_tx_sources: int
    fec_tx_repairs: int
    fec_rx_sources: int
    fec_rx_repairs: int
    fec_recovered: int


class TopologyNodeDict(TypedDict):
    id: str
    role: Literal["host", "relay", "client"]
    peer_id: int | None
    label: str
    hostname: str
    device_id: str | None
    ipv4: str
    version: str
    udp_nat_type: str
    tcp_nat_type: str
    status: Literal["online", "connecting", "disconnected"]
    is_public_server: bool
    avoid_relay_data: bool
    active_ws_count: int
    telemetry_source: Literal["host_cli", "peer_center", "client_report", "connector"]


class TopologyEdgeDict(TypedDict):
    id: str
    source: str
    target: str
    kind: Literal["p2p_direct", "relay_link", "client_mesh", "connector_pending"]
    is_active_path: bool
    is_latency_first_path: bool
    latency_ms: float | None
    forward_latency_ms: float | None
    reverse_latency_ms: float | None
    loss_rate: float | None
    protocols: list[str]
    rx_bytes: int | None
    tx_bytes: int | None
    conn_count: int
    fec_active: bool
    conns: list[TopologyConnDetailDict]
    metrics_source: Literal["host_direct", "client_report", "peer_center_only", "connector"]


class TopologyRoutePathDict(TypedDict):
    target_node_id: str
    mode: Literal["p2p", "relay"]
    hop_node_ids: list[str]
    cost: int
    path_latency_ms: float | None
    latency_first_hop_node_ids: list[str]
    latency_first_cost: int | None
    latency_first_ms: float | None


class TopologyGraphDict(TypedDict):
    available: bool
    host_node_id: str
    nodes: list[TopologyNodeDict]
    edges: list[TopologyEdgeDict]
    routes: list[TopologyRoutePathDict]
    client_report_count: int
    collected_at: float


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
    topology: TopologyGraphDict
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
