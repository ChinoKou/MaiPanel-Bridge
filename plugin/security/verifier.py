"""网关入站请求 ECDSA 验签、时间戳防偏移与 Nonce 防重放滑窗。"""

import base64
import hashlib
from collections import OrderedDict

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec

from ..storage.models import AuthorizedDeviceRecord


class RequestSignatureVerifier:
    """核验客户端每次 HTTPS/WSS 入站请求的 ECDSA 签名、时钟偏移与防重放 Nonce。"""

    def __init__(
        self,
        *,
        max_clock_skew: float = 120.0,
        nonce_ttl_seconds: float = 300.0,
        nonce_max_items: int = 4096,
    ) -> None:
        self._max_clock_skew = max_clock_skew
        self._nonce_ttl_seconds = nonce_ttl_seconds
        self._nonce_max_items = nonce_max_items
        self._recent_nonces: OrderedDict[str, float] = OrderedDict()

    def verify(
        self,
        *,
        record: AuthorizedDeviceRecord | None,
        device_id: str,
        timestamp_str: str,
        nonce: str,
        signature_b64url: str,
        method: str,
        path_and_query: str,
        body_bytes: bytes,
        now: float,
    ) -> tuple[bool, str | None, str | None]:
        """校验单次网关入站请求的设备身份与签名有效性。"""
        if not device_id or not timestamp_str or not nonce or not signature_b64url:
            return False, "BRIDGE_AUTH_MISSING", "缺少设备认证请求头"
        if record is None:
            return False, "BRIDGE_DEVICE_UNKNOWN", "设备未登记"
        if record.revoked:
            return False, "BRIDGE_DEVICE_REVOKED", "该设备已被管理员吊销访问权限"

        try:
            ts = int(timestamp_str)
        except ValueError:
            return False, "BRIDGE_SIGNATURE_INVALID", "请求时间戳无效"
        if abs(now - ts) > self._max_clock_skew:
            return False, "BRIDGE_TIMESTAMP_EXPIRED", "请求时间差超出允许范围"

        self._evict_expired_nonces(now)
        nonce_key = f"{device_id}:{nonce}"
        if nonce_key in self._recent_nonces:
            return False, "BRIDGE_REPLAY_DETECTED", "检测到重复请求"

        body_hash_hex = hashlib.sha256(body_bytes).hexdigest()
        canonical = f"{method.upper()}\n{path_and_query}\n{timestamp_str}\n{nonce}\n{body_hash_hex}".encode()
        try:
            pub_der = base64.b64decode(record.public_key_spki_b64)
            public_key = serialization.load_der_public_key(pub_der)
            if not isinstance(public_key, ec.EllipticCurvePublicKey):
                return False, "BRIDGE_SIGNATURE_INVALID", "设备密钥异常"
            padded_sig = signature_b64url + "=" * ((4 - len(signature_b64url) % 4) % 4)
            raw_sig = base64.urlsafe_b64decode(padded_sig)
            public_key.verify(raw_sig, canonical, ec.ECDSA(hashes.SHA256()))
        except (ValueError, InvalidSignature):
            return False, "BRIDGE_SIGNATURE_INVALID", "设备请求校验未通过"

        self._recent_nonces[nonce_key] = now
        while len(self._recent_nonces) > self._nonce_max_items:
            self._recent_nonces.popitem(last=False)
        return True, None, None

    def _evict_expired_nonces(self, now: float) -> None:
        cutoff = now - self._nonce_ttl_seconds
        while self._recent_nonces:
            _, recorded_at = next(iter(self._recent_nonces.items()))
            if recorded_at >= cutoff:
                break
            self._recent_nonces.popitem(last=False)
