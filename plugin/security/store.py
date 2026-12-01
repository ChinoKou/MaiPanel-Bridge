"""远程接入桥证书管理、配对会话阶段协调与已授权设备控制门面。"""

import base64
import time
from pathlib import Path

from ..core.config import (
    DEFAULT_OVERLAY_HOST,
    DEFAULT_REMOTE_PORT,
    DEFAULT_SESSION_TTL_HOURS,
    DEFAULT_SNI_HOST,
    TunnelFlags,
)
from ..core.schemas import DeviceSummaryDict, PairedDeviceEventDict
from ..storage.models import AuthorizedDeviceRecord
from ..storage.store import BridgeStateStore
from .pairing import ActivePairingSession, PairingSessionManager
from .session_cipher import SessionCipher, SessionCipherError, UnsealedSession
from .tls import (
    device_public_key_short_fp,
    format_short_fingerprint,
    generate_self_signed_tls_cert,
    load_cert_sha256_fingerprint,
)
from .verifier import RequestSignatureVerifier


class BridgeCryptoStore:
    """管理隧道标识、网关证书、两段式配对会话与已授权设备状态。"""

    PAIR_TTL_SECONDS = 120.0
    LOGIN_EXTENSION_SECONDS = 300.0
    _MAX_CLOCK_SKEW = 120.0
    _NONCE_TTL_SECONDS = 300.0
    _NONCE_MAX_ITEMS = 4096
    _LAST_SEEN_FLUSH_INTERVAL = 60.0

    def __init__(self, data_dir: Path, state_store: BridgeStateStore) -> None:
        self._data_dir = Path(data_dir)
        self._data_dir.mkdir(parents=True, exist_ok=True)
        self._state_store = state_store
        self._cert_file = self._data_dir / "tls_cert.pem"
        self._key_file = self._data_dir / "tls_key.pem"

        self._initialized = False
        self._net_id_hex = ""
        self._net_secret_hex = ""
        self._cert_overlay_host = ""
        self._cert_sni_host = ""
        self._cert_fp_bytes = b""
        self._session_cipher: SessionCipher | None = None
        self._devices: dict[str, AuthorizedDeviceRecord] = {}
        self._device_last_flushed: dict[str, float] = {}
        self._last_paired_event: PairedDeviceEventDict | None = None

        self._pairing_manager = PairingSessionManager(
            pair_ttl_seconds=self.PAIR_TTL_SECONDS,
            login_extension_seconds=self.LOGIN_EXTENSION_SECONDS,
        )
        self._verifier = RequestSignatureVerifier(
            max_clock_skew=self._MAX_CLOCK_SKEW,
            nonce_ttl_seconds=self._NONCE_TTL_SECONDS,
            nonce_max_items=self._NONCE_MAX_ITEMS,
        )

    @property
    def cert_path(self) -> Path:
        return self._cert_file

    @property
    def key_path(self) -> Path:
        return self._key_file

    @property
    def network_name(self) -> str:
        return f"maipanel-{self._net_id_hex}"

    @property
    def network_secret(self) -> str:
        raw = bytes.fromhex(self._net_secret_hex)
        return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")

    @property
    def cert_fingerprint_hex(self) -> str:
        return self._cert_fp_bytes.hex()

    @property
    def cert_fingerprint_short(self) -> str:
        return format_short_fingerprint(self._cert_fp_bytes)

    @property
    def last_paired_event(self) -> PairedDeviceEventDict | None:
        return self._last_paired_event

    async def initialize(self) -> None:
        """从 SQLite 状态存储加载隧道身份与已授权设备缓存。"""
        if self._initialized:
            return
        identity = await self._state_store.load_or_create_identity()
        self._net_id_hex = identity.net_id_hex
        self._net_secret_hex = identity.net_secret_hex
        self._cert_overlay_host = identity.cert_overlay_host
        self._cert_sni_host = identity.cert_sni_host
        self._session_cipher = SessionCipher(identity.session_master_key_hex)
        devices = await self._state_store.list_devices()
        self._devices = {record.device_id: record for record in devices}
        self._device_last_flushed = {record.device_id: record.last_seen_at for record in devices}
        self._initialized = True

    async def ensure_tls_certificate(
        self,
        overlay_ipv4: str = DEFAULT_OVERLAY_HOST,
        sni_host: str = DEFAULT_SNI_HOST,
    ) -> tuple[Path, Path, bytes]:
        """确保网关自签证书存在且与当前主机参数匹配。"""
        await self.initialize()
        need_generate = (
            not self._cert_file.is_file()
            or not self._key_file.is_file()
            or self._cert_overlay_host != overlay_ipv4
            or self._cert_sni_host != sni_host
        )
        if not need_generate:
            try:
                self._cert_fp_bytes = load_cert_sha256_fingerprint(self._cert_file)
                return self._cert_file, self._key_file, self._cert_fp_bytes
            except Exception:
                need_generate = True

        self._cert_fp_bytes = generate_self_signed_tls_cert(
            self._cert_file,
            self._key_file,
            overlay_ipv4=overlay_ipv4,
            sni_host=sni_host,
        )
        self._cert_overlay_host = overlay_ipv4
        self._cert_sni_host = sni_host
        await self._state_store.save_identity_cert_binding(
            cert_overlay_host=overlay_ipv4,
            cert_sni_host=sni_host,
        )
        return self._cert_file, self._key_file, self._cert_fp_bytes

    async def generate_pairing(
        self,
        peers: list[str],
        overlay_ipv4: str = DEFAULT_OVERLAY_HOST,
        remote_port: int = DEFAULT_REMOTE_PORT,
        sni_host: str = DEFAULT_SNI_HOST,
        tunnel_flags: TunnelFlags | None = None,
    ) -> ActivePairingSession:
        """创建新的短期配对会话并生成二维码数据。"""
        await self.ensure_tls_certificate(overlay_ipv4=overlay_ipv4, sni_host=sni_host)
        return self._pairing_manager.create_session(
            net_id_bytes=bytes.fromhex(self._net_id_hex),
            net_secret_bytes=bytes.fromhex(self._net_secret_hex),
            cert_fp_bytes=self._cert_fp_bytes,
            peers=peers,
            overlay_ipv4=overlay_ipv4,
            remote_port=remote_port,
            sni_host=sni_host,
            tunnel_flags=tunnel_flags,
        )

    def current_pairing(self) -> ActivePairingSession | None:
        """返回当前仍有效的配对会话；已过期或已使用则返回 None。"""
        return self._pairing_manager.current()

    def cancel_pairing(self, pair_token: str | None = None) -> bool:
        """终止当前活跃的配对会话并立即作废配对码。"""
        return self._pairing_manager.cancel(pair_token=pair_token)

    async def begin_pairing(
        self,
        *,
        pair_token: str,
        client_id: str,
        device_model: str,
        device_public_key_spki_b64: str,
        proof_sig: str,
    ) -> tuple[ActivePairingSession | None, tuple[str, str] | None]:
        """阶段 1：核验设备归属并将配对会话推进至等待登录验证态，暂不入库设备。"""
        await self.initialize()
        return self._pairing_manager.begin(
            pair_token=pair_token,
            client_id=client_id,
            device_model=device_model,
            device_public_key_spki_b64=device_public_key_spki_b64,
            proof_sig=proof_sig,
        )

    async def verify_pending_pairing_proof(
        self,
        *,
        pair_token: str,
        client_id: str,
        proof_sig: str,
    ) -> tuple[ActivePairingSession | None, tuple[str, str] | None]:
        """校验阶段 2 令牌登录确认请求与当前挂起配对会话及设备公钥的一致性。"""
        await self.initialize()
        return self._pairing_manager.verify_pending_proof(
            pair_token=pair_token,
            client_id=client_id,
            proof_sig=proof_sig,
        )

    def record_pairing_complete_failure(self, pair_token: str) -> tuple[bool, int]:
        """递增当前活跃配对会话的阶段 2 失败次数，超限时立刻作废配对会话。"""
        return self._pairing_manager.record_complete_failure(pair_token)

    async def finalize_pairing(self, pair_token: str) -> tuple[AuthorizedDeviceRecord | None, tuple[str, str] | None]:
        """阶段 2 校验 WebUI 令牌通过后，正式将设备写入已授权列表并作废配对码。"""
        await self.initialize()
        session, err = self._pairing_manager.consume_for_finalization(pair_token)
        if err is not None or session is None:
            return None, err

        now = time.time()
        device_id = session.pending_device_id
        existing = self._devices.get(device_id)
        # 同一设备重新配对时保留插件端管理的既有名称，首次绑定使用设备型号作为初始名称。
        resolved_name = existing.device_name if existing is not None else session.pending_device_model
        record = AuthorizedDeviceRecord(
            device_id=device_id,
            device_name=resolved_name,
            public_key_spki_b64=session.pending_public_key_spki_b64,
            created_at=existing.created_at if existing is not None else now,
            last_seen_at=now,
            revoked=False,
        )
        saved_record = await self._state_store.upsert_device(record)
        self._devices[device_id] = saved_record
        self._device_last_flushed[device_id] = now
        self._last_paired_event = {
            "pairing_id": session.pairing_id,
            "device_id": device_id,
            "device_name": resolved_name,
            "public_key_short": session.pending_key_short,
            "server_cert_short": self.cert_fingerprint_short,
            "paired_at": now,
        }
        return saved_record, None

    async def seal_device_session(
        self,
        device_id: str,
        webui_token: str,
        *,
        ttl_hours: int = DEFAULT_SESSION_TTL_HOURS,
        now: float | None = None,
    ) -> tuple[str, int]:
        """为指定已授权设备封装带版本号与有效期的 mpbs1. AEAD 会话凭证。"""
        await self.initialize()
        cipher = self._session_cipher
        if cipher is None:
            raise RuntimeError("设备会话加密器尚未初始化")
        record = self._devices.get(device_id)
        if record is None or record.revoked:
            raise SessionCipherError("BRIDGE_DEVICE_REVOKED", "设备未授权或已被吊销")
        ttl_seconds = max(1, int(ttl_hours)) * 3600
        return cipher.seal(
            device_id=device_id,
            session_version=record.session_version,
            webui_token=webui_token,
            ttl_seconds=ttl_seconds,
            now=now,
        )

    async def unseal_device_session(
        self,
        device_id: str,
        token: str,
        *,
        now: float | None = None,
    ) -> UnsealedSession:
        """校验并解封指定设备的 mpbs1. AEAD 会话凭证，返回原始 webui_token 与过期时间。"""
        await self.initialize()
        cipher = self._session_cipher
        if cipher is None:
            raise RuntimeError("设备会话加密器尚未初始化")
        record = self._devices.get(device_id)
        if record is None or record.revoked:
            raise SessionCipherError("BRIDGE_DEVICE_REVOKED", "设备未授权或已被吊销")
        return cipher.unseal(
            token=token,
            device_id=device_id,
            session_version=record.session_version,
            now=now,
        )

    async def verify_request(
        self,
        device_id: str,
        timestamp_str: str,
        nonce: str,
        signature_b64url: str,
        method: str,
        path_and_query: str,
        body_bytes: bytes,
    ) -> tuple[bool, str | None, str | None]:
        """校验单次网关入站请求的设备身份与有效性。"""
        await self.initialize()
        now = time.time()
        record = self._devices.get(device_id)
        ok, err_code, err_msg = self._verifier.verify(
            record=record,
            device_id=device_id,
            timestamp_str=timestamp_str,
            nonce=nonce,
            signature_b64url=signature_b64url,
            method=method,
            path_and_query=path_and_query,
            body_bytes=body_bytes,
            now=now,
        )
        if not ok or record is None:
            return ok, err_code, err_msg

        record.last_seen_at = now
        last_flushed = self._device_last_flushed.get(device_id, 0.0)
        if now - last_flushed >= self._LAST_SEEN_FLUSH_INTERVAL:
            await self._state_store.touch_device_last_seen(device_id, now)
            self._device_last_flushed[device_id] = now
        return True, None, None

    def list_devices(self) -> list[DeviceSummaryDict]:
        """返回面向界面展示的已授权设备列表。"""
        items = sorted(self._devices.values(), key=lambda d: d.created_at, reverse=True)
        return [
            {
                "device_id": d.device_id,
                "device_name": d.device_name,
                "public_key_short": device_public_key_short_fp(d.public_key_spki_b64),
                "created_at": d.created_at,
                "last_seen_at": d.last_seen_at,
                "revoked": d.revoked,
                "session_version": d.session_version,
            }
            for d in items
        ]

    def active_device_count(self) -> int:
        return sum(1 for d in self._devices.values() if not d.revoked)

    async def set_device_authorized(self, device_id: str, authorized: bool) -> bool:
        """切换指定设备的授权状态并立即落盘；关闭授权时递增 session_version。"""
        await self.initialize()
        record = self._devices.get(device_id)
        if record is None:
            return False
        changed = await self._state_store.set_device_authorized(device_id, authorized)
        if not changed:
            return False
        record.revoked = not authorized
        if not authorized:
            record.session_version += 1
        return True

    async def bump_device_session_version(self, device_id: str) -> int | None:
        """递增指定设备的 session_version 使其历史会话密文失效，返回新版本号。"""
        await self.initialize()
        record = self._devices.get(device_id)
        if record is None:
            return None
        new_version = await self._state_store.bump_device_session_version(device_id)
        if new_version is None:
            return None
        record.session_version = new_version
        return new_version

    async def rename_device(self, device_id: str, new_name: str) -> DeviceSummaryDict | None:
        """修改插件端管理的设备名称并落盘。"""
        await self.initialize()
        record = self._devices.get(device_id)
        if record is None:
            return None
        cleaned = new_name.strip()[:64]
        if not cleaned:
            raise ValueError("设备名称不能为空")
        changed = await self._state_store.rename_device(device_id, cleaned)
        if not changed:
            return None
        record.device_name = cleaned
        return {
            "device_id": record.device_id,
            "device_name": record.device_name,
            "public_key_short": device_public_key_short_fp(record.public_key_spki_b64),
            "created_at": record.created_at,
            "last_seen_at": record.last_seen_at,
            "revoked": record.revoked,
            "session_version": record.session_version,
        }

    async def revoke_device(self, device_id: str) -> bool:
        """将指定设备设为未授权状态并立即落盘。"""
        return await self.set_device_authorized(device_id, False)

    async def remove_device(self, device_id: str) -> bool:
        """彻底删除指定设备记录。"""
        return await self.remove_devices([device_id]) > 0

    async def remove_devices(self, device_ids: list[str]) -> int:
        """批量删除指定设备记录。"""
        await self.initialize()
        existing_ids = [item.strip() for item in device_ids if item.strip() in self._devices]
        if not existing_ids:
            return 0
        deleted = await self._state_store.remove_devices(existing_ids)
        for item in existing_ids:
            self._devices.pop(item, None)
            self._device_last_flushed.pop(item, None)
        return deleted
