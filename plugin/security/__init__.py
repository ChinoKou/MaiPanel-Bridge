"""TLS 证书管理、四阶段扫码配对状态机与入站请求验签子包。"""

from .pairing import ActivePairingSession, PairingSessionManager, normalize_client_id
from .store import BridgeCryptoStore
from .tls import (
    device_public_key_short_fp,
    format_short_fingerprint,
    generate_self_signed_tls_cert,
    load_cert_sha256_fingerprint,
)
from .verifier import RequestSignatureVerifier

__all__ = [
    "ActivePairingSession",
    "BridgeCryptoStore",
    "PairingSessionManager",
    "RequestSignatureVerifier",
    "device_public_key_short_fp",
    "format_short_fingerprint",
    "generate_self_signed_tls_cert",
    "load_cert_sha256_fingerprint",
    "normalize_client_id",
]
