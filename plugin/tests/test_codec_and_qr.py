"""URI 归一化、TunnelFlags 5 字节二进制协议、Base45 配对码与二维码渲染测试。"""

from plugin.codec.base45 import base45_decode, base45_encode
from plugin.codec.pairing_code import (
    decode_tunnel_flags_binary,
    encode_pairing_code,
    encode_tunnel_flags_binary,
)
from plugin.codec.qr import _format_bits, _version_bits, encode_qr_matrix, render_qr_png_data_url, render_qr_svg
from plugin.core.config import TunnelFlags
from plugin.core.peer_uri import extract_peer_protocol, normalize_peer_uri, strip_peer_protocol


def test_uri_normalization_and_tunnel_flags_binary_roundtrip() -> None:
    assert normalize_peer_uri("  HTTPS://Edge-A.example.invalid/  ") == "https://edge-a.example.invalid"
    assert normalize_peer_uri("wss://edge-b.example.invalid/ws/") == "wss://edge-b.example.invalid/ws"
    assert normalize_peer_uri("tcp://relay-1.example.invalid:11010/") == "tcp://relay-1.example.invalid:11010"
    assert extract_peer_protocol("wss://edge-b.example.invalid/") == "wss"
    assert strip_peer_protocol("https://edge-a.example.invalid/") == "edge-a.example.invalid"

    default_flags = TunnelFlags()
    assert default_flags.latency_first is False
    assert default_flags.enable_ipv6 is True
    assert default_flags.multi_thread is True

    flags = TunnelFlags(
        default_protocol="udp",
        mtu=1320,
        latency_first=True,
        enable_ipv6=False,
        multi_thread=True,
        enable_kcp_proxy=True,
        enable_quic_proxy=True,
        enable_udp_fec=True,
        enable_udp_fec_kcp=True,
        enable_udp_fec_quic=False,
        data_compress_algo="Zstd",
        encryption_algorithm="chacha20",
        disable_p2p=False,
        disable_udp_hole_punching=True,
        disable_tcp_hole_punching=False,
        disable_sym_hole_punching=True,
    )
    encoded = encode_tunnel_flags_binary(flags)
    assert len(encoded) == 5
    assert decode_tunnel_flags_binary(encoded) == flags


def test_pairing_codec_and_qr_rendering() -> None:
    sample = bytes(range(128))
    assert base45_decode(base45_encode(sample)) == sample
    assert _format_bits(0) == 0x77C4
    assert _version_bits(7) == 0x07C94

    default_code = encode_pairing_code(
        net_id_bytes=bytes.fromhex("00112233445566778899aabbccddeeff"),
        net_secret_bytes=bytes([0xAB] * 32),
        cert_fp_bytes=bytes([0xCD] * 32),
        pair_token_bytes=bytes([0xEF] * 16),
        peers=["tcp://relay-2.example.invalid:11010/", "wss://edge-b.example.invalid:443"],
    )
    flagged_code = encode_pairing_code(
        net_id_bytes=bytes.fromhex("00112233445566778899aabbccddeeff"),
        net_secret_bytes=bytes([0xAB] * 32),
        cert_fp_bytes=bytes([0xCD] * 32),
        pair_token_bytes=bytes([0xEF] * 16),
        peers=["tcp://relay-2.example.invalid:11010/"],
        tunnel_flags=TunnelFlags(enable_kcp_proxy=True, enable_udp_fec=True),
    )
    assert default_code.startswith("MPB1:")
    assert flagged_code.startswith("MPB1:")
    raw_flagged = base45_decode(flagged_code.removeprefix("MPB1:"))
    assert (raw_flagged[0] & 0x08) == 0x08
    matrix = encode_qr_matrix(flagged_code)
    assert len(matrix) >= 21 and (len(matrix) - 21) % 4 == 0
    assert render_qr_svg(default_code).startswith("<svg ")
    assert render_qr_png_data_url(default_code).startswith("data:image/png;base64,")
