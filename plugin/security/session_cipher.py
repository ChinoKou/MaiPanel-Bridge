"""基于 HKDF-SHA256 与 AES-256-GCM 的设备会话密文（mpbs1.）封装与还原。"""

import base64
import json
import secrets
import time
import urllib.parse
from dataclasses import dataclass

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

SESSION_TOKEN_PREFIX = "mpbs1."
MAX_SESSION_TOKEN_LENGTH = 4096
_NONCE_BYTES = 12
_GCM_TAG_BYTES = 16


class SessionCipherError(ValueError):
    """设备会话密文解封或校验失败异常。"""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass(slots=True)
class UnsealedSession:
    """解封并校验通过后的设备会话载荷。"""

    webui_token: str
    device_id: str
    session_version: int
    issued_at: int
    expires_at: int


def encode_maibot_session_cookie(token: str) -> str:
    """按 MaiBot TokenManager.encode_cookie_token 规则编码 Cookie 值。"""
    return token if token.isascii() else urllib.parse.quote(token, safe="")


def decode_maibot_session_cookie(raw_value: str) -> str:
    """还原上游 Set-Cookie 中经百分号编码的原始令牌值。"""
    return urllib.parse.unquote(raw_value)


def is_sealed_session_token(value: str) -> bool:
    """判定字符串是否具有 mpbs1. 封装密文前缀。"""
    return value.startswith(SESSION_TOKEN_PREFIX)


class SessionCipher:
    """使用主密钥按 (device_id, session_version) 派生独立密钥封装与校验设备会话。"""

    def __init__(self, master_key_hex: str) -> None:
        cleaned = master_key_hex.strip()
        if len(cleaned) != 64:
            raise ValueError("会话主密钥必须为 32 字节十六进制字符串")
        try:
            self._master_key = bytes.fromhex(cleaned)
        except ValueError as exc:
            raise ValueError("会话主密钥十六进制格式无效") from exc

    def _derive_device_key(self, device_id: str, session_version: int) -> bytes:
        hkdf = HKDF(
            algorithm=hashes.SHA256(),
            length=32,
            salt=device_id.encode("utf-8"),
            info=f"maipanel-bridge-session-v1:{session_version}".encode(),
        )
        return hkdf.derive(self._master_key)

    @staticmethod
    def _build_aad(device_id: str, session_version: int) -> bytes:
        return f"mpbs1|{device_id}|{session_version}".encode()

    def seal(
        self,
        *,
        device_id: str,
        session_version: int,
        webui_token: str,
        ttl_seconds: int,
        now: float | None = None,
    ) -> tuple[str, int]:
        """将原始 webui_token 封装为带设备与版本号绑定的 mpbs1. 密文，返回 (token, expires_at)。"""
        if not device_id.strip():
            raise ValueError("device_id 不能为空")
        if session_version < 1:
            raise ValueError("session_version 必须大于等于 1")
        if not webui_token:
            raise ValueError("webui_token 不能为空")
        if ttl_seconds < 1:
            raise ValueError("ttl_seconds 必须为正整数")

        issued_at = int(time.time() if now is None else now)
        expires_at = issued_at + int(ttl_seconds)
        payload_bytes = json.dumps(
            {
                "t": webui_token,
                "d": device_id,
                "v": session_version,
                "iat": issued_at,
                "exp": expires_at,
            },
            ensure_ascii=False,
            separators=(",", ":"),
        ).encode("utf-8")

        key = self._derive_device_key(device_id, session_version)
        nonce = secrets.token_bytes(_NONCE_BYTES)
        aad = self._build_aad(device_id, session_version)
        ciphertext = AESGCM(key).encrypt(nonce, payload_bytes, aad)
        encoded = base64.urlsafe_b64encode(nonce + ciphertext).rstrip(b"=").decode("ascii")
        return f"{SESSION_TOKEN_PREFIX}{encoded}", expires_at

    def unseal(
        self,
        *,
        token: str,
        device_id: str,
        session_version: int,
        now: float | None = None,
    ) -> UnsealedSession:
        """校验并解封 mpbs1. 设备会话密文；密文篡改、跨设备、版本不符或过期均抛出 SessionCipherError。"""
        if not token or len(token) > MAX_SESSION_TOKEN_LENGTH or not token.startswith(SESSION_TOKEN_PREFIX):
            raise SessionCipherError("BRIDGE_SESSION_INVALID", "设备会话凭证格式无效")

        body_b64 = token[len(SESSION_TOKEN_PREFIX) :]
        if not body_b64:
            raise SessionCipherError("BRIDGE_SESSION_INVALID", "设备会话凭证内容为空")
        padded = body_b64 + "=" * ((4 - len(body_b64) % 4) % 4)
        try:
            raw = base64.urlsafe_b64decode(padded.encode("ascii"))
        except (ValueError, UnicodeEncodeError) as exc:
            raise SessionCipherError("BRIDGE_SESSION_INVALID", "设备会话凭证解码失败") from exc
        if base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii") != body_b64:
            raise SessionCipherError("BRIDGE_SESSION_INVALID", "设备会话凭证编码不规范")

        if len(raw) < _NONCE_BYTES + _GCM_TAG_BYTES:
            raise SessionCipherError("BRIDGE_SESSION_INVALID", "设备会话凭证长度不足")

        nonce = raw[:_NONCE_BYTES]
        ciphertext = raw[_NONCE_BYTES:]
        key = self._derive_device_key(device_id, session_version)
        aad = self._build_aad(device_id, session_version)
        try:
            plaintext = AESGCM(key).decrypt(nonce, ciphertext, aad)
        except (InvalidTag, ValueError) as exc:
            raise SessionCipherError("BRIDGE_SESSION_INVALID", "设备会话凭证校验失败或已失效") from exc

        try:
            payload = json.loads(plaintext.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise SessionCipherError("BRIDGE_SESSION_INVALID", "设备会话凭证载荷损坏") from exc

        if not isinstance(payload, dict):
            raise SessionCipherError("BRIDGE_SESSION_INVALID", "设备会话凭证载荷结构异常")

        raw_token = payload.get("t")
        payload_device = payload.get("d")
        payload_version = payload.get("v")
        payload_iat = payload.get("iat")
        payload_exp = payload.get("exp")

        if (
            not isinstance(raw_token, str)
            or not raw_token
            or payload_device != device_id
            or not isinstance(payload_version, int)
            or isinstance(payload_version, bool)
            or payload_version != session_version
            or not isinstance(payload_iat, int)
            or isinstance(payload_iat, bool)
            or not isinstance(payload_exp, int)
            or isinstance(payload_exp, bool)
        ):
            raise SessionCipherError("BRIDGE_SESSION_INVALID", "设备会话凭证声明不匹配")

        current_time = time.time() if now is None else now
        if current_time >= payload_exp:
            raise SessionCipherError("BRIDGE_SESSION_EXPIRED", "设备会话已过期，请重新登录")

        return UnsealedSession(
            webui_token=raw_token,
            device_id=device_id,
            session_version=session_version,
            issued_at=payload_iat,
            expires_at=payload_exp,
        )
