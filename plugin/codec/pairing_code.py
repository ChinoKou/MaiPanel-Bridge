"""MPB1 远程扫码配对码封包协议与 EasyTier 传输 Flag 5 字节紧凑二进制编解码。"""

import ipaddress
import struct

from ..core.config import (
    ALLOWED_COMPRESS_ALGOS,
    ALLOWED_ENCRYPTION_ALGOS,
    ALLOWED_PROTOCOLS,
    COMPRESS_TO_IDX,
    DEFAULT_OVERLAY_HOST,
    DEFAULT_PROTO_TO_IDX,
    DEFAULT_REMOTE_PORT,
    DEFAULT_SNI_HOST,
    ENCRYPT_TO_IDX,
    TunnelFlags,
)
from ..core.peer_uri import normalize_peer_list
from .base45 import base45_encode

_SCHEME_TO_CODE: dict[str, int] = {
    "tcp://": 0x01,
    "wss://": 0x02,
    "https://": 0x03,
    "txt://": 0x04,
    "udp://": 0x05,
    "ws://": 0x06,
    "wg://": 0x07,
}
_FLAG_CUSTOM_HOST = 0x01
_FLAG_CUSTOM_PORT = 0x02
_FLAG_CUSTOM_SNI = 0x04
_FLAG_CUSTOM_TUNNEL_FLAGS = 0x08


def encode_tunnel_flags_binary(flags: TunnelFlags) -> bytes:
    """将 EasyTier 传输 Flag 编码为固定 5 字节紧凑结构。"""
    bits = 0
    if flags.latency_first:
        bits |= 1 << 0
    if flags.enable_ipv6:
        bits |= 1 << 1
    if flags.multi_thread:
        bits |= 1 << 2
    if flags.enable_kcp_proxy:
        bits |= 1 << 3
    if flags.enable_quic_proxy:
        bits |= 1 << 4
    if flags.enable_udp_fec:
        bits |= 1 << 5
    if flags.enable_udp_fec_kcp:
        bits |= 1 << 6
    if flags.enable_udp_fec_quic:
        bits |= 1 << 7
    if flags.disable_p2p:
        bits |= 1 << 8
    if flags.disable_udp_hole_punching:
        bits |= 1 << 9
    if flags.disable_tcp_hole_punching:
        bits |= 1 << 10
    if flags.disable_sym_hole_punching:
        bits |= 1 << 11

    proto_idx = DEFAULT_PROTO_TO_IDX[flags.default_protocol]
    compress_idx = COMPRESS_TO_IDX[flags.data_compress_algo]
    encrypt_idx = ENCRYPT_TO_IDX[flags.encryption_algorithm]
    packed_enums = (proto_idx & 0x0F) | ((compress_idx & 0x03) << 4) | ((encrypt_idx & 0x03) << 6)
    return struct.pack(">HBH", bits, packed_enums, flags.mtu)


def decode_tunnel_flags_binary(raw: bytes) -> TunnelFlags:
    """从固定 5 字节紧凑结构解码 EasyTier 传输 Flag。"""
    if len(raw) != 5:
        raise ValueError(f"隧道 Flag 二进制长度无效：{len(raw)}")
    bits, packed_enums, mtu = struct.unpack(">HBH", raw)
    proto_idx = packed_enums & 0x0F
    compress_idx = (packed_enums >> 4) & 0x03
    encrypt_idx = (packed_enums >> 6) & 0x03
    if proto_idx >= len(ALLOWED_PROTOCOLS):
        raise ValueError(f"未知默认协议编号：{proto_idx}")
    if compress_idx >= len(ALLOWED_COMPRESS_ALGOS):
        raise ValueError(f"未知压缩算法编号：{compress_idx}")
    if encrypt_idx >= len(ALLOWED_ENCRYPTION_ALGOS):
        raise ValueError(f"未知加密算法编号：{encrypt_idx}")

    return TunnelFlags.model_validate(
        {
            "default_protocol": ALLOWED_PROTOCOLS[proto_idx],
            "mtu": mtu,
            "latency_first": bool(bits & (1 << 0)),
            "enable_ipv6": bool(bits & (1 << 1)),
            "multi_thread": bool(bits & (1 << 2)),
            "enable_kcp_proxy": bool(bits & (1 << 3)),
            "enable_quic_proxy": bool(bits & (1 << 4)),
            "enable_udp_fec": bool(bits & (1 << 5)),
            "enable_udp_fec_kcp": bool(bits & (1 << 6)),
            "enable_udp_fec_quic": bool(bits & (1 << 7)),
            "disable_p2p": bool(bits & (1 << 8)),
            "disable_udp_hole_punching": bool(bits & (1 << 9)),
            "disable_tcp_hole_punching": bool(bits & (1 << 10)),
            "disable_sym_hole_punching": bool(bits & (1 << 11)),
            "data_compress_algo": ALLOWED_COMPRESS_ALGOS[compress_idx],
            "encryption_algorithm": ALLOWED_ENCRYPTION_ALGOS[encrypt_idx],
        }
    )


def encode_pairing_code(
    net_id_bytes: bytes,
    net_secret_bytes: bytes,
    cert_fp_bytes: bytes,
    pair_token_bytes: bytes,
    peers: list[str],
    remote_overlay_host: str = DEFAULT_OVERLAY_HOST,
    remote_port: int = DEFAULT_REMOTE_PORT,
    sni_host: str = DEFAULT_SNI_HOST,
    tunnel_flags: TunnelFlags | None = None,
) -> str:
    """编码远程配对码文本。"""
    normalized_peers = normalize_peer_list(peers)
    if (
        len(net_id_bytes) != 16
        or len(net_secret_bytes) != 32
        or len(cert_fp_bytes) != 32
        or len(pair_token_bytes) != 16
    ):
        raise ValueError("载荷字段长度无效")
    if not (1 <= len(normalized_peers) <= 16):
        raise ValueError("节点数量必须在 1 到 16 之间")
    if not (1 <= remote_port <= 65535):
        raise ValueError("端口超出范围")

    effective_flags = tunnel_flags if tunnel_flags is not None else TunnelFlags()
    flags = 0
    if remote_overlay_host != DEFAULT_OVERLAY_HOST:
        flags |= _FLAG_CUSTOM_HOST
    if remote_port != DEFAULT_REMOTE_PORT:
        flags |= _FLAG_CUSTOM_PORT
    if sni_host != DEFAULT_SNI_HOST:
        flags |= _FLAG_CUSTOM_SNI
    if not effective_flags.is_default():
        flags |= _FLAG_CUSTOM_TUNNEL_FLAGS

    buf = bytearray()
    buf.append(flags)
    buf.extend(net_id_bytes)
    buf.extend(net_secret_bytes)
    buf.extend(cert_fp_bytes)
    buf.extend(pair_token_bytes)
    buf.append(len(normalized_peers))

    for peer in normalized_peers:
        matched_code = 0x00
        body_text = peer
        for prefix, code in _SCHEME_TO_CODE.items():
            if peer.startswith(prefix):
                matched_code = code
                body_text = peer[len(prefix) :]
                break
        body_bytes = body_text.encode("utf-8")
        if not (1 <= len(body_bytes) <= 255):
            raise ValueError("节点地址长度超出范围")
        buf.append(matched_code)
        buf.append(len(body_bytes))
        buf.extend(body_bytes)

    if flags & _FLAG_CUSTOM_HOST:
        ipv4 = ipaddress.IPv4Address(remote_overlay_host)
        buf.extend(ipv4.packed)
    if flags & _FLAG_CUSTOM_PORT:
        buf.append((remote_port >> 8) & 0xFF)
        buf.append(remote_port & 0xFF)
    if flags & _FLAG_CUSTOM_SNI:
        sni_bytes = sni_host.encode("utf-8")
        if not (1 <= len(sni_bytes) <= 255):
            raise ValueError("主机名长度超出范围")
        buf.append(len(sni_bytes))
        buf.extend(sni_bytes)
    if flags & _FLAG_CUSTOM_TUNNEL_FLAGS:
        buf.extend(encode_tunnel_flags_binary(effective_flags))

    return "MPB1:" + base45_encode(bytes(buf))
