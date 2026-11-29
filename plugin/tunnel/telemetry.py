"""easytier-cli RPC JSON 响应模型与前端拓扑遥测结构解析器。"""

import time
from typing import Literal

from pydantic import BaseModel, ConfigDict

from ..core.schemas import TunnelConnectorDict, TunnelPeerDict, TunnelTelemetryDict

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

_CONNECTOR_STATUS_BY_INT: dict[int, Literal["connected", "disconnected", "connecting"]] = {
    0: "connected",
    1: "disconnected",
    2: "connecting",
}


class _CliStunInfo(BaseModel):
    model_config = ConfigDict(extra="ignore")

    udp_nat_type: int | str | None = None
    tcp_nat_type: int | str | None = None


class _CliNodeInfo(BaseModel):
    model_config = ConfigDict(extra="ignore")

    ipv4_addr: str | None = None
    hostname: str | None = None
    version: str | None = None
    stun_info: _CliStunInfo | None = None


class _CliPeerItem(BaseModel):
    model_config = ConfigDict(extra="ignore")

    cidr: str = ""
    ipv4: str = ""
    hostname: str = ""
    cost: str = ""
    lat_ms: str = "-"
    loss_rate: str = "-"
    rx_bytes: str = "-"
    tx_bytes: str = "-"
    tunnel_proto: str = "-"
    nat_type: str = "Unknown"
    version: str = ""


class _CliUrlObj(BaseModel):
    model_config = ConfigDict(extra="ignore")

    url: str = ""


class _CliConnectorItem(BaseModel):
    model_config = ConfigDict(extra="ignore")

    url: _CliUrlObj | str | None = None
    status: int | str | None = None


def _normalize_nat_type(raw: int | str | None) -> str:
    if raw is None:
        return "Unknown"
    if isinstance(raw, int):
        return _NAT_TYPE_BY_INT.get(raw, "Unknown")
    cleaned = raw.strip()
    return cleaned or "Unknown"


def _normalize_connector_status(raw: int | str | None) -> Literal["connected", "disconnected", "connecting", "unknown"]:
    # Protobuf3 JSON 序列化会省略默认值 0（ConnectorStatus.CONNECTED = 0）。
    if raw is None:
        return "connected"
    if isinstance(raw, int):
        return _CONNECTOR_STATUS_BY_INT.get(raw, "unknown")
    if isinstance(raw, str):
        low = raw.strip().lower()
        if not low:
            return "connected"
        if "connecting" in low:
            return "connecting"
        if "disconnected" in low or "fail" in low:
            return "disconnected"
        if "connected" in low:
            return "connected"
    return "unknown"


def _classify_route_type(cost: str) -> Literal["local", "p2p", "relay"]:
    low = cost.strip().lower()
    if low == "local":
        return "local"
    if low == "p2p":
        return "p2p"
    return "relay"


def parse_cli_telemetry(
    *,
    node_payload: object,
    peer_payload: object,
    connector_payload: object,
    uptime_seconds: float,
    rpc_port: int,
    cli_available: bool,
    error: str = "",
) -> TunnelTelemetryDict:
    """将 easytier-cli -o json 的三类输出归一化为前端拓扑遥测结构。"""
    virtual_ipv4 = ""
    hostname = ""
    easytier_version = ""
    udp_nat_type = "Unknown"
    tcp_nat_type = "Unknown"

    if isinstance(node_payload, dict):
        node = _CliNodeInfo.model_validate(node_payload)
        virtual_ipv4 = (node.ipv4_addr or "").split("/", 1)[0]
        hostname = node.hostname or ""
        easytier_version = node.version or ""
        if node.stun_info is not None:
            udp_nat_type = _normalize_nat_type(node.stun_info.udp_nat_type)
            tcp_nat_type = _normalize_nat_type(node.stun_info.tcp_nat_type)

    connectors: list[TunnelConnectorDict] = []
    if isinstance(connector_payload, list):
        for raw_conn in connector_payload:
            if not isinstance(raw_conn, dict):
                continue
            item = _CliConnectorItem.model_validate(raw_conn)
            url_text = item.url.url if isinstance(item.url, _CliUrlObj) else (item.url or "")
            if not url_text:
                continue
            connectors.append(
                {
                    "url": url_text,
                    "status": _normalize_connector_status(item.status),
                }
            )

    peers: list[TunnelPeerDict] = []
    if isinstance(peer_payload, list):
        for raw_peer in peer_payload:
            if not isinstance(raw_peer, dict):
                continue
            peer = _CliPeerItem.model_validate(raw_peer)
            route_type = _classify_route_type(peer.cost)
            is_local = route_type == "local"
            is_public_server = peer.hostname.startswith("PublicServer_")
            peers.append(
                {
                    "ipv4": peer.ipv4 or peer.cidr.split("/", 1)[0],
                    "hostname": peer.hostname,
                    "is_local": is_local,
                    "is_public_server": is_public_server,
                    "route_type": route_type,
                    "cost": peer.cost,
                    "lat_ms": peer.lat_ms,
                    "loss_rate": peer.loss_rate,
                    "rx_bytes": peer.rx_bytes,
                    "tx_bytes": peer.tx_bytes,
                    "tunnel_proto": peer.tunnel_proto,
                    "nat_type": peer.nat_type or "Unknown",
                    "version": peer.version,
                }
            )

    client_peers = [p for p in peers if not p["is_local"] and not p["is_public_server"]]
    p2p_clients = sum(1 for p in client_peers if p["route_type"] == "p2p")
    relay_clients = sum(1 for p in client_peers if p["route_type"] == "relay")
    connected_connectors = sum(1 for c in connectors if c["status"] == "connected")

    available = bool(virtual_ipv4 or peers or connectors)
    return {
        "available": available,
        "cli_available": cli_available,
        "uptime_seconds": round(max(0.0, uptime_seconds), 1),
        "rpc_port": rpc_port,
        "virtual_ipv4": virtual_ipv4,
        "hostname": hostname,
        "easytier_version": easytier_version,
        "udp_nat_type": udp_nat_type,
        "tcp_nat_type": tcp_nat_type,
        "connectors": connectors,
        "peers": peers,
        "summary": {
            "connected_connectors": connected_connectors,
            "total_connectors": len(connectors),
            "connected_clients": len(client_peers),
            "p2p_clients": p2p_clients,
            "relay_clients": relay_clients,
        },
        "collected_at": time.time(),
        "error": error,
    }
