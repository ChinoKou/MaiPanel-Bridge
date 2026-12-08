"""EasyTier 全网拓扑图解析、PeerCenter 邻接合并与客户端遥测融合构建器。"""

from collections.abc import Mapping, Sequence
from typing import Literal

from pydantic import BaseModel, ConfigDict

from ..core.schemas import (
    ClientTelemetryReportDict,
    DeviceSummaryDict,
    TopologyConnDetailDict,
    TopologyEdgeDict,
    TopologyGraphDict,
    TopologyNodeDict,
    TopologyRoutePathDict,
    TunnelConnectorDict,
    TunnelPeerDict,
)

_NAT_TYPE_BY_INT: dict[int, str] = {
    0: "Unknown",
    1: "OpenInternet",
    2: "NoPAT",
    3: "FullCone",
    4: "Restricted",
    5: "PortRestricted",
    6: "Symmetric",
    7: "SymUdpFirewall",
    8: "SymmetricEasyInc",
    9: "SymmetricEasyDec",
}


def normalize_nat_type(raw: int | str | None) -> str:
    """将 EasyTier STUN NAT 类型整数或字符串归一为可读名称。"""
    if raw is None:
        return "Unknown"
    if isinstance(raw, int):
        return _NAT_TYPE_BY_INT.get(raw, "Unknown")
    cleaned = raw.strip()
    return cleaned or "Unknown"


def format_decimal_bytes(num_bytes: int) -> str:
    """按十进制单位格式化流量字节数，与 easytier-cli 输出口径一致。"""
    value = float(max(0, num_bytes))
    for unit in ("B", "kB", "MB", "GB", "TB"):
        if value < 1000.0 or unit == "TB":
            if unit == "B":
                return f"{int(value)} B"
            return f"{value:.2f} {unit}"
        value /= 1000.0
    return f"{num_bytes} B"


def _format_u32_ipv4(raw_addr: int) -> str:
    if raw_addr <= 0:
        return ""
    a = (raw_addr >> 24) & 0xFF
    b = (raw_addr >> 16) & 0xFF
    c = (raw_addr >> 8) & 0xFF
    d = raw_addr & 0xFF
    return f"{a}.{b}.{c}.{d}"


def _parse_peer_id(raw: int | str | None) -> int | None:
    if isinstance(raw, bool) or raw is None:
        return None
    if isinstance(raw, int):
        return raw if raw > 0 else None
    cleaned = raw.strip()
    if not cleaned:
        return None
    try:
        parsed = int(cleaned)
    except ValueError:
        return None
    return parsed if parsed > 0 else None


class _VerboseIpv4Addr(BaseModel):
    model_config = ConfigDict(extra="ignore")

    addr: int = 0


class _VerboseIpv4Inet(BaseModel):
    model_config = ConfigDict(extra="ignore")

    address: _VerboseIpv4Addr | None = None
    network_length: int = 24


class _VerboseStunInfo(BaseModel):
    model_config = ConfigDict(extra="ignore")

    udp_nat_type: int | str | None = None
    tcp_nat_type: int | str | None = None


class _VerboseFeatureFlag(BaseModel):
    model_config = ConfigDict(extra="ignore")

    is_public_server: bool = False
    avoid_relay_data: bool = False


class _VerboseUrlField(BaseModel):
    model_config = ConfigDict(extra="ignore")

    url: str = ""


class _VerboseTunnelInfo(BaseModel):
    model_config = ConfigDict(extra="ignore")

    tunnel_type: str = ""
    local_addr: _VerboseUrlField | str | None = None
    remote_addr: _VerboseUrlField | str | None = None


class _VerboseConnStats(BaseModel):
    model_config = ConfigDict(extra="ignore")

    rx_bytes: int = 0
    tx_bytes: int = 0
    rx_packets: int = 0
    tx_packets: int = 0
    latency_us: int = 0


class _VerboseConnFec(BaseModel):
    model_config = ConfigDict(extra="ignore")

    active: bool = False
    tx_sources: int = 0
    tx_repairs: int = 0
    rx_sources: int = 0
    rx_repairs: int = 0
    recovered: int = 0


class _VerbosePeerConn(BaseModel):
    model_config = ConfigDict(extra="ignore")

    conn_id: str = ""
    tunnel: _VerboseTunnelInfo | None = None
    stats: _VerboseConnStats | None = None
    loss_rate: float | None = None
    is_client: bool = False
    is_closed: bool = False
    fec: _VerboseConnFec | None = None


class _VerbosePeerInfo(BaseModel):
    model_config = ConfigDict(extra="ignore")

    peer_id: int = 0
    conns: list[_VerbosePeerConn] = []


class _VerboseRoute(BaseModel):
    model_config = ConfigDict(extra="ignore")

    peer_id: int = 0
    ipv4_addr: _VerboseIpv4Inet | str | None = None
    next_hop_peer_id: int = 0
    cost: int = 1
    path_latency: int = 0
    hostname: str = ""
    stun_info: _VerboseStunInfo | None = None
    version: str = ""
    feature_flag: _VerboseFeatureFlag | None = None
    next_hop_peer_id_latency_first: int | None = None
    cost_latency_first: int | None = None
    path_latency_latency_first: int | None = None


class _VerbosePeerRoutePair(BaseModel):
    model_config = ConfigDict(extra="ignore")

    route: _VerboseRoute | None = None
    peer: _VerbosePeerInfo | None = None


class _PeerCenterDirectItem(BaseModel):
    model_config = ConfigDict(extra="ignore")

    node_id: int | str = ""
    hostname: str = ""
    ipv4: str = ""
    latency_ms: int | float | None = None


class _PeerCenterRow(BaseModel):
    model_config = ConfigDict(extra="ignore")

    node_id: int | str = ""
    hostname: str = ""
    ipv4: str = ""
    direct_peers: list[_PeerCenterDirectItem] = []


class ParsedVerbosePeer:
    """从 easytier-cli -v peer 解析出的单个远端节点路由与物理连接明细。"""

    def __init__(
        self,
        *,
        peer_id: int,
        ipv4: str,
        hostname: str,
        is_public_server: bool,
        avoid_relay_data: bool,
        cost: int,
        path_latency_ms: float | None,
        next_hop_peer_id: int | None,
        cost_latency_first: int | None,
        path_latency_latency_first_ms: float | None,
        next_hop_peer_id_latency_first: int | None,
        udp_nat_type: str,
        tcp_nat_type: str,
        version: str,
        conns: list[TopologyConnDetailDict],
    ) -> None:
        self.peer_id = peer_id
        self.ipv4 = ipv4
        self.hostname = hostname
        self.is_public_server = is_public_server
        self.avoid_relay_data = avoid_relay_data
        self.cost = cost
        self.path_latency_ms = path_latency_ms
        self.next_hop_peer_id = next_hop_peer_id
        self.cost_latency_first = cost_latency_first
        self.path_latency_latency_first_ms = path_latency_latency_first_ms
        self.next_hop_peer_id_latency_first = next_hop_peer_id_latency_first
        self.udp_nat_type = udp_nat_type
        self.tcp_nat_type = tcp_nat_type
        self.version = version
        self.conns = conns


def _extract_url_str(raw: _VerboseUrlField | str | None) -> str:
    if isinstance(raw, _VerboseUrlField):
        return raw.url.strip()
    if isinstance(raw, str):
        return raw.strip()
    return ""


def _extract_ipv4_str(raw: _VerboseIpv4Inet | str | None) -> str:
    if isinstance(raw, str):
        return raw.split("/", 1)[0].strip()
    if isinstance(raw, _VerboseIpv4Inet) and raw.address is not None:
        return _format_u32_ipv4(raw.address.addr)
    return ""


def is_verbose_peer_payload(payload: object) -> bool:
    """判断 peer 响应是否为 easytier-cli -v peer 输出的 PeerRoutePair 结构。"""
    if not isinstance(payload, list) or not payload:
        return False
    first = payload[0]
    return isinstance(first, dict) and ("route" in first or "peer" in first)


def parse_verbose_peer_pairs(payload: object) -> list[ParsedVerbosePeer]:
    """解析 easytier-cli -v peer 输出的全部远端路由与底层物理连接。"""
    if not isinstance(payload, list):
        return []
    parsed: list[ParsedVerbosePeer] = []
    for raw_item in payload:
        if not isinstance(raw_item, dict):
            continue
        pair = _VerbosePeerRoutePair.model_validate(raw_item)
        route = pair.route
        if route is None or route.peer_id <= 0:
            continue

        conns: list[TopologyConnDetailDict] = []
        if pair.peer is not None:
            for conn in pair.peer.conns:
                if conn.is_closed:
                    continue
                stats = conn.stats
                lat_ms: float | None = None
                if stats is not None and stats.latency_us > 0:
                    lat_ms = round(stats.latency_us / 1000.0, 2)
                fec = conn.fec
                conns.append(
                    {
                        "conn_id": conn.conn_id,
                        "tunnel_type": (conn.tunnel.tunnel_type.strip().lower() if conn.tunnel is not None else ""),
                        "local_addr": _extract_url_str(conn.tunnel.local_addr if conn.tunnel is not None else None),
                        "remote_addr": _extract_url_str(conn.tunnel.remote_addr if conn.tunnel is not None else None),
                        "latency_ms": lat_ms,
                        "loss_rate": round(float(conn.loss_rate), 4) if conn.loss_rate is not None else None,
                        "rx_bytes": int(stats.rx_bytes) if stats is not None else 0,
                        "tx_bytes": int(stats.tx_bytes) if stats is not None else 0,
                        "rx_packets": int(stats.rx_packets) if stats is not None else 0,
                        "tx_packets": int(stats.tx_packets) if stats is not None else 0,
                        "is_client": bool(conn.is_client),
                        "fec_active": bool(fec.active) if fec is not None else False,
                        "fec_tx_sources": int(fec.tx_sources) if fec is not None else 0,
                        "fec_tx_repairs": int(fec.tx_repairs) if fec is not None else 0,
                        "fec_rx_sources": int(fec.rx_sources) if fec is not None else 0,
                        "fec_rx_repairs": int(fec.rx_repairs) if fec is not None else 0,
                        "fec_recovered": int(fec.recovered) if fec is not None else 0,
                    }
                )

        is_public = bool(
            (route.feature_flag is not None and route.feature_flag.is_public_server)
            or route.hostname.startswith("PublicServer_")
        )
        avoid_relay = bool(route.feature_flag is not None and route.feature_flag.avoid_relay_data)
        cost = max(1, int(route.cost))
        path_lat = float(route.path_latency) if route.path_latency > 0 else None
        lf_cost = max(1, int(route.cost_latency_first)) if route.cost_latency_first is not None else None
        lf_lat = (
            float(route.path_latency_latency_first)
            if route.path_latency_latency_first is not None and route.path_latency_latency_first > 0
            else None
        )
        next_hop = route.next_hop_peer_id if route.next_hop_peer_id > 0 else None
        next_hop_lf = (
            route.next_hop_peer_id_latency_first
            if route.next_hop_peer_id_latency_first is not None and route.next_hop_peer_id_latency_first > 0
            else None
        )
        udp_nat = normalize_nat_type(route.stun_info.udp_nat_type if route.stun_info is not None else None)
        tcp_nat = normalize_nat_type(route.stun_info.tcp_nat_type if route.stun_info is not None else None)

        parsed.append(
            ParsedVerbosePeer(
                peer_id=route.peer_id,
                ipv4=_extract_ipv4_str(route.ipv4_addr),
                hostname=route.hostname.strip(),
                is_public_server=is_public,
                avoid_relay_data=avoid_relay,
                cost=cost,
                path_latency_ms=path_lat,
                next_hop_peer_id=next_hop,
                cost_latency_first=lf_cost,
                path_latency_latency_first_ms=lf_lat,
                next_hop_peer_id_latency_first=next_hop_lf,
                udp_nat_type=udp_nat,
                tcp_nat_type=tcp_nat,
                version=route.version.strip() or "unknown",
                conns=conns,
            )
        )
    return parsed


def verbose_peer_to_summary_dict(item: ParsedVerbosePeer) -> TunnelPeerDict:
    """将 verbose PeerRoutePair 转换为兼容既有前端接口的 TunnelPeerDict。"""
    route_type: Literal["local", "p2p", "relay"] = "p2p" if item.cost == 1 else "relay"
    cost_label = "p2p" if item.cost == 1 else f"relay({item.cost})"
    conn_latencies = [c["latency_ms"] for c in item.conns if c["latency_ms"] is not None]
    if item.cost == 1 and conn_latencies:
        lat_val = min(conn_latencies)
    elif item.path_latency_latency_first_ms is not None:
        lat_val = item.path_latency_latency_first_ms
    elif item.path_latency_ms is not None:
        lat_val = item.path_latency_ms
    else:
        lat_val = None

    loss_values = [c["loss_rate"] for c in item.conns if c["loss_rate"] is not None]
    loss_text = f"{(sum(loss_values) / len(loss_values)) * 100.0:.1f}%" if loss_values else "-"
    rx_total = sum(c["rx_bytes"] for c in item.conns)
    tx_total = sum(c["tx_bytes"] for c in item.conns)
    protos = list(dict.fromkeys(c["tunnel_type"] for c in item.conns if c["tunnel_type"]))

    return {
        "peer_id": item.peer_id,
        "ipv4": item.ipv4,
        "hostname": item.hostname,
        "is_local": False,
        "is_public_server": item.is_public_server,
        "route_type": route_type,
        "cost": cost_label,
        "lat_ms": f"{lat_val:.2f}" if lat_val is not None else "-",
        "loss_rate": loss_text,
        "rx_bytes": format_decimal_bytes(rx_total) if item.conns else "-",
        "tx_bytes": format_decimal_bytes(tx_total) if item.conns else "-",
        "tunnel_proto": ",".join(protos) if protos else "-",
        "nat_type": item.udp_nat_type,
        "version": item.version,
    }


def _strip_public_prefix(hostname: str) -> str:
    if hostname.startswith("PublicServer_"):
        return hostname.removeprefix("PublicServer_") or hostname
    return hostname


def _canonical_edge_id(node_a: str, node_b: str) -> tuple[str, str, str]:
    if node_a <= node_b:
        return f"{node_a}--{node_b}", node_a, node_b
    return f"{node_b}--{node_a}", node_b, node_a


def _match_device(
    *,
    hostname: str,
    devices_by_id: Mapping[str, DeviceSummaryDict],
    active_devices: Sequence[DeviceSummaryDict],
    total_clients: int,
) -> DeviceSummaryDict | None:
    cleaned = hostname.strip()
    if cleaned and cleaned in devices_by_id:
        return devices_by_id[cleaned]
    is_generic = not cleaned or cleaned.lower() in {"localhost", "android"}
    if is_generic and total_clients == 1 and len(active_devices) == 1:
        return active_devices[0]
    return None


def _trace_hop_chain(
    *,
    host_node_id: str,
    target_peer_id: int,
    next_hop_peer_id: int | None,
    cost: int,
    relay_peer_ids: set[int],
    adjacency: Mapping[str, set[str]],
) -> list[str]:
    target_node_id = f"peer:{target_peer_id}"
    if cost <= 1:
        return [host_node_id, target_node_id]

    if next_hop_peer_id is not None and next_hop_peer_id != target_peer_id:
        hop_id = f"peer:{next_hop_peer_id}"
        return [host_node_id, hop_id, target_node_id]

    # 缺少 next_hop 时通过邻接表查找共同直连中转节点。
    host_neighbors = adjacency.get(host_node_id, set())
    target_neighbors = adjacency.get(target_node_id, set())
    common_relays = sorted(
        nid for nid in (host_neighbors & target_neighbors) if nid.startswith("peer:") and int(nid[5:]) in relay_peer_ids
    )
    if common_relays:
        return [host_node_id, common_relays[0], target_node_id]
    return [host_node_id, target_node_id]


def _classify_edge_kind(
    role_a: Literal["host", "relay", "client"],
    role_b: Literal["host", "relay", "client"],
) -> Literal["p2p_direct", "relay_link", "client_mesh"]:
    pair = {role_a, role_b}
    if "relay" in pair:
        return "relay_link"
    if pair == {"host", "client"}:
        return "p2p_direct"
    return "client_mesh"


def build_topology_graph(
    *,
    host_peer_id: int | None,
    host_ipv4: str,
    host_hostname: str,
    host_version: str,
    host_udp_nat: str,
    host_tcp_nat: str,
    verbose_peers: Sequence[ParsedVerbosePeer],
    fallback_peers: Sequence[TunnelPeerDict],
    peer_center_payload: object,
    connectors: Sequence[TunnelConnectorDict],
    devices: Sequence[DeviceSummaryDict],
    active_ws_counts: Mapping[str, int],
    client_reports: Mapping[str, ClientTelemetryReportDict],
    collected_at: float,
) -> TopologyGraphDict:
    """融合本机 CLI、PeerCenter 全网邻接表、已授权设备与客户端遥测，构建完整拓扑图。"""
    devices_by_id: dict[str, DeviceSummaryDict] = {item["device_id"]: item for item in devices}
    active_devices = [item for item in devices if not item["revoked"]]

    resolved_host_peer_id = host_peer_id
    if resolved_host_peer_id is None:
        for peer in fallback_peers:
            if peer["is_local"] and peer["peer_id"] > 0:
                resolved_host_peer_id = peer["peer_id"]
                break

    host_node_id = f"peer:{resolved_host_peer_id}" if resolved_host_peer_id is not None else "host:local"
    nodes: dict[str, TopologyNodeDict] = {}

    if host_ipv4 or host_hostname or verbose_peers or fallback_peers or connectors:
        nodes[host_node_id] = {
            "id": host_node_id,
            "role": "host",
            "peer_id": resolved_host_peer_id,
            "label": host_hostname or "MaiBot 宿主机",
            "hostname": host_hostname or "maipanel-bridge-host",
            "device_id": None,
            "ipv4": host_ipv4,
            "version": host_version,
            "udp_nat_type": host_udp_nat,
            "tcp_nat_type": host_tcp_nat,
            "status": "online",
            "is_public_server": False,
            "avoid_relay_data": False,
            "active_ws_count": sum(active_ws_counts.values()),
            "telemetry_source": "host_cli",
        }

    client_count = sum(1 for item in verbose_peers if not item.is_public_server)
    if not verbose_peers:
        client_count = sum(1 for item in fallback_peers if not item["is_local"] and not item["is_public_server"])

    relay_peer_ids: set[int] = set()
    device_id_to_node_id: dict[str, str] = {}

    # 1. 注册来自 -v peer 的全部远端节点
    for item in verbose_peers:
        node_id = f"peer:{item.peer_id}"
        role: Literal["host", "relay", "client"] = "relay" if item.is_public_server else "client"
        if role == "relay":
            relay_peer_ids.add(item.peer_id)
            label = _strip_public_prefix(item.hostname) or item.ipv4 or f"Peer #{item.peer_id}"
            matched_dev = None
        else:
            matched_dev = _match_device(
                hostname=item.hostname,
                devices_by_id=devices_by_id,
                active_devices=active_devices,
                total_clients=client_count,
            )
            label = (
                matched_dev["device_name"]
                if matched_dev is not None
                else (item.hostname or item.ipv4 or f"Peer #{item.peer_id}")
            )
        dev_id = matched_dev["device_id"] if matched_dev is not None else None
        if dev_id is not None:
            device_id_to_node_id[dev_id] = node_id
        nodes[node_id] = {
            "id": node_id,
            "role": role,
            "peer_id": item.peer_id,
            "label": label,
            "hostname": item.hostname,
            "device_id": dev_id,
            "ipv4": item.ipv4,
            "version": item.version,
            "udp_nat_type": item.udp_nat_type,
            "tcp_nat_type": item.tcp_nat_type,
            "status": "online",
            "is_public_server": item.is_public_server,
            "avoid_relay_data": item.avoid_relay_data,
            "active_ws_count": active_ws_counts.get(dev_id, 0) if dev_id is not None else 0,
            "telemetry_source": "host_cli",
        }

    # 兼容精简版 peer_payload（当未提供 verbose_peers 时）
    if not verbose_peers:
        for idx, peer in enumerate(fallback_peers):
            if peer["is_local"]:
                continue
            node_id = f"peer:{peer['peer_id']}" if peer["peer_id"] > 0 else f"peer-fallback:{idx}"
            role = "relay" if peer["is_public_server"] else "client"
            if role == "relay" and peer["peer_id"] > 0:
                relay_peer_ids.add(peer["peer_id"])
            matched_dev = (
                None
                if role == "relay"
                else _match_device(
                    hostname=peer["hostname"],
                    devices_by_id=devices_by_id,
                    active_devices=active_devices,
                    total_clients=client_count,
                )
            )
            dev_id = matched_dev["device_id"] if matched_dev is not None else None
            if dev_id is not None:
                device_id_to_node_id[dev_id] = node_id
            label = (
                _strip_public_prefix(peer["hostname"])
                if role == "relay"
                else (matched_dev["device_name"] if matched_dev is not None else (peer["hostname"] or peer["ipv4"]))
            )
            nodes[node_id] = {
                "id": node_id,
                "role": role,
                "peer_id": peer["peer_id"] if peer["peer_id"] > 0 else None,
                "label": label or node_id,
                "hostname": peer["hostname"],
                "device_id": dev_id,
                "ipv4": peer["ipv4"],
                "version": peer["version"],
                "udp_nat_type": peer["nat_type"],
                "tcp_nat_type": "Unknown",
                "status": "online",
                "is_public_server": peer["is_public_server"],
                "avoid_relay_data": False,
                "active_ws_count": active_ws_counts.get(dev_id, 0) if dev_id is not None else 0,
                "telemetry_source": "host_cli",
            }

    edges: dict[str, TopologyEdgeDict] = {}
    adjacency: dict[str, set[str]] = {}

    def _link_adj(a: str, b: str) -> None:
        adjacency.setdefault(a, set()).add(b)
        adjacency.setdefault(b, set()).add(a)

    # 2. 合并 PeerCenter 全网直连邻接表（仅补充当前在线节点之间的边，避免已下线 peer 残留）
    if isinstance(peer_center_payload, list):
        for raw_row in peer_center_payload:
            if not isinstance(raw_row, dict):
                continue
            row = _PeerCenterRow.model_validate(raw_row)
            src_pid = _parse_peer_id(row.node_id)
            if src_pid is None:
                continue
            src_id = f"peer:{src_pid}"
            if src_id not in nodes:
                continue
            for direct in row.direct_peers:
                dst_pid = _parse_peer_id(direct.node_id)
                if dst_pid is None or dst_pid == src_pid:
                    continue
                dst_id = f"peer:{dst_pid}"
                if dst_id not in nodes:
                    continue
                edge_id, left, right = _canonical_edge_id(src_id, dst_id)
                lat_val = (
                    round(float(direct.latency_ms), 2)
                    if direct.latency_ms is not None and float(direct.latency_ms) > 0
                    else None
                )
                is_forward = src_id == left
                existing = edges.get(edge_id)
                if existing is None:
                    edges[edge_id] = {
                        "id": edge_id,
                        "source": left,
                        "target": right,
                        "kind": _classify_edge_kind(nodes[left]["role"], nodes[right]["role"]),
                        "is_active_path": False,
                        "is_latency_first_path": False,
                        "latency_ms": lat_val,
                        "forward_latency_ms": lat_val if is_forward else None,
                        "reverse_latency_ms": None if is_forward else lat_val,
                        "loss_rate": None,
                        "protocols": [],
                        "rx_bytes": None,
                        "tx_bytes": None,
                        "conn_count": 1,
                        "fec_active": False,
                        "conns": [],
                        "metrics_source": "peer_center_only",
                    }
                elif lat_val is not None:
                    if is_forward:
                        existing["forward_latency_ms"] = lat_val
                    else:
                        existing["reverse_latency_ms"] = lat_val
                    prev_lat = existing["latency_ms"]
                    existing["latency_ms"] = lat_val if prev_lat is None else round(min(prev_lat, lat_val), 2)
                _link_adj(left, right)

    # 3. 写入宿主机直连物理隧道明细（覆盖同边延迟、丢包、协议、流量与 FEC）
    if host_node_id in nodes:
        for item in verbose_peers:
            if not item.conns:
                continue
            target_id = f"peer:{item.peer_id}"
            if target_id not in nodes:
                continue
            edge_id, left, right = _canonical_edge_id(host_node_id, target_id)
            prev_edge = edges.get(edge_id)
            conn_lats = [c["latency_ms"] for c in item.conns if c["latency_ms"] is not None]
            loss_vals = [c["loss_rate"] for c in item.conns if c["loss_rate"] is not None]
            protos = list(dict.fromkeys(c["tunnel_type"] for c in item.conns if c["tunnel_type"]))
            measured_lat = round(min(conn_lats), 2) if conn_lats else (prev_edge["latency_ms"] if prev_edge else None)
            host_is_left = host_node_id == left
            fwd_lat = measured_lat if host_is_left else (prev_edge["forward_latency_ms"] if prev_edge else None)
            rev_lat = (prev_edge["reverse_latency_ms"] if prev_edge else None) if host_is_left else measured_lat
            edges[edge_id] = {
                "id": edge_id,
                "source": left,
                "target": right,
                "kind": _classify_edge_kind(nodes[left]["role"], nodes[right]["role"]),
                "is_active_path": False,
                "is_latency_first_path": False,
                "latency_ms": measured_lat,
                "forward_latency_ms": fwd_lat,
                "reverse_latency_ms": rev_lat,
                "loss_rate": round(sum(loss_vals) / len(loss_vals), 4) if loss_vals else None,
                "protocols": protos,
                "rx_bytes": sum(c["rx_bytes"] for c in item.conns),
                "tx_bytes": sum(c["tx_bytes"] for c in item.conns),
                "conn_count": len(item.conns),
                "fec_active": any(c["fec_active"] for c in item.conns),
                "conns": list(item.conns),
                "metrics_source": "host_direct",
            }
            _link_adj(left, right)

        if not verbose_peers:
            for idx, peer in enumerate(fallback_peers):
                if peer["is_local"] or peer["route_type"] != "p2p":
                    continue
                target_id = f"peer:{peer['peer_id']}" if peer["peer_id"] > 0 else f"peer-fallback:{idx}"
                if target_id not in nodes:
                    continue
                edge_id, left, right = _canonical_edge_id(host_node_id, target_id)
                prev_edge = edges.get(edge_id)
                lat_num: float | None = None
                try:
                    lat_parsed = float(peer["lat_ms"])
                    if lat_parsed > 0:
                        lat_num = round(lat_parsed, 2)
                except ValueError:
                    lat_num = None
                loss_num: float | None = None
                if peer["loss_rate"].endswith("%"):
                    try:
                        loss_num = round(float(peer["loss_rate"].rstrip("%")) / 100.0, 4)
                    except ValueError:
                        loss_num = None
                protos = [p.strip().lower() for p in peer["tunnel_proto"].split(",") if p.strip() and p.strip() != "-"]
                host_is_left = host_node_id == left
                edges[edge_id] = {
                    "id": edge_id,
                    "source": left,
                    "target": right,
                    "kind": _classify_edge_kind(nodes[left]["role"], nodes[right]["role"]),
                    "is_active_path": False,
                    "is_latency_first_path": False,
                    "latency_ms": lat_num,
                    "forward_latency_ms": lat_num
                    if host_is_left
                    else (prev_edge["forward_latency_ms"] if prev_edge else None),
                    "reverse_latency_ms": (prev_edge["reverse_latency_ms"] if prev_edge else None)
                    if host_is_left
                    else lat_num,
                    "loss_rate": loss_num,
                    "protocols": protos,
                    "rx_bytes": None,
                    "tx_bytes": None,
                    "conn_count": max(1, len(protos)),
                    "fec_active": False,
                    "conns": [],
                    "metrics_source": "host_direct",
                }
                _link_adj(left, right)

    # 4. 融合 MaiPanel 客户端主动上报的后半段链路明细（丢包率、协议、流量、FEC）
    valid_report_count = 0
    for device_id, report in client_reports.items():
        client_node_id = device_id_to_node_id.get(device_id)
        if client_node_id is None and report["local_peer_id"] is not None:
            candidate = f"peer:{report['local_peer_id']}"
            if candidate in nodes:
                client_node_id = candidate
        if client_node_id is None or client_node_id not in nodes:
            continue
        valid_report_count += 1
        client_node = nodes[client_node_id]
        if report["local_udp_nat_type"] and client_node["udp_nat_type"] == "Unknown":
            client_node["udp_nat_type"] = report["local_udp_nat_type"]
        if report["local_tcp_nat_type"] and client_node["tcp_nat_type"] == "Unknown":
            client_node["tcp_nat_type"] = report["local_tcp_nat_type"]
        if report["local_virtual_ipv4"] and not client_node["ipv4"]:
            client_node["ipv4"] = report["local_virtual_ipv4"]

        for link in report["direct_links"]:
            remote_node_id: str | None = None
            if link["remote_peer_id"] is not None and link["remote_peer_id"] > 0:
                candidate_remote = f"peer:{link['remote_peer_id']}"
                if candidate_remote in nodes:
                    remote_node_id = candidate_remote
            if remote_node_id is None and link["remote_hostname"]:
                wanted_host = link["remote_hostname"].strip().lower()
                for nid, n_info in nodes.items():
                    if n_info["hostname"].strip().lower() == wanted_host:
                        remote_node_id = nid
                        break
            if remote_node_id is None or remote_node_id == client_node_id:
                continue

            edge_id, left, right = _canonical_edge_id(client_node_id, remote_node_id)
            existing = edges.get(edge_id)
            # 宿主机直连边以宿主机实测为准，仅补齐非宿主机直连边（尤其是中转节点 ↔ 手机后半段）。
            if existing is not None and existing["metrics_source"] == "host_direct":
                continue

            protos = list(dict.fromkeys(p.strip().lower() for p in link["tunnel_protos"] if p.strip()))
            merged_lat = (
                round(float(link["latency_ms"]), 2)
                if link["latency_ms"] is not None and link["latency_ms"] > 0
                else (existing["latency_ms"] if existing is not None else None)
            )
            merged_loss = round(float(link["loss_rate"]), 4) if link["loss_rate"] is not None else None
            client_is_left = client_node_id == left
            fwd_lat = (
                merged_lat if client_is_left else (existing["forward_latency_ms"] if existing is not None else None)
            )
            rev_lat = (
                (existing["reverse_latency_ms"] if existing is not None else None) if client_is_left else merged_lat
            )
            edges[edge_id] = {
                "id": edge_id,
                "source": left,
                "target": right,
                "kind": _classify_edge_kind(nodes[left]["role"], nodes[right]["role"]),
                "is_active_path": existing["is_active_path"] if existing is not None else False,
                "is_latency_first_path": existing["is_latency_first_path"] if existing is not None else False,
                "latency_ms": merged_lat,
                "forward_latency_ms": fwd_lat,
                "reverse_latency_ms": rev_lat,
                "loss_rate": merged_loss,
                "protocols": protos,
                "rx_bytes": max(0, int(link["rx_bytes"])),
                "tx_bytes": max(0, int(link["tx_bytes"])),
                "conn_count": max(1, len(protos)),
                "fec_active": bool(link["fec_active"]),
                "conns": [],
                "metrics_source": "client_report",
            }
            _link_adj(left, right)

    # 5. 计算宿主机到各客户端的生效转发路径与延迟优先路径，并在边上高亮标注
    routes: list[TopologyRoutePathDict] = []
    if host_node_id in nodes:
        for item in verbose_peers:
            if item.is_public_server:
                continue
            target_id = f"peer:{item.peer_id}"
            if target_id not in nodes:
                continue
            hops = _trace_hop_chain(
                host_node_id=host_node_id,
                target_peer_id=item.peer_id,
                next_hop_peer_id=item.next_hop_peer_id,
                cost=item.cost,
                relay_peer_ids=relay_peer_ids,
                adjacency=adjacency,
            )
            lf_hops: list[str] = []
            if item.cost_latency_first is not None:
                lf_hops = _trace_hop_chain(
                    host_node_id=host_node_id,
                    target_peer_id=item.peer_id,
                    next_hop_peer_id=item.next_hop_peer_id_latency_first,
                    cost=item.cost_latency_first,
                    relay_peer_ids=relay_peer_ids,
                    adjacency=adjacency,
                )

            for hop_idx in range(len(hops) - 1):
                a, b = hops[hop_idx], hops[hop_idx + 1]
                if a not in nodes or b not in nodes:
                    continue
                e_id, left, right = _canonical_edge_id(a, b)
                if e_id not in edges:
                    edges[e_id] = {
                        "id": e_id,
                        "source": left,
                        "target": right,
                        "kind": _classify_edge_kind(nodes[left]["role"], nodes[right]["role"]),
                        "is_active_path": True,
                        "is_latency_first_path": False,
                        "latency_ms": None,
                        "forward_latency_ms": None,
                        "reverse_latency_ms": None,
                        "loss_rate": None,
                        "protocols": [],
                        "rx_bytes": None,
                        "tx_bytes": None,
                        "conn_count": 1,
                        "fec_active": False,
                        "conns": [],
                        "metrics_source": "peer_center_only",
                    }
                edges[e_id]["is_active_path"] = True

            for hop_idx in range(len(lf_hops) - 1):
                a, b = lf_hops[hop_idx], lf_hops[hop_idx + 1]
                if a not in nodes or b not in nodes:
                    continue
                e_id, _, _ = _canonical_edge_id(a, b)
                if e_id in edges:
                    edges[e_id]["is_latency_first_path"] = True

            direct_lat = edges.get(_canonical_edge_id(host_node_id, target_id)[0], {}).get("latency_ms")
            path_lat_ms = direct_lat if item.cost == 1 and direct_lat is not None else item.path_latency_ms
            routes.append(
                {
                    "target_node_id": target_id,
                    "mode": "p2p" if item.cost == 1 else "relay",
                    "hop_node_ids": hops,
                    "cost": item.cost,
                    "path_latency_ms": round(path_lat_ms, 2) if path_lat_ms is not None else None,
                    "latency_first_hop_node_ids": lf_hops,
                    "latency_first_cost": item.cost_latency_first,
                    "latency_first_ms": (
                        round(item.path_latency_latency_first_ms, 2)
                        if item.path_latency_latency_first_ms is not None
                        else None
                    ),
                }
            )

    # 6. 补充未连通 / 重连中的 connector 节点（已连通的 connector 已有对应 PublicServer 节点，不重复）
    for conn in connectors:
        if conn["status"] == "connected":
            continue
        cid = f"connector:{conn['url']}"
        status: Literal["online", "connecting", "disconnected"] = (
            "connecting" if conn["status"] == "connecting" else "disconnected"
        )
        nodes[cid] = {
            "id": cid,
            "role": "relay",
            "peer_id": None,
            "label": conn["url"],
            "hostname": conn["url"],
            "device_id": None,
            "ipv4": "",
            "version": "",
            "udp_nat_type": "Unknown",
            "tcp_nat_type": "Unknown",
            "status": status,
            "is_public_server": True,
            "avoid_relay_data": False,
            "active_ws_count": 0,
            "telemetry_source": "connector",
        }
        if host_node_id in nodes:
            e_id, left, right = _canonical_edge_id(host_node_id, cid)
            edges[e_id] = {
                "id": e_id,
                "source": left,
                "target": right,
                "kind": "connector_pending",
                "is_active_path": False,
                "is_latency_first_path": False,
                "latency_ms": None,
                "forward_latency_ms": None,
                "reverse_latency_ms": None,
                "loss_rate": None,
                "protocols": [],
                "rx_bytes": None,
                "tx_bytes": None,
                "conn_count": 0,
                "fec_active": False,
                "conns": [],
                "metrics_source": "connector",
            }

    # 稳定排序：host -> relay (online 优先) -> client
    role_rank = {"host": 0, "relay": 1, "client": 2}
    status_rank = {"online": 0, "connecting": 1, "disconnected": 2}
    ordered_nodes = sorted(
        nodes.values(),
        key=lambda n: (role_rank[n["role"]], status_rank[n["status"]], n["label"].lower(), n["id"]),
    )
    ordered_edges = sorted(
        edges.values(),
        key=lambda e: (not e["is_active_path"], e["kind"], e["id"]),
    )

    return {
        "available": bool(ordered_nodes),
        "host_node_id": host_node_id if host_node_id in nodes else "",
        "nodes": ordered_nodes,
        "edges": ordered_edges,
        "routes": routes,
        "client_report_count": valid_report_count,
        "collected_at": collected_at,
    }
