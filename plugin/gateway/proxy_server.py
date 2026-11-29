"""基于 aiohttp 的自签名 HTTPS/WSS 网关、运行时配置下发与上游 WebUI 动态反代服务。"""

import asyncio
import json
import ssl
from collections.abc import Callable, Iterable

import aiohttp
from aiohttp import web
from pydantic import BaseModel, ConfigDict, ValidationError

from ..core.config import DEFAULT_OVERLAY_HOST, TunnelFlags
from ..core.logging import RedactedLogRing
from ..core.schemas import RuntimeBridgeProfileDict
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


def _default_runtime_profile() -> RuntimeBridgeProfileDict:
    return {
        "peers": [],
        "tunnel_flags": TunnelFlags().to_dict(),
    }


class BridgeProxyServer:
    """面向远程隧道的 HTTPS/WSS 鉴权反代网关。"""

    def __init__(
        self,
        crypto_store: BridgeCryptoStore,
        log_ring: RedactedLogRing,
        upstream_resolver: Callable[[], UpstreamTarget],
        server_name_provider: Callable[[], str],
        runtime_profile_provider: Callable[[], RuntimeBridgeProfileDict] | None = None,
    ) -> None:
        self._crypto_store = crypto_store
        self._log_ring = log_ring
        self._upstream_resolver = upstream_resolver
        self._server_name_provider = server_name_provider
        self._runtime_profile_provider = runtime_profile_provider or _default_runtime_profile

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
        if self._site is not None:
            await self._site.stop()
            self._site = None
        if self._runner is not None:
            await self._runner.cleanup()
            self._runner = None
        if self._client_session is not None:
            await self._client_session.close()
            self._client_session = None
        self._listen_port = 0

    async def _handle_pair_begin(self, request: web.Request) -> web.Response:
        try:
            raw_payload: object = await request.json()
            payload = _PairBeginRequest.model_validate(raw_payload)
        except (ValidationError, Exception):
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
            code, msg = error or ("BRIDGE_PAIR_FAILED", "配对握手失败")
            self._log_ring.add("WARN", f"配对阶段 1 校验未通过：{code}")
            return web.json_response({"error_code": code, "message": msg}, status=403)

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

        client_session = self._client_session
        if client_session is None:
            return web.json_response({"error_code": "BRIDGE_NOT_READY", "message": "网关尚未就绪"}, status=503)

        upstream = self._upstream_resolver()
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
                set_cookies = upstream_resp.headers.getall("Set-Cookie", [])
                retry_after = upstream_resp.headers.get("Retry-After")
        except aiohttp.ClientError as exc:
            self._log_ring.add("ERROR", f"向本机 WebUI 核验登录令牌失败：{exc}")
            return web.json_response(
                {"error_code": "BRIDGE_UPSTREAM_UNREACHABLE", "message": "无法连接宿主机 MaiBot WebUI"},
                status=502,
            )

        valid_login = upstream_status == 200
        if valid_login and upstream_body:
            try:
                parsed_body: object = json.loads(upstream_body.decode("utf-8"))
                if isinstance(parsed_body, dict) and parsed_body.get("valid") is False:
                    valid_login = False
            except (UnicodeDecodeError, json.JSONDecodeError):
                pass

        if not valid_login:
            resp_status = 401 if upstream_status == 200 else upstream_status
            fail_resp = web.Response(
                status=resp_status,
                body=upstream_body,
                headers={"Content-Type": upstream_content_type},
            )
            if retry_after:
                fail_resp.headers["Retry-After"] = retry_after
            self._log_ring.add("WARN", f"配对登录令牌校验未通过，上游返回状态 {resp_status}")
            return fail_resp

        device, finalize_error = await self._crypto_store.finalize_pairing(payload.pair_token)
        if finalize_error is not None or device is None:
            code, msg = finalize_error or ("BRIDGE_PAIR_EXPIRED", "配对会话已失效")
            self._log_ring.add("WARN", f"配对最终入库未通过：{code}")
            return web.json_response({"error_code": code, "message": msg}, status=403)

        profile = self._runtime_profile_provider()
        self._log_ring.add("INFO", f"设备已完成登录与配对入库：{device.device_name}（{device.device_id}）")
        ok_resp = web.json_response(
            {
                "device_id": device.device_id,
                "device_name": device.device_name,
                "bridge_version": "1",
                "server_name": self._server_name_provider(),
                "peers": profile["peers"],
                "tunnel_flags": profile["tunnel_flags"],
            }
        )
        for cookie_header in set_cookies:
            ok_resp.headers.add("Set-Cookie", cookie_header)
        return ok_resp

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

    async def _handle_proxy(self, request: web.Request) -> web.StreamResponse:
        is_ws = (
            request.headers.get("Upgrade", "").lower() == "websocket"
            and "upgrade" in request.headers.get("Connection", "").lower()
        )
        body_bytes = b"" if is_ws else await request.read()
        ok, err_code, err_msg = await self._crypto_store.verify_request(
            device_id=request.headers.get("X-MaiPanel-Device-Id", ""),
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

        upstream = self._upstream_resolver()
        target_url = f"{upstream.base_url.rstrip('/')}{request.raw_path}"
        forward_headers = self._filter_request_headers(request.headers.items())
        if is_ws:
            return await self._proxy_websocket(request, target_url, forward_headers)
        return await self._proxy_http(request, target_url, forward_headers, body_bytes)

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
                for key, value in upstream_resp.headers.items():
                    if key.lower() in _HOP_BY_HOP_HEADERS:
                        continue
                    resp.headers.add(key, value)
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
        request: web.Request,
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
        try:
            done, pending = await asyncio.wait({t1, t2}, return_when=asyncio.FIRST_COMPLETED)
            for task in pending:
                task.cancel()
            for task in done:
                if not task.cancelled():
                    task.exception()
        finally:
            if not upstream_ws.closed:
                await upstream_ws.close()
            if not client_ws.closed:
                await client_ws.close()
        return client_ws

    @staticmethod
    def _filter_request_headers(raw_headers: Iterable[tuple[str, str]]) -> list[tuple[str, str]]:
        out: list[tuple[str, str]] = []
        for key, value in raw_headers:
            low = key.lower()
            if low in _HOP_BY_HOP_HEADERS or low.startswith("x-maipanel-"):
                continue
            out.append((key, value))
        return out
