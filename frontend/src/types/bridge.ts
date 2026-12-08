export type ServiceState = "not_installed" | "stopped" | "starting" | "running";

export type RouteKey = "overview" | "nodes" | "tunnel" | "devices" | "core";

export type LogLevelFilter = "ALL" | "INFO" | "WARN" | "ERROR";

export type DefaultProtocol = "tcp" | "udp" | "wg" | "ws" | "wss";

export type CompressAlgo = "None" | "Zstd" | "Lzo";

export type EncryptionAlgo = "aes-gcm" | "aes-256-gcm" | "chacha20";

export type NodeDirectorySource = "live" | "cache" | "seed";

export interface TunnelFlags {
  default_protocol: DefaultProtocol;
  mtu: number;
  latency_first: boolean;
  enable_ipv6: boolean;
  multi_thread: boolean;
  enable_kcp_proxy: boolean;
  enable_quic_proxy: boolean;
  enable_udp_fec: boolean;
  enable_udp_fec_kcp: boolean;
  enable_udp_fec_quic: boolean;
  data_compress_algo: CompressAlgo;
  encryption_algorithm: EncryptionAlgo;
  disable_p2p: boolean;
  disable_udp_hole_punching: boolean;
  disable_tcp_hole_punching: boolean;
  disable_sym_hole_punching: boolean;
}

export interface BridgeSettings {
  service_enabled: boolean;
  overlay_ipv4: string;
  proxy_port: number;
  sni_host: string;
  upstream_url: string;
  custom_mirror_url: string;
  log_level: LogLevelFilter;
  nodes_poll_enabled: boolean;
  nodes_poll_interval_minutes: number;
  nodes_api_url: string;
  session_ttl_hours: number;
  tunnel_flags: TunnelFlags;
}

export interface DeviceSummary {
  device_id: string;
  device_name: string;
  public_key_short: string;
  created_at: number;
  last_seen_at: number;
  revoked: boolean;
  session_version: number;
}

export interface UpstreamOverview {
  base_url: string;
  source: string;
  loopback_allowed: boolean;
  warning: string;
}

export interface DownloadProgress {
  running: boolean;
  phase: string;
  progress: number;
  downloaded_bytes: number;
  total_bytes: number;
  mirror: string;
  error: string;
}

export interface BinaryStatus {
  version: string;
  platform: string;
  asset_name: string;
  expected_sha256: string;
  installed: boolean;
  cli_installed: boolean;
  missing_runtime_files: string[];
  binary_path: string;
  cli_path: string;
  binary_sha256: string;
  download: DownloadProgress;
}

export interface TunnelConnector {
  url: string;
  status: "connected" | "disconnected" | "connecting" | "unknown";
}

export interface TunnelPeer {
  peer_id: number;
  ipv4: string;
  hostname: string;
  is_local: boolean;
  is_public_server: boolean;
  route_type: "local" | "p2p" | "relay";
  cost: string;
  lat_ms: string;
  loss_rate: string;
  rx_bytes: string;
  tx_bytes: string;
  tunnel_proto: string;
  nat_type: string;
  version: string;
}

export interface TopologyConnDetail {
  conn_id: string;
  tunnel_type: string;
  local_addr: string;
  remote_addr: string;
  latency_ms: number | null;
  loss_rate: number | null;
  rx_bytes: number;
  tx_bytes: number;
  rx_packets: number;
  tx_packets: number;
  is_client: boolean;
  fec_active: boolean;
  fec_tx_sources: number;
  fec_tx_repairs: number;
  fec_rx_sources: number;
  fec_rx_repairs: number;
  fec_recovered: number;
}

export interface TopologyNode {
  id: string;
  role: "host" | "relay" | "client";
  peer_id: number | null;
  label: string;
  hostname: string;
  device_id: string | null;
  ipv4: string;
  version: string;
  udp_nat_type: string;
  tcp_nat_type: string;
  status: "online" | "connecting" | "disconnected";
  is_public_server: boolean;
  avoid_relay_data: boolean;
  active_ws_count: number;
  telemetry_source: "host_cli" | "peer_center" | "client_report" | "connector";
}

export interface TopologyEdge {
  id: string;
  source: string;
  target: string;
  kind: "p2p_direct" | "relay_link" | "client_mesh" | "connector_pending";
  is_active_path: boolean;
  is_latency_first_path: boolean;
  latency_ms: number | null;
  forward_latency_ms: number | null;
  reverse_latency_ms: number | null;
  loss_rate: number | null;
  protocols: string[];
  rx_bytes: number | null;
  tx_bytes: number | null;
  conn_count: number;
  fec_active: boolean;
  conns: TopologyConnDetail[];
  metrics_source: "host_direct" | "client_report" | "peer_center_only" | "connector";
}

export interface TopologyRoutePath {
  target_node_id: string;
  mode: "p2p" | "relay";
  hop_node_ids: string[];
  cost: number;
  path_latency_ms: number | null;
  latency_first_hop_node_ids: string[];
  latency_first_cost: number | null;
  latency_first_ms: number | null;
}

export interface TopologyGraph {
  available: boolean;
  host_node_id: string;
  nodes: TopologyNode[];
  edges: TopologyEdge[];
  routes: TopologyRoutePath[];
  client_report_count: number;
  collected_at: number;
}

export interface TunnelTelemetrySummary {
  connected_connectors: number;
  total_connectors: number;
  connected_clients: number;
  p2p_clients: number;
  relay_clients: number;
}

export interface TunnelTelemetry {
  available: boolean;
  cli_available: boolean;
  uptime_seconds: number;
  rpc_port: number;
  virtual_ipv4: string;
  hostname: string;
  easytier_version: string;
  udp_nat_type: string;
  tcp_nat_type: string;
  connectors: TunnelConnector[];
  peers: TunnelPeer[];
  summary: TunnelTelemetrySummary;
  topology?: TopologyGraph;
  collected_at: number;
  error: string;
}

export interface PairingPayload {
  pairing_id: string;
  pairing_code: string;
  qr_svg: string;
  created_at: number;
  expires_at: number;
  ttl_seconds: number;
  stage: string;
  pending_device_id: string;
  pending_device_model: string;
  pending_key_short: string;
}

export interface PairedDeviceEvent {
  pairing_id: string;
  device_id: string;
  device_name: string;
  public_key_short: string;
  server_cert_short: string;
  paired_at: number;
}

export interface PollStatus {
  enabled: boolean;
  interval_minutes: number;
  retry_count: number;
  retry_delay_seconds: number;
  running: boolean;
  current_attempt: number;
  last_attempt_at: number;
  next_poll_at: number;
  api_url: string;
}

export interface DirectorySummary {
  total: number;
  source: NodeDirectorySource;
  fetched_at: number;
  fetch_error: string;
  poll: PollStatus;
}

export interface BridgeOverview {
  state: ServiceState;
  uptime_seconds: number;
  settings: BridgeSettings;
  cert_fingerprint_short: string;
  selected_peers: string[];
  custom_peers: string[];
  effective_peers: string[];
  relay_warning: boolean;
  active_device_count: number;
  devices: DeviceSummary[];
  upstream: UpstreamOverview;
  last_error: string;
  binary: BinaryStatus;
  telemetry: TunnelTelemetry;
  pairing: PairingPayload | null;
  last_paired_event: PairedDeviceEvent | null;
  directory_summary: DirectorySummary;
}

export interface PublicNodeItem {
  id: number;
  name: string;
  address: string;
  protocol: string;
  host_display: string;
  version: string;
  description: string;
  allow_relay: boolean;
  is_online: boolean;
  load_available: boolean;
  current_connections: number;
  max_connections: number;
  load_ratio: number | null;
  response_time_ms: number | null;
  uptime_24h: number | null;
  uptime_30d: number | null;
  tags: string[];
  secure_mode: boolean;
}

export interface CustomPeerEntry {
  address: string;
  protocol: string;
  host_display: string;
}

export interface NodesListResponse {
  nodes: PublicNodeItem[];
  total: number;
  source: NodeDirectorySource;
  fetched_at: number;
  server_info: string;
  fetch_error: string;
  poll: PollStatus;
  selected_peers: string[];
  custom_peers: string[];
  custom_peer_entries: CustomPeerEntry[];
  relay_warning: boolean;
}

export interface PeersSavedResponse {
  selected_peers: string[];
  custom_peers: string[];
  effective_peers: string[];
  relay_warning: boolean;
}

export interface SettingsSavedResponse {
  settings: BridgeSettings;
  restart_required: boolean;
}

export interface LogEntry {
  timestamp: number;
  level: string;
  message: string;
}

export interface LogsResponse {
  entries: LogEntry[];
}
