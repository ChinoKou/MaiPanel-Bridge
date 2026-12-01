"""四阶段一次性扫码配对会话状态机与设备公钥归属核验。"""

import base64
import re
import secrets
import time
from dataclasses import dataclass

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec

from ..codec.pairing_code import encode_pairing_code
from ..codec.qr import render_qr_png_data_url, render_qr_svg
from ..core.config import DEFAULT_OVERLAY_HOST, DEFAULT_REMOTE_PORT, DEFAULT_SNI_HOST, TunnelFlags
from .tls import device_public_key_short_fp

_CLIENT_ID_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{3,63}$")


def normalize_client_id(raw: str) -> str:
    """校验并归一化客户端设备 ID；格式不合规范时生成随机 mp- 前缀 ID。"""
    cleaned = raw.strip()
    if _CLIENT_ID_PATTERN.match(cleaned):
        return cleaned
    return f"mp-{secrets.token_hex(6)}"


@dataclass(slots=True)
class ActivePairingSession:
    """当前有效的一次性配对会话。"""

    pairing_id: str
    pair_token_bytes: bytes
    pair_token_hex: str
    pairing_code: str
    qr_svg: str
    qr_png_data_url: str
    created_at: float
    expires_at: float
    ttl_seconds: float
    stage: str = "waiting"
    pending_device_id: str = ""
    pending_device_model: str = ""
    pending_public_key_spki_b64: str = ""
    pending_key_short: str = ""
    failed_attempts: int = 0
    consumed: bool = False


class PairingSessionManager:
    """管理一次性短期配对会话的创建、阶段流转、归属签名核验与作废。"""

    MAX_COMPLETE_FAILURES = 3

    def __init__(self, *, pair_ttl_seconds: float = 120.0, login_extension_seconds: float = 300.0) -> None:
        self.pair_ttl_seconds = pair_ttl_seconds
        self.login_extension_seconds = login_extension_seconds
        self._active_pairing: ActivePairingSession | None = None

    def create_session(
        self,
        *,
        net_id_bytes: bytes,
        net_secret_bytes: bytes,
        cert_fp_bytes: bytes,
        peers: list[str],
        overlay_ipv4: str = DEFAULT_OVERLAY_HOST,
        remote_port: int = DEFAULT_REMOTE_PORT,
        sni_host: str = DEFAULT_SNI_HOST,
        tunnel_flags: TunnelFlags | None = None,
    ) -> ActivePairingSession:
        """创建新的短期配对会话并渲染二维码。"""
        token_bytes = secrets.token_bytes(16)
        token_hex = token_bytes.hex()
        code = encode_pairing_code(
            net_id_bytes=net_id_bytes,
            net_secret_bytes=net_secret_bytes,
            cert_fp_bytes=cert_fp_bytes,
            pair_token_bytes=token_bytes,
            peers=peers,
            remote_overlay_host=overlay_ipv4,
            remote_port=remote_port,
            sni_host=sni_host,
            tunnel_flags=tunnel_flags,
        )
        now = time.time()
        session = ActivePairingSession(
            pairing_id=secrets.token_hex(8),
            pair_token_bytes=token_bytes,
            pair_token_hex=token_hex,
            pairing_code=code,
            qr_svg=render_qr_svg(code, quiet=4),
            qr_png_data_url=render_qr_png_data_url(code, quiet=4, scale=5),
            created_at=now,
            expires_at=now + self.pair_ttl_seconds,
            ttl_seconds=self.pair_ttl_seconds,
            stage="waiting",
            consumed=False,
        )
        self._active_pairing = session
        return session

    def current(self) -> ActivePairingSession | None:
        """返回当前仍有效的配对会话；已过期或已使用则返回 None。"""
        session = self._active_pairing
        if session is None:
            return None
        if session.consumed or time.time() >= session.expires_at:
            self._active_pairing = None
            return None
        return session

    def cancel(self, pair_token: str | None = None) -> bool:
        """终止当前活跃的配对会话并立即作废配对码。"""
        session = self.current()
        if session is None:
            return False
        if pair_token is not None and not secrets.compare_digest(pair_token.strip(), session.pair_token_hex):
            return False
        session.consumed = True
        self._active_pairing = None
        return True

    def begin(
        self,
        *,
        pair_token: str,
        client_id: str,
        device_model: str,
        device_public_key_spki_b64: str,
        proof_sig: str,
    ) -> tuple[ActivePairingSession | None, tuple[str, str] | None]:
        """阶段 1：核验设备归属并将配对会话推进至等待登录验证态，暂不入库设备。"""
        session = self.current()
        if session is None:
            return None, ("BRIDGE_PAIR_EXPIRED", "配对码已过期或不存在，请在插件页面重新生成")
        if not secrets.compare_digest(pair_token.strip(), session.pair_token_hex):
            return None, ("BRIDGE_PAIR_INVALID", "配对码不匹配")

        resolved_id = normalize_client_id(client_id)
        safe_model = (device_model or "").strip()[:64] or "MaiPanel Android"
        if session.stage == "awaiting_login" and session.pending_device_id != resolved_id:
            return None, ("BRIDGE_PAIR_BUSY", "当前配对码正由另一台设备处理")

        try:
            pub_der = base64.b64decode(device_public_key_spki_b64, validate=True)
            key_short = device_public_key_short_fp(device_public_key_spki_b64)
            public_key = serialization.load_der_public_key(pub_der)
            if not isinstance(public_key, ec.EllipticCurvePublicKey) or not isinstance(public_key.curve, ec.SECP256R1):
                return None, ("BRIDGE_KEY_UNSUPPORTED", "客户端密钥类型不受支持")
            padded_sig = proof_sig + "=" * ((4 - len(proof_sig) % 4) % 4)
            raw_sig = base64.urlsafe_b64decode(padded_sig)
            public_key.verify(raw_sig, session.pair_token_hex.encode("utf-8"), ec.ECDSA(hashes.SHA256()))
        except (ValueError, InvalidSignature):
            return None, ("BRIDGE_PROOF_INVALID", "设备归属校验未通过")

        now = time.time()
        session.stage = "awaiting_login"
        session.pending_device_id = resolved_id
        session.pending_device_model = safe_model
        session.pending_public_key_spki_b64 = device_public_key_spki_b64
        session.pending_key_short = key_short
        session.expires_at = max(session.expires_at, now + self.login_extension_seconds)
        return session, None

    def verify_pending_proof(
        self,
        *,
        pair_token: str,
        client_id: str,
        proof_sig: str,
    ) -> tuple[ActivePairingSession | None, tuple[str, str] | None]:
        """校验阶段 2 令牌登录确认请求与当前挂起配对会话及设备公钥的一致性。"""
        session = self.current()
        if session is None or session.stage != "awaiting_login":
            return None, ("BRIDGE_PAIR_EXPIRED", "配对会话已失效或已被终止，请重新扫码配对")
        if not secrets.compare_digest(pair_token.strip(), session.pair_token_hex):
            return None, ("BRIDGE_PAIR_INVALID", "配对码不匹配")
        if client_id.strip() != session.pending_device_id:
            return None, ("BRIDGE_DEVICE_MISMATCH", "设备标识与当前配对会话不一致")
        try:
            pub_der = base64.b64decode(session.pending_public_key_spki_b64, validate=True)
            public_key = serialization.load_der_public_key(pub_der)
            if not isinstance(public_key, ec.EllipticCurvePublicKey):
                return None, ("BRIDGE_KEY_UNSUPPORTED", "客户端密钥异常")
            padded_sig = proof_sig + "=" * ((4 - len(proof_sig) % 4) % 4)
            raw_sig = base64.urlsafe_b64decode(padded_sig)
            public_key.verify(raw_sig, session.pair_token_hex.encode("utf-8"), ec.ECDSA(hashes.SHA256()))
        except (ValueError, InvalidSignature):
            locked, _ = self.record_complete_failure(pair_token)
            if locked:
                return None, ("BRIDGE_PAIR_LOCKED", "配对核验失败次数过多，配对码已作废，请重新扫码配对")
            return None, ("BRIDGE_PROOF_INVALID", "设备归属校验未通过")
        return session, None

    def record_complete_failure(self, pair_token: str) -> tuple[bool, int]:
        """递增当前配对会话的阶段 2 失败次数；达到上限时立刻作废会话。"""
        session = self.current()
        if session is None or session.stage != "awaiting_login":
            return False, 0
        if not secrets.compare_digest(pair_token.strip(), session.pair_token_hex):
            return False, 0
        session.failed_attempts += 1
        attempts = session.failed_attempts
        if attempts >= self.MAX_COMPLETE_FAILURES:
            session.consumed = True
            self._active_pairing = None
            return True, attempts
        return False, attempts

    def consume_for_finalization(self, pair_token: str) -> tuple[ActivePairingSession | None, tuple[str, str] | None]:
        """在阶段 2 令牌核验通过后消费并清除活跃配对会话。"""
        session = self.current()
        if session is None or session.stage != "awaiting_login":
            return None, ("BRIDGE_PAIR_EXPIRED", "配对会话已失效或已被终止")
        if not secrets.compare_digest(pair_token.strip(), session.pair_token_hex):
            return None, ("BRIDGE_PAIR_INVALID", "配对码不匹配")
        session.consumed = True
        self._active_pairing = None
        return session, None
