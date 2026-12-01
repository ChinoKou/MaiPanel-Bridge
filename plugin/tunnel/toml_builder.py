"""宿主机 EasyTier 配置文件 (easytier_host.toml) 与入站默认拒绝 ACL 生成器。"""

from ..core.config import TunnelFlags
from ..core.peer_uri import normalize_peer_list


def _toml_str(value: str) -> str:
    escaped = value.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n").replace("\r", "\\r")
    return f'"{escaped}"'


def _toml_bool(value: bool) -> str:
    return "true" if value else "false"


def build_host_easytier_toml(
    network_name: str,
    network_secret: str,
    peers: list[str],
    overlay_ipv4: str,
    proxy_port: int,
    tunnel_flags: TunnelFlags | None = None,
) -> str:
    """构建宿主机侧 no_tun、传输调优 Flag 与入站默认拒绝 ACL 配置。"""
    normalized_peers = normalize_peer_list(peers)
    if not network_name.strip():
        raise ValueError("网络标识不能为空")
    if not network_secret.strip():
        raise ValueError("网络密钥不能为空")
    if not normalized_peers:
        raise ValueError("至少需要选择一个节点")
    if not (1 <= proxy_port <= 65535):
        raise ValueError(f"反代端口超出范围：{proxy_port}")

    flags = tunnel_flags if tunnel_flags is not None else TunnelFlags()
    lines: list[str] = [
        'instance_name = "maipanel-bridge-host"',
        f"ipv4 = {_toml_str(f'{overlay_ipv4}/24')}",
        "dhcp = false",
        "listeners = [",
        '    "tcp://0.0.0.0:0",',
        '    "udp://0.0.0.0:0",',
        '    "quic://0.0.0.0:0",',
        '    "ws://0.0.0.0:0",',
        "]",
        "",
        "[network_identity]",
        f"network_name = {_toml_str(network_name)}",
        f"network_secret = {_toml_str(network_secret)}",
        "",
    ]
    for peer in normalized_peers:
        lines.append("[[peer]]")
        lines.append(f"uri = {_toml_str(peer)}")
        lines.append("")

    lines.extend(
        [
            "[flags]",
            "no_tun = true",
            "enable_encryption = true",
            "private_mode = true",
            f"default_protocol = {_toml_str(flags.default_protocol)}",
            f"mtu = {flags.mtu}",
            f"latency_first = {_toml_bool(flags.latency_first)}",
            f"enable_ipv6 = {_toml_bool(flags.enable_ipv6)}",
            f"multi_thread = {_toml_bool(flags.multi_thread)}",
            f"enable_kcp_proxy = {_toml_bool(flags.enable_kcp_proxy)}",
            f"enable_quic_proxy = {_toml_bool(flags.enable_quic_proxy)}",
            f"enable_udp_fec = {_toml_bool(flags.enable_udp_fec)}",
            f"enable_udp_fec_kcp = {_toml_bool(flags.enable_udp_fec_kcp)}",
            f"enable_udp_fec_quic = {_toml_bool(flags.enable_udp_fec_quic)}",
            f"data_compress_algo = {_toml_str(flags.data_compress_algo)}",
            f"encryption_algorithm = {_toml_str(flags.encryption_algorithm)}",
            f"disable_p2p = {_toml_bool(flags.disable_p2p)}",
            f"disable_udp_hole_punching = {_toml_bool(flags.disable_udp_hole_punching)}",
            f"disable_tcp_hole_punching = {_toml_bool(flags.disable_tcp_hole_punching)}",
            f"disable_sym_hole_punching = {_toml_bool(flags.disable_sym_hole_punching)}",
            "",
            "[[acl.acl_v1.chains]]",
            'name = "bridge_inbound_only"',
            "chain_type = 1",
            "enabled = true",
            "default_action = 2",
            "",
            "[[acl.acl_v1.chains.rules]]",
            'name = "allow_bridge_https"',
            "priority = 1000",
            "enabled = true",
            "protocol = 1",
            "action = 1",
            f'ports = ["{proxy_port}"]',
            "stateful = true",
            "",
        ]
    )
    return "\n".join(lines)
