"""基于 aiohttp 的自签名 HTTPS/WSS 网关、AEAD 会话翻译、限流保护与上游 WebUI 动态反代服务。"""

import asyncio
import json
import ssl
import time
from collections.abc import Awaitable, Callable, Iterable
from dataclasses import dataclass, field
from http.cookies import CookieError, SimpleCookie
from typing import Literal

import aiohttp
from aiohttp import web
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from ..core.config import DEFAULT_OVERLAY_HOST, DEFAULT_SESSION_TTL_HOURS, TunnelFlags
from ..core.logging import RedactedLogRing
from ..core.schemas import (
    ClientReportedLinkDict,
    ClientTelemetryReportDict,
    RuntimeBridgeProfileDict,
    TopologyGraphDict,
)
from ..security.rate_limit import SlidingWindowRateLimiter
from ..security.session_cipher import (
    SessionCipherError,
    decode_maibot_session_cookie,
    encode_maibot_session_cookie,
    is_sealed_session_token,
)
from ..security.store import BridgeCryptoStore
from .upstream import UpstreamTarget

_HOP_BY_HOP_HEADERS: frozenset[str] = frozenset(
    {
        "connection",
        "keep-alive",
        "proxy-authenticate",
        "proxy-authorization",
        "te",
        "trailers",
        "transfer-encoding",
        "upgrade",
        "host",
        "content-length",
    }
)

_STRIPPED_FORWARDING_HEADERS: frozenset[str] = frozenset(
    {
        "x-forwarded-for",
        "x-real-ip",
        "forwarded",
        "x-forwarded-host",
        "x-forwarded-proto",
        "x-forwarded-port",
        "true-client-ip",
        "cf-connecting-ip",
        "client-ip",
        "via",
    }
)

_COOKIE_STRIP_ON_INVALID_PATHS: frozenset[str] = frozenset(
    {
        "/api/webui/health",
        "/api/webui/version-compatibility",
        "/api/webui/auth/verify",
        "/api/webui/auth/logout",
    }
)

_SESSION_COOKIE_NAME = "maibot_session"
_UPSTREAM_IDENTITY_SERVICE = "MaiBot WebUI"
_CLIENT_TELEMETRY_TTL_SECONDS = 45.0
_CLIENT_TELEMETRY_MAX_BYTES = 32 * 1024


class _PairBeginRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    pair_token: str = ""
    client_id: str = ""
    device_model: str = ""
    device_public_key_spki_b64: str = ""
    proof_sig: str = ""


class _PairCompleteRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    pair_token: str = ""
    client_id: str = ""
    proof_sig: str = ""
    webui_token: str = ""


class _PairCancelRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    pair_token: str = ""


class _ClientReportedLinkPayload(BaseModel):
    model_config = ConfigDict(extra="ignore")

    remote_peer_id: int | None = None
    remote_hostname: str = Field(default="", max_length=128)
    remote_ipv4: str = Field(default="", max_length=64)
    is_public_server: bool = False
    tunnel_protos: list[str] = Field(default_factory=list, max_length=8)
    latency_ms: float | None = Field(default=None, ge=0.0, le=60000.0)
    loss_rate: float | None = Field(default=None, ge=0.0, le=1.0)
    rx_bytes: int = Field(default=0, ge=0)
    tx_bytes: int = Field(default=0, ge=0)
    fec_active: bool = False


class _ClientTelemetryReportPayload(BaseModel):
    model_config = ConfigDict(extra="ignore")

    local_peer_id: int | None = None
    local_virtual_ipv4: str = Field(default="", max_length=64)
    local_udp_nat_type: str = Field(default="Unknown", max_length=64)
    local_tcp_nat_type: str = Field(default="Unknown", max_length=64)
    route_mode: Literal["p2p", "relay", "connecting"] = "connecting"
    host_next_hop_peer_id: int | None = None
    direct_links: list[_ClientReportedLinkPayload] = Field(default_factory=list, max_length=32)


@dataclass(eq=False)
class _ActiveWsSession:
    """记录单个设备的在线 WebSocket 隧道，支持主动断连与到期关闭。"""

    device_id: str
    client_ws: web.WebSocketResponse
    upstream_ws: aiohttp.ClientWebSocketResponse
    close_event: asyncio.Event = field(default_factory=asyncio.Event)
    close_code: int = 4001
    close_reason: str = "device_revoked"
    expiry_task: asyncio.Task[None] | None = None

    def request_close(self, *, code: int, reason: str) -> bool:
        """向转发协程发出关闭信号，避免跨协程并发调用 receive/close 冲突。"""
        if self.close_event.is_set() or self.client_ws.closed:
            return False
        self.close_code = code
        self.close_reason = reason
        self.close_event.set()
        return True


def _default_runtime_profile() -> RuntimeBridgeProfileDict:
    return {
        "peers": [],
        "tunnel_flags": TunnelFlags().to_dict(),
    }


def evaluate_upstream_verify_response(status: int, body: bytes) -> tuple[bool, int, str]:
    """严格白名单判定上游 /api/webui/auth/verify 响应，返回 (ok, http_status, message_or_code)。"""
    if status == 429:
        return False, 429, "上游登录尝试过于频繁，请稍后再试"
    if status != 200:
        return False, status, f"上游登录核验返回状态 {status}"
    if not body:
        return False, 502, "BRIDGE_UPSTREAM_INVALID_RESPONSE"
    try:
        parsed: object = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return False, 502, "BRIDGE_UPSTREAM_INVALID_RESPONSE"
    if not isinstance(parsed, dict):
        return False, 502, "BRIDGE_UPSTREAM_INVALID_RESPONSE"
    valid_field = parsed.get("valid")
    if valid_field is True:
        return True, 200, ""
    if valid_field is False:
        message = parsed.get("message")
        return False, 401, str(message) if isinstance(message, str) and message.strip() else "访问令牌无效"
    return False, 502, "BRIDGE_UPSTREAM_INVALID_RESPONSE"


async def probe_upstream_identity(
    base_url: str,
    *,
    session: aiohttp.ClientSession | None = None,
) -> tuple[bool, str]:
    """探测目标上游的 /api/webui/health，确认其为本机 MaiBot WebUI 服务。"""
    health_url = f"{base_url.rstrip('/')}/api/webui/health"
    timeout = aiohttp.ClientTimeout(total=3.0, connect=2.0, sock_read=3.0)
    own_session = session is None
    client = session if session is not None else aiohttp.ClientSession(cookie_jar=aiohttp.DummyCookieJar())
    try:
        async with client.get(health_url, allow_redirects=False, timeout=timeout) as resp:
            if resp.status != 200:
                return False, f"上游健康检查返回异常状态码 {resp.status}"
            raw = await resp.read()
        try:
            parsed: object = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            return False, "上游健康检查响应不是合法 JSON"
        if not isinstance(parsed, dict) or parsed.get("service") != _UPSTREAM_IDENTITY_SERVICE:
            return False, "目标上游不是 MaiBot WebUI 服务"
        return True, ""
    except (aiohttp.ClientError, TimeoutError) as exc:
        return False, f"无法探测上游 MaiBot WebUI 健康接口：{exc}"
    finally:
        if own_session:
            await client.close()


def _parse_request_cookies(cookie_headers: Iterable[str]) -> tuple[str | None, list[tuple[str, str]]]:
    """解析请求 Cookie，分离 maibot_session 与其余 Cookie，防止非法字符绕过会话校验。"""
    session_value: str | None = None
    other_cookies: list[tuple[str, str]] = []
    for raw_header in cookie_headers:
        jar: SimpleCookie = SimpleCookie()
        try:
            jar.load(raw_header)
        except CookieError:
            jar = SimpleCookie()
        found_session_in_jar = False
        for name, morsel in jar.items():
            if name == _SESSION_COOKIE_NAME:
                session_value = morsel.value
                found_session_in_jar = True
            else:
                other_cookies.append((name, morsel.value))
        if not found_session_in_jar:
            for segment in raw_header.split(";"):
                name, sep, value = segment.partition("=")
                if sep and name.strip() == _SESSION_COOKIE_NAME:
                    session_value = value.strip()
    return session_value, other_cookies


def _build_cookie_header(other_cookies: list[tuple[str, str]], session_cookie_value: str | None) -> str | None:
    parts: list[str] = [f"{name}={value}" for name, value in other_cookies]
    if session_cookie_value is not None:
        parts.append(f"{_SESSION_COOKIE_NAME}={session_cookie_value}")
    if not parts:
        return None
    return "; ".join(parts)


def _extract_issued_maibot_session(set_cookie_headers: Iterable[str]) -> str | None:
    """从上游 Set-Cookie 列表中提取非空且未立即过期的 maibot_session 原始令牌。"""
    for raw_header in set_cookie_headers:
        jar: SimpleCookie = SimpleCookie()
        try:
            jar.load(raw_header)
        except CookieError:
            continue
        morsel = jar.get(_SESSION_COOKIE_NAME)
        if morsel is None or not morsel.value:
            continue
        max_age_raw = str(morsel["max-age"]).strip()
        if max_age_raw:
            try:
                if int(max_age_raw) <= 0:
                    continue
            except ValueError:
                pass
        return decode_maibot_session_cookie(morsel.value)
    return None


def _is_maibot_session_set_cookie(header_value: str) -> bool:
    jar: SimpleCookie = SimpleCookie()
    try:
        jar.load(header_value)
    except CookieError:
        return _SESSION_COOKIE_NAME in header_value.lower()
    if _SESSION_COOKIE_NAME in jar:
        return True
    first_pair = header_value.split(";", 1)[0]
    name, sep, _ = first_pair.partition("=")
    return bool(sep) and name.strip() == _SESSION_COOKIE_NAME


def _format_sealed_session_cookie(sealed_token: str, expires_at: int, *, now: float | None = None) -> str:
    current = time.time() if now is None else now
    max_age = max(1, int(expires_at - current))
    return f"{_SESSION_COOKIE_NAME}={sealed_token}; Max-Age={max_age}; HttpOnly; SameSite=Lax; Path=/"


def _normalize_path(path: str) -> str:
    cleaned = path.rstrip("/")
    return cleaned if cleaned else "/"


class BridgeProxyServer:
    """面向远程隧道的 HTTPS/WSS 鉴权反代网关。"""

    def __init__(
        self,
        crypto_store: BridgeCryptoStore,
        log_ring: RedactedLogRing,
        upstream_resolver: Callable[[], UpstreamTarget],
        server_name_provider: Callable[[], str],
        runtime_profile_provider: Callable[[], RuntimeBridgeProfileDict] | None = None,
        session_ttl_hours_provider: Callable[[], int] | None = None,
        topology_provider: Callable[[], Awaitable[TopologyGraphDict | None]] | None = None,
    ) -> None:
        self._crypto_store = crypto_store
        self._log_ring = log_ring
        self._upstream_resolver = upstream_resolver
        self._server_name_provider = server_name_provider
        self._runtime_profile_provider = runtime_profile_provider or _default_runtime_profile
        self._session_ttl_hours_provider = session_ttl_hours_provider or (lambda: DEFAULT_SESSION_TTL_HOURS)
        self._topology_provider = topology_provider

        self._pair_begin_limiter = SlidingWindowRateLimiter(max_failures=10, window_seconds=60.0)
        self._verify_limiter = SlidingWindowRateLimiter(max_failures=3, window_seconds=300.0)
        self._active_ws: dict[str, set[_ActiveWsSession]] = {}
        self._client_telemetry: dict[str, ClientTelemetryReportDict] = {}

        self._runner: web.AppRunner | None = None
        self._site: web.TCPSite | None = None
        self._client_session: aiohttp.ClientSession | None = None
        self._listen_host = "127.0.0.1"
        self._listen_port = 0
        self._running = False

    @property
    def running(self) -> bool:
        return self._running

    @property
    def listen_port(self) -> int:
        return self._listen_port

    def active_ws_count(self, device_id: str | None = None) -> int:
        if device_id is not None:
            return len(self._active_ws.get(device_id, set()))
        return sum(len(items) for items in self._active_ws.values())

    def active_ws_counts_by_device(self) -> dict[str, int]:
        return {dev_id: len(items) for dev_id, items in self._active_ws.items() if items}

    def snapshot_client_telemetry(self, *, now: float | None = None) -> dict[str, ClientTelemetryReportDict]:
        """返回仍在 TTL 有效期内的客户端遥测快照，并顺带清理过期条目。"""
        current = time.time() if now is None else now
        expired = [
            dev_id
            for dev_id, report in self._client_telemetry.items()
            if (current - report["reported_at"]) > _CLIENT_TELEMETRY_TTL_SECONDS
        ]
        for dev_id in expired:
            self._client_telemetry.pop(dev_id, None)
        return dict(self._client_telemetry)

    def clear_client_telemetry(self, device_ids: Iterable[str] | None = None) -> None:
        """清除指定设备或全部设备的内存遥测缓存。"""
        if device_ids is None:
            self._client_telemetry.clear()
            return
        for item in device_ids:
            cleaned = item.strip()
            if cleaned:
                self._client_telemetry.pop(cleaned, None)

    async def start(
        self,
        bind_host: str = "127.0.0.1",
        port: int = 18443,
        overlay_ipv4: str = DEFAULT_OVERLAY_HOST,
        sni_host: str = "bridge.maipanel.internal",
    ) -> int:
        await self.stop()
        cert_path, key_path, _ = await self._crypto_store.ensure_tls_certificate(
            overlay_ipv4=overlay_ipv4,
            sni_host=sni_host,
        )
        ssl_ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ssl_ctx.minimum_version = ssl.TLSVersion.TLSv1_2
        ssl_ctx.load_cert_chain(certfile=str(cert_path), keyfile=str(key_path))

        app = web.Application(client_max_size=64 * 1024 * 1024)
        app.router.add_post("/_bridge/v1/pair/begin", self._handle_pair_begin)
        app.router.add_post("/_bridge/v1/pair/complete", self._handle_pair_complete)
        app.router.add_post("/_bridge/v1/pair/cancel", self._handle_pair_cancel)
        app.router.add_get("/_bridge/v1/profile", self._handle_runtime_profile)
        app.router.add_post("/_bridge/v1/telemetry", self._handle_client_telemetry)
        app.router.add_route("*", "/{tail:.*}", self._handle_proxy)

        self._client_session = aiohttp.ClientSession(
            auto_decompress=False,
            cookie_jar=aiohttp.DummyCookieJar(),
            timeout=aiohttp.ClientTimeout(total=None, connect=10, sock_connect=10),
        )
        self._runner = web.AppRunner(app, access_log=None)
        await self._runner.setup()
        self._site = web.TCPSite(self._runner, host=bind_host, port=port, ssl_context=ssl_ctx)
        await self._site.start()

        actual_port = port
        server = self._site._server
        if isinstance(server, asyncio.Server) and server.sockets:
            sock_addr = server.sockets[0].getsockname()
            if isinstance(sock_addr, tuple) and len(sock_addr) >= 2 and isinstance(sock_addr[1], int):
                actual_port = sock_addr[1]
        self._listen_host = bind_host
        self._listen_port = actual_port
        self._running = True
        self._log_ring.add("INFO", f"Bridge 反代网关已监听 https://{bind_host}:{actual_port}")
        return actual_port

    async def stop(self) -> None:
        self._running = False
        all_device_ids = list(self._active_ws.keys())
        if all_device_ids:
            await self.disconnect_devices(all_device_ids, code=1001, reason="gateway_stopping")
        if self._site is not None:
            await self._site.stop()
            self._site = None
        if self._runner is not None:
            await self._runner.cleanup()
            self._runner = None
        if self._client_session is not None:
            await self._client_session.close()
            self._client_session = None
        self._client_telemetry.clear()
        self._listen_port = 0

    async def disconnect_devices(
        self,
        device_ids: Iterable[str],
        *,
        code: int = 4001,
        reason: str = "device_revoked",
    ) -> int:
        """立即断开指定设备集合下的全部活跃 WebSocket 连接。"""
        targets: list[_ActiveWsSession] = []
        for raw_id in device_ids:
            cleaned = raw_id.strip()
            if not cleaned:
                continue
            self._client_telemetry.pop(cleaned, None)
            sessions = self._active_ws.get(cleaned)
            if sessions:
                targets.extend(list(sessions))

        closed_count = 0
        for ws_session in targets:
            if ws_session.expiry_task is not None and not ws_session.expiry_task.done():
                ws_session.expiry_task.cancel()
            if ws_session.request_close(code=code, reason=reason):
                closed_count += 1
        if closed_count > 0:
            await asyncio.sleep(0)
        return closed_count

    async def _verify_upstream_identity(self, base_url: str) -> tuple[bool, str]:
        return await probe_upstream_identity(base_url, session=self._client_session)

    async def _handle_pair_begin(self, request: web.Request) -> web.Response:
        allowed, retry_after = self._pair_begin_limiter.check()
        if not allowed:
            return web.json_response(
                {"error_code": "BRIDGE_PAIR_RATE_LIMITED", "message": "配对握手失败次数过多，请稍后重试"},
                status=429,
                headers={"Retry-After": str(retry_after)},
            )

        try:
            raw_payload: object = await request.json()
            payload = _PairBeginRequest.model_validate(raw_payload)
        except (ValidationError, Exception):
            self._pair_begin_limiter.record_failure()
            return web.json_response(
                {"error_code": "BRIDGE_BAD_REQUEST", "message": "请求体必须是合法 JSON"}, status=400
            )

        session, error = await self._crypto_store.begin_pairing(
            pair_token=payload.pair_token,
            client_id=payload.client_id,
            device_model=payload.device_model,
            device_public_key_spki_b64=payload.device_public_key_spki_b64,
            proof_sig=payload.proof_sig,
        )
        if error is not None or session is None:
            self._pair_begin_limiter.record_failure()
            code, msg = error or ("BRIDGE_PAIR_FAILED", "配对握手失败")
            self._log_ring.add("WARN", f"配对阶段 1 校验未通过：{code}")
            return web.json_response({"error_code": code, "message": msg}, status=403)

        self._pair_begin_limiter.reset()
        profile = self._runtime_profile_provider()
        self._log_ring.add(
            "INFO",
            f"设备握手通过，等待 WebUI 登录确认：{session.pending_device_model}（{session.pending_device_id}）",
        )
        return web.json_response(
            {
                "device_id": session.pending_device_id,
                "bridge_version": "1",
                "server_name": self._server_name_provider(),
                "peers": profile["peers"],
                "tunnel_flags": profile["tunnel_flags"],
                "expires_at": session.expires_at,
            }
        )

    async def _handle_pair_complete(self, request: web.Request) -> web.Response:
        try:
            raw_payload: object = await request.json()
            payload = _PairCompleteRequest.model_validate(raw_payload)
        except (ValidationError, Exception):
            return web.json_response(
                {"error_code": "BRIDGE_BAD_REQUEST", "message": "请求体必须是合法 JSON"}, status=400
            )

        webui_token = payload.webui_token.strip()
        if not webui_token:
            return web.json_response(
                {"error_code": "BRIDGE_BAD_REQUEST", "message": "WebUI 访问令牌不能为空"}, status=400
            )

        _, proof_error = await self._crypto_store.verify_pending_pairing_proof(
            pair_token=payload.pair_token,
            client_id=payload.client_id,
            proof_sig=payload.proof_sig,
        )
        if proof_error is not None:
            code, msg = proof_error
            self._log_ring.add("WARN", f"配对阶段 2 归属校验未通过：{code}")
            return web.json_response({"error_code": code, "message": msg}, status=403)

        allowed, retry_after_sec = self._verify_limiter.check()
        if not allowed:
            self._log_ring.add("WARN", f"配对登录核验触发网关熔断保护，需等待 {retry_after_sec} 秒")
            return web.json_response(
                {
                    "error_code": "BRIDGE_VERIFY_RATE_LIMITED",
                    "message": f"登录令牌错误次数过多，请等待 {retry_after_sec} 秒后重试",
                },
                status=429,
                headers={"Retry-After": str(retry_after_sec)},
            )

        client_session = self._client_session
        if client_session is None:
            return web.json_response({"error_code": "BRIDGE_NOT_READY", "message": "网关尚未就绪"}, status=503)

        upstream = self._upstream_resolver()
        identity_ok, identity_err = await self._verify_upstream_identity(upstream.base_url)
        if not identity_ok:
            self._log_ring.add("ERROR", f"上游 MaiBot WebUI 身份校验未通过：{identity_err}")
            return web.json_response(
                {"error_code": "BRIDGE_UPSTREAM_IDENTITY_MISMATCH", "message": identity_err},
                status=502,
            )

        verify_url = f"{upstream.base_url.rstrip('/')}/api/webui/auth/verify"
        try:
            async with client_session.post(
                verify_url,
                json={"token": webui_token},
                allow_redirects=False,
            ) as upstream_resp:
                upstream_status = upstream_resp.status
                upstream_body = await upstream_resp.read()
                upstream_content_type = upstream_resp.headers.get("Content-Type", "application/json")
                retry_after = upstream_resp.headers.get("Retry-After")
        except aiohttp.ClientError as exc:
            self._log_ring.add("ERROR", f"向本机 WebUI 核验登录令牌失败：{exc}")
            return web.json_response(
                {"error_code": "BRIDGE_UPSTREAM_UNREACHABLE", "message": "无法连接宿主机 MaiBot WebUI"},
                status=502,
            )

        valid_login, eval_status, eval_detail = evaluate_upstream_verify_response(upstream_status, upstream_body)
        if not valid_login:
            if eval_status == 502 and eval_detail == "BRIDGE_UPSTREAM_INVALID_RESPONSE":
                self._log_ring.add("ERROR", "上游 WebUI 登录核验返回非预期响应格式")
                return web.json_response(
                    {"error_code": "BRIDGE_UPSTREAM_INVALID_RESPONSE", "message": "上游 WebUI 登录响应格式无效"},
                    status=502,
                )
            if eval_status == 401:
                self._verify_limiter.record_failure()
                locked, attempts = self._crypto_store.record_pairing_complete_failure(payload.pair_token)
                if locked:
                    self._log_ring.add("WARN", f"配对阶段 2 令牌连续错误 {attempts} 次，已自动作废配对码")
                    return web.json_response(
                        {
                            "error_code": "BRIDGE_PAIR_LOCKED",
                            "message": "访问令牌连续核验失败，配对码已作废，请重新扫码配对",
                        },
                        status=403,
                    )
            fail_resp = web.Response(
                status=eval_status,
                body=upstream_body
                if upstream_body
                else json.dumps({"valid": False, "message": eval_detail}).encode("utf-8"),
                headers={"Content-Type": upstream_content_type if upstream_body else "application/json"},
            )
            if retry_after:
                fail_resp.headers["Retry-After"] = retry_after
            self._log_ring.add("WARN", f"配对登录令牌校验未通过，上游返回状态 {eval_status}")
            return fail_resp

        self._verify_limiter.reset()
        device, finalize_error = await self._crypto_store.finalize_pairing(payload.pair_token)
        if finalize_error is not None or device is None:
            code, msg = finalize_error or ("BRIDGE_PAIR_EXPIRED", "配对会话已失效")
            self._log_ring.add("WARN", f"配对最终入库未通过：{code}")
            return web.json_response({"error_code": code, "message": msg}, status=403)

        sealed_token, expires_at = await self._crypto_store.seal_device_session(
            device.device_id,
            webui_token,
            ttl_hours=self._session_ttl_hours_provider(),
        )
        profile = self._runtime_profile_provider()
        self._log_ring.add("INFO", f"设备已完成登录与配对入库：{device.device_name}（{device.device_id}）")
        return web.json_response(
            {
                "device_id": device.device_id,
                "device_name": device.device_name,
                "bridge_version": "1",
                "server_name": self._server_name_provider(),
                "peers": profile["peers"],
                "tunnel_flags": profile["tunnel_flags"],
                "session_token": sealed_token,
                "session_expires_at": float(expires_at),
            }
        )

    async def _handle_pair_cancel(self, request: web.Request) -> web.Response:
        pair_token: str | None = None
        try:
            raw_payload: object = await request.json()
            payload = _PairCancelRequest.model_validate(raw_payload)
            pair_token = payload.pair_token.strip() or None
        except (ValidationError, Exception):
            pair_token = None
        cancelled = self._crypto_store.cancel_pairing(pair_token=pair_token)
        if cancelled:
            self._log_ring.add("INFO", "客户端已主动终止当前配对流程")
        return web.json_response({"cancelled": cancelled})

    async def _handle_runtime_profile(self, request: web.Request) -> web.Response:
        """向已授权客户端下发宿主机当前节点与 EasyTier 传输配置。"""
        ok, err_code, err_msg = await self._crypto_store.verify_request(
            device_id=request.headers.get("X-MaiPanel-Device-Id", ""),
            timestamp_str=request.headers.get("X-MaiPanel-Timestamp", ""),
            nonce=request.headers.get("X-MaiPanel-Nonce", ""),
            signature_b64url=request.headers.get("X-MaiPanel-Signature", ""),
            method=request.method,
            path_and_query=request.raw_path,
            body_bytes=b"",
        )
        if not ok:
            self._log_ring.add("WARN", f"拦截未授权配置读取请求：{err_code}")
            return web.json_response(
                {"error_code": err_code or "BRIDGE_SIGNATURE_INVALID", "message": err_msg or "访问被拒绝"},
                status=403,
            )

        profile = self._runtime_profile_provider()
        return web.json_response(
            {
                "bridge_version": "1",
                "server_name": self._server_name_provider(),
                "peers": profile["peers"],
                "tunnel_flags": profile["tunnel_flags"],
            }
        )

    async def _handle_client_telemetry(self, request: web.Request) -> web.Response:
        """接收已授权 MaiPanel 客户端上报的本机直连链路遥测，用于补齐后半段拓扑指标。"""
        body_bytes = await request.read()
        if len(body_bytes) > _CLIENT_TELEMETRY_MAX_BYTES:
            return web.json_response(
                {"error_code": "BRIDGE_TELEMETRY_TOO_LARGE", "message": "遥测上报载荷过大"},
                status=413,
            )

        device_id = request.headers.get("X-MaiPanel-Device-Id", "").strip()
        ok, err_code, err_msg = await self._crypto_store.verify_request(
            device_id=device_id,
            timestamp_str=request.headers.get("X-MaiPanel-Timestamp", ""),
            nonce=request.headers.get("X-MaiPanel-Nonce", ""),
            signature_b64url=request.headers.get("X-MaiPanel-Signature", ""),
            method=request.method,
            path_and_query=request.raw_path,
            body_bytes=body_bytes,
        )
        if not ok:
            self._log_ring.add("WARN", f"拦截未授权遥测上报请求：{err_code}")
            return web.json_response(
                {"error_code": err_code or "BRIDGE_SIGNATURE_INVALID", "message": err_msg or "访问被拒绝"},
                status=403,
            )

        try:
            raw_payload: object = json.loads(body_bytes.decode("utf-8"))
            parsed = _ClientTelemetryReportPayload.model_validate(raw_payload)
        except (UnicodeDecodeError, json.JSONDecodeError, ValidationError):
            return web.json_response(
                {"error_code": "BRIDGE_TELEMETRY_INVALID", "message": "遥测上报载荷格式不合法"},
                status=400,
            )

        links: list[ClientReportedLinkDict] = [
            {
                "remote_peer_id": link.remote_peer_id if link.remote_peer_id and link.remote_peer_id > 0 else None,
                "remote_hostname": link.remote_hostname.strip(),
                "remote_ipv4": link.remote_ipv4.strip(),
                "is_public_server": bool(link.is_public_server),
                "tunnel_protos": [p.strip().lower()[:16] for p in link.tunnel_protos if p.strip()],
                "latency_ms": float(link.latency_ms) if link.latency_ms is not None else None,
                "loss_rate": float(link.loss_rate) if link.loss_rate is not None else None,
                "rx_bytes": int(link.rx_bytes),
                "tx_bytes": int(link.tx_bytes),
                "fec_active": bool(link.fec_active),
            }
            for link in parsed.direct_links
        ]
        self._client_telemetry[device_id] = {
            "device_id": device_id,
            "local_peer_id": parsed.local_peer_id if parsed.local_peer_id and parsed.local_peer_id > 0 else None,
            "local_virtual_ipv4": parsed.local_virtual_ipv4.strip(),
            "local_udp_nat_type": parsed.local_udp_nat_type.strip() or "Unknown",
            "local_tcp_nat_type": parsed.local_tcp_nat_type.strip() or "Unknown",
            "route_mode": parsed.route_mode,
            "host_next_hop_peer_id": (
                parsed.host_next_hop_peer_id
                if parsed.host_next_hop_peer_id and parsed.host_next_hop_peer_id > 0
                else None
            ),
            "direct_links": links,
            "reported_at": time.time(),
        }
        topology_snapshot: TopologyGraphDict | None = None
        if self._topology_provider is not None:
            try:
                topology_snapshot = await self._topology_provider()
            except Exception as exc:
                self._log_ring.add("WARN", f"采集返回给客户端的拓扑快照失败：{exc}")
        response_payload: dict[str, object] = {
            "ok": True,
            "ttl_seconds": int(_CLIENT_TELEMETRY_TTL_SECONDS),
        }
        if topology_snapshot is not None:
            response_payload["topology"] = topology_snapshot
        return web.json_response(response_payload)

    async def _handle_proxy(self, request: web.Request) -> web.StreamResponse:
        is_ws = (
            request.headers.get("Upgrade", "").lower() == "websocket"
            and "upgrade" in request.headers.get("Connection", "").lower()
        )
        body_bytes = b"" if is_ws else await request.read()
        device_id = request.headers.get("X-MaiPanel-Device-Id", "").strip()
        ok, err_code, err_msg = await self._crypto_store.verify_request(
            device_id=device_id,
            timestamp_str=request.headers.get("X-MaiPanel-Timestamp", ""),
            nonce=request.headers.get("X-MaiPanel-Nonce", ""),
            signature_b64url=request.headers.get("X-MaiPanel-Signature", ""),
            method=request.method,
            path_and_query=request.raw_path,
            body_bytes=body_bytes,
        )
        if not ok:
            self._log_ring.add("WARN", f"拦截未授权请求：{err_code} ({request.method} {request.path})")
            return web.json_response(
                {"error_code": err_code or "BRIDGE_SIGNATURE_INVALID", "message": err_msg or "访问被拒绝"},
                status=403,
            )

        norm_path = _normalize_path(request.path)
        raw_session_cookie, other_cookies = _parse_request_cookies(request.headers.getall("Cookie", []))
        translated_cookie_value: str | None = None
        session_expires_at: int | None = None

        if raw_session_cookie is not None:
            try:
                unsealed = await self._crypto_store.unseal_device_session(device_id, raw_session_cookie)
                translated_cookie_value = encode_maibot_session_cookie(unsealed.webui_token)
                session_expires_at = unsealed.expires_at
            except SessionCipherError as exc:
                if norm_path == "/api/webui/auth/check":
                    return web.json_response({"authenticated": False})
                if norm_path not in _COOKIE_STRIP_ON_INVALID_PATHS:
                    status_code = 403 if exc.code == "BRIDGE_DEVICE_REVOKED" else 401
                    return web.json_response({"error_code": exc.code, "message": exc.message}, status=status_code)
        elif is_ws or norm_path == "/api/webui/ws":
            return web.json_response(
                {"error_code": "BRIDGE_SESSION_MISSING", "message": "缺少设备会话凭证"},
                status=401,
            )

        upstream = self._upstream_resolver()
        target_url = f"{upstream.base_url.rstrip('/')}{request.raw_path}"
        forward_headers = self._filter_request_headers(request.headers.items(), strip_cookie=True)
        cookie_header = _build_cookie_header(other_cookies, translated_cookie_value)
        if cookie_header is not None:
            forward_headers.append(("Cookie", cookie_header))

        if is_ws:
            if session_expires_at is None:
                return web.json_response(
                    {"error_code": "BRIDGE_SESSION_MISSING", "message": "缺少设备会话凭证"},
                    status=401,
                )
            return await self._proxy_websocket(
                request=request,
                device_id=device_id,
                session_expires_at=session_expires_at,
                target_url=target_url,
                headers=forward_headers,
            )

        method_upper = request.method.upper()
        if method_upper == "POST" and norm_path == "/api/webui/auth/verify":
            return await self._handle_proxy_auth_verify(device_id, target_url, forward_headers, body_bytes)
        if method_upper == "POST" and norm_path == "/api/webui/auth/update":
            if session_expires_at is None:
                return web.json_response(
                    {"error_code": "BRIDGE_SESSION_MISSING", "message": "修改令牌需要有效的设备会话"},
                    status=401,
                )
            return await self._handle_proxy_auth_update(device_id, target_url, forward_headers, body_bytes)
        if method_upper == "POST" and norm_path == "/api/webui/auth/regenerate":
            return await self._handle_proxy_auth_regenerate(device_id, target_url, forward_headers, body_bytes)
        if method_upper == "POST" and norm_path == "/api/webui/setup/reset":
            return await self._handle_proxy_setup_reset(device_id, target_url, forward_headers, body_bytes)

        return await self._proxy_http(request, target_url, forward_headers, body_bytes)

    async def _handle_proxy_auth_verify(
        self,
        device_id: str,
        target_url: str,
        headers: list[tuple[str, str]],
        body_bytes: bytes,
    ) -> web.Response:
        session = self._client_session
        if session is None:
            return web.json_response({"error_code": "BRIDGE_NOT_READY", "message": "网关尚未就绪"}, status=503)

        try:
            raw_json: object = json.loads(body_bytes.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            return web.json_response(
                {"error_code": "BRIDGE_BAD_REQUEST", "message": "请求体必须是合法 JSON"}, status=400
            )
        if not isinstance(raw_json, dict) or not isinstance(raw_json.get("token"), str):
            return web.json_response({"error_code": "BRIDGE_BAD_REQUEST", "message": "缺少 token 字段"}, status=400)

        submitted_token = raw_json["token"]
        if not submitted_token:
            return web.json_response({"error_code": "BRIDGE_BAD_REQUEST", "message": "访问令牌不能为空"}, status=400)

        if is_sealed_session_token(submitted_token):
            try:
                unsealed = await self._crypto_store.unseal_device_session(device_id, submitted_token)
            except SessionCipherError as exc:
                status_code = 403 if exc.code == "BRIDGE_DEVICE_REVOKED" else 401
                return web.json_response({"error_code": exc.code, "message": exc.message}, status=status_code)
            effective_token = unsealed.webui_token
        else:
            effective_token = submitted_token

        allowed, retry_after_sec = self._verify_limiter.check()
        if not allowed:
            return web.json_response(
                {
                    "error_code": "BRIDGE_VERIFY_RATE_LIMITED",
                    "message": f"登录令牌错误次数过多，请等待 {retry_after_sec} 秒后重试",
                },
                status=429,
                headers={"Retry-After": str(retry_after_sec)},
            )

        rewritten_payload = dict(raw_json)
        rewritten_payload["token"] = effective_token
        rewritten_body = json.dumps(rewritten_payload, ensure_ascii=False).encode("utf-8")
        cleaned_headers = [(k, v) for k, v in headers if k.lower() != "content-type"]
        cleaned_headers.append(("Content-Type", "application/json"))

        try:
            async with session.post(
                target_url,
                headers=cleaned_headers,
                data=rewritten_body,
                allow_redirects=False,
            ) as upstream_resp:
                upstream_status = upstream_resp.status
                upstream_body = await upstream_resp.read()
                upstream_headers = list(upstream_resp.headers.items())
        except aiohttp.ClientError as exc:
            self._log_ring.add("ERROR", f"转发登录核验至本机 WebUI 失败：{exc}")
            return web.json_response(
                {"error_code": "BRIDGE_UPSTREAM_UNREACHABLE", "message": "无法连接宿主机 MaiBot WebUI"},
                status=502,
            )

        valid_login, eval_status, eval_detail = evaluate_upstream_verify_response(upstream_status, upstream_body)
        if not valid_login:
            if eval_status == 502 and eval_detail == "BRIDGE_UPSTREAM_INVALID_RESPONSE":
                return web.json_response(
                    {"error_code": "BRIDGE_UPSTREAM_INVALID_RESPONSE", "message": "上游 WebUI 登录响应格式无效"},
                    status=502,
                )
            if eval_status == 401:
                self._verify_limiter.record_failure()
            resp = web.Response(status=eval_status, body=upstream_body)
            self._copy_sanitized_response_headers(upstream_headers, resp)
            return resp

        self._verify_limiter.reset()
        sealed_token, expires_at = await self._crypto_store.seal_device_session(
            device_id,
            effective_token,
            ttl_hours=self._session_ttl_hours_provider(),
        )
        resp = web.Response(status=200, body=upstream_body)
        self._copy_sanitized_response_headers(upstream_headers, resp)
        resp.headers.add("Set-Cookie", _format_sealed_session_cookie(sealed_token, expires_at))
        return resp

    async def _handle_proxy_auth_update(
        self,
        device_id: str,
        target_url: str,
        headers: list[tuple[str, str]],
        body_bytes: bytes,
    ) -> web.Response:
        session = self._client_session
        if session is None:
            return web.json_response({"error_code": "BRIDGE_NOT_READY", "message": "网关尚未就绪"}, status=503)

        new_token: str | None = None
        try:
            parsed_req: object = json.loads(body_bytes.decode("utf-8"))
            if isinstance(parsed_req, dict) and isinstance(parsed_req.get("new_token"), str):
                candidate = parsed_req["new_token"]
                if candidate:
                    new_token = candidate
        except (UnicodeDecodeError, json.JSONDecodeError):
            new_token = None

        try:
            async with session.post(
                target_url,
                headers=headers,
                data=body_bytes if body_bytes else None,
                allow_redirects=False,
            ) as upstream_resp:
                upstream_status = upstream_resp.status
                upstream_body = await upstream_resp.read()
                upstream_headers = list(upstream_resp.headers.items())
        except aiohttp.ClientError as exc:
            self._log_ring.add("ERROR", f"转发修改令牌请求至本机 WebUI 失败：{exc}")
            return web.json_response(
                {"error_code": "BRIDGE_UPSTREAM_UNREACHABLE", "message": "无法连接宿主机 MaiBot WebUI"},
                status=502,
            )

        resp = web.Response(status=upstream_status, body=upstream_body)
        self._copy_sanitized_response_headers(upstream_headers, resp)
        if upstream_status == 200 and new_token is not None:
            try:
                parsed_resp: object = json.loads(upstream_body.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError):
                parsed_resp = None
            if isinstance(parsed_resp, dict) and parsed_resp.get("success") is True:
                sealed_token, expires_at = await self._crypto_store.seal_device_session(
                    device_id,
                    new_token,
                    ttl_hours=self._session_ttl_hours_provider(),
                )
                resp.headers.add("Set-Cookie", _format_sealed_session_cookie(sealed_token, expires_at))
        return resp

    async def _handle_proxy_auth_regenerate(
        self,
        device_id: str,
        target_url: str,
        headers: list[tuple[str, str]],
        body_bytes: bytes,
    ) -> web.Response:
        session = self._client_session
        if session is None:
            return web.json_response({"error_code": "BRIDGE_NOT_READY", "message": "网关尚未就绪"}, status=503)

        try:
            async with session.post(
                target_url,
                headers=headers,
                data=body_bytes if body_bytes else None,
                allow_redirects=False,
            ) as upstream_resp:
                upstream_status = upstream_resp.status
                upstream_body = await upstream_resp.read()
                upstream_headers = list(upstream_resp.headers.items())
        except aiohttp.ClientError as exc:
            self._log_ring.add("ERROR", f"转发重新生成令牌请求至本机 WebUI 失败：{exc}")
            return web.json_response(
                {"error_code": "BRIDGE_UPSTREAM_UNREACHABLE", "message": "无法连接宿主机 MaiBot WebUI"},
                status=502,
            )

        resp = web.Response(status=upstream_status, body=upstream_body)
        self._copy_sanitized_response_headers(upstream_headers, resp)
        if upstream_status == 200:
            try:
                parsed_resp: object = json.loads(upstream_body.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError):
                parsed_resp = None
            if (
                isinstance(parsed_resp, dict)
                and parsed_resp.get("success") is True
                and isinstance(parsed_resp.get("token"), str)
                and parsed_resp["token"]
            ):
                sealed_token, expires_at = await self._crypto_store.seal_device_session(
                    device_id,
                    parsed_resp["token"],
                    ttl_hours=self._session_ttl_hours_provider(),
                )
                resp.headers.add("Set-Cookie", _format_sealed_session_cookie(sealed_token, expires_at))
        return resp

    async def _handle_proxy_setup_reset(
        self,
        device_id: str,
        target_url: str,
        headers: list[tuple[str, str]],
        body_bytes: bytes,
    ) -> web.Response:
        session = self._client_session
        if session is None:
            return web.json_response({"error_code": "BRIDGE_NOT_READY", "message": "网关尚未就绪"}, status=503)

        try:
            async with session.post(
                target_url,
                headers=headers,
                data=body_bytes if body_bytes else None,
                allow_redirects=False,
            ) as upstream_resp:
                upstream_status = upstream_resp.status
                upstream_body = await upstream_resp.read()
                upstream_headers = list(upstream_resp.headers.items())
                upstream_set_cookies = upstream_resp.headers.getall("Set-Cookie", [])
        except aiohttp.ClientError as exc:
            self._log_ring.add("ERROR", f"转发配置重置请求至本机 WebUI 失败：{exc}")
            return web.json_response(
                {"error_code": "BRIDGE_UPSTREAM_UNREACHABLE", "message": "无法连接宿主机 MaiBot WebUI"},
                status=502,
            )

        resp = web.Response(status=upstream_status, body=upstream_body)
        self._copy_sanitized_response_headers(upstream_headers, resp)
        issued_raw_token = _extract_issued_maibot_session(upstream_set_cookies)
        if upstream_status == 200 and issued_raw_token is not None:
            sealed_token, expires_at = await self._crypto_store.seal_device_session(
                device_id,
                issued_raw_token,
                ttl_hours=self._session_ttl_hours_provider(),
            )
            resp.headers.add("Set-Cookie", _format_sealed_session_cookie(sealed_token, expires_at))
        return resp

    async def _proxy_http(
        self,
        request: web.Request,
        target_url: str,
        headers: list[tuple[str, str]],
        body_bytes: bytes,
    ) -> web.StreamResponse:
        session = self._client_session
        if session is None:
            return web.json_response({"error_code": "BRIDGE_NOT_READY", "message": "网关尚未就绪"}, status=503)
        try:
            async with session.request(
                method=request.method,
                url=target_url,
                headers=headers,
                data=body_bytes if body_bytes else None,
                allow_redirects=False,
            ) as upstream_resp:
                resp = web.StreamResponse(status=upstream_resp.status, reason=upstream_resp.reason)
                self._copy_sanitized_response_headers(upstream_resp.headers.items(), resp)
                await resp.prepare(request)
                async for chunk in upstream_resp.content.iter_chunked(65536):
                    await resp.write(chunk)
                await resp.write_eof()
                return resp
        except aiohttp.ClientError as exc:
            self._log_ring.add("ERROR", f"转发至本机 WebUI 失败：{exc}")
            return web.json_response(
                {"error_code": "BRIDGE_UPSTREAM_UNREACHABLE", "message": "无法连接宿主机 MaiBot WebUI"},
                status=502,
            )

    async def _proxy_websocket(
        self,
        *,
        request: web.Request,
        device_id: str,
        session_expires_at: int,
        target_url: str,
        headers: list[tuple[str, str]],
    ) -> web.WebSocketResponse:
        session = self._client_session
        if session is None:
            raise web.HTTPServiceUnavailable(text="Bridge gateway unavailable")

        ws_url = target_url.replace("https://", "wss://", 1).replace("http://", "ws://", 1)
        ws_headers = [(k, v) for k, v in headers if not k.lower().startswith("sec-websocket-")]
        protocols = [p.strip() for p in request.headers.get("Sec-WebSocket-Protocol", "").split(",") if p.strip()]

        try:
            upstream_ws = await session.ws_connect(
                ws_url,
                headers=ws_headers,
                protocols=protocols,
                autoping=True,
                heartbeat=30.0,
            )
        except aiohttp.ClientError as exc:
            self._log_ring.add("ERROR", f"上游 WebSocket 握手失败：{exc}")
            raise web.HTTPBadGateway(text="Upstream WebSocket handshake failed") from exc

        client_ws = web.WebSocketResponse(protocols=protocols, autoping=True, heartbeat=30.0)
        await client_ws.prepare(request)

        active = _ActiveWsSession(device_id=device_id, client_ws=client_ws, upstream_ws=upstream_ws)
        device_bucket = self._active_ws.setdefault(device_id, set())
        device_bucket.add(active)

        async def expire_guard() -> None:
            remaining = max(0.0, float(session_expires_at) - time.time())
            await asyncio.sleep(remaining)
            active.request_close(code=4001, reason="session_expired")

        active.expiry_task = asyncio.create_task(expire_guard())

        async def client_to_upstream() -> None:
            async for msg in client_ws:
                if msg.type == aiohttp.WSMsgType.TEXT:
                    await upstream_ws.send_str(msg.data)
                elif msg.type == aiohttp.WSMsgType.BINARY:
                    await upstream_ws.send_bytes(msg.data)
                elif msg.type == aiohttp.WSMsgType.CLOSE:
                    code = int(msg.data) if isinstance(msg.data, int) else 1000
                    extra = msg.extra if isinstance(msg.extra, str) else ""
                    await upstream_ws.close(code=code, message=extra.encode("utf-8"))
                    break

        async def upstream_to_client() -> None:
            async for msg in upstream_ws:
                if msg.type == aiohttp.WSMsgType.TEXT:
                    await client_ws.send_str(msg.data)
                elif msg.type == aiohttp.WSMsgType.BINARY:
                    await client_ws.send_bytes(msg.data)
                elif msg.type == aiohttp.WSMsgType.CLOSE:
                    code = int(msg.data) if isinstance(msg.data, int) else 1000
                    extra = msg.extra if isinstance(msg.extra, str) else ""
                    await client_ws.close(code=code, message=extra.encode("utf-8"))
                    break

        t1 = asyncio.create_task(client_to_upstream())
        t2 = asyncio.create_task(upstream_to_client())
        t_close = asyncio.create_task(active.close_event.wait())
        try:
            done, pending = await asyncio.wait({t1, t2, t_close}, return_when=asyncio.FIRST_COMPLETED)
            for task in pending:
                task.cancel()
            if pending:
                await asyncio.gather(*pending, return_exceptions=True)
            for task in done:
                if not task.cancelled():
                    task.exception()
        finally:
            if active.expiry_task is not None and not active.expiry_task.done():
                active.expiry_task.cancel()
            bucket = self._active_ws.get(device_id)
            if bucket is not None:
                bucket.discard(active)
                if not bucket:
                    self._active_ws.pop(device_id, None)
            if not client_ws.closed:
                if active.close_event.is_set():
                    await client_ws.close(
                        code=active.close_code,
                        message=active.close_reason.encode("utf-8"),
                    )
                else:
                    await client_ws.close()
            if not upstream_ws.closed:
                await upstream_ws.close()
        return client_ws

    @staticmethod
    def _copy_sanitized_response_headers(
        raw_headers: Iterable[tuple[str, str]],
        response: web.StreamResponse,
    ) -> None:
        is_buffered_response = isinstance(response, web.Response)
        for key, value in raw_headers:
            low = key.lower()
            if low in _HOP_BY_HOP_HEADERS:
                continue
            if is_buffered_response and low == "content-length":
                continue
            if low == "set-cookie" and _is_maibot_session_set_cookie(value):
                continue
            if low == "content-type":
                response.headers["Content-Type"] = value
                continue
            response.headers.add(key, value)

    @staticmethod
    def _filter_request_headers(
        raw_headers: Iterable[tuple[str, str]],
        *,
        strip_cookie: bool = False,
    ) -> list[tuple[str, str]]:
        out: list[tuple[str, str]] = []
        for key, value in raw_headers:
            low = key.lower()
            if low in _HOP_BY_HOP_HEADERS or low in _STRIPPED_FORWARDING_HEADERS or low.startswith("x-maipanel-"):
                continue
            if strip_cookie and low == "cookie":
                continue
            out.append((key, value))
        return out
