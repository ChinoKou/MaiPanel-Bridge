"""上游探测、两阶段配对网关、AEAD 会话翻译、限流熔断、HTTPS/WSS 反代与插件主类 API 测试。"""

import asyncio
import base64
import hashlib
import json
import secrets
import ssl
import time
import urllib.parse
import zipfile
from pathlib import Path

import aiohttp
import pytest
from aiohttp import web
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec

from plugin.core.config import TunnelFlags
from plugin.core.logging import RedactedLogRing
from plugin.core.schemas import TopologyGraphDict
from plugin.gateway import BridgeProxyServer, UpstreamTarget, resolve_webui_upstream
from plugin.gateway.proxy_server import evaluate_upstream_verify_response
from plugin.main import create_plugin
from plugin.security import BridgeCryptoStore, SessionCipher, SessionCipherError, is_sealed_session_token
from plugin.storage import BridgeStateStore
from plugin.tunnel.binary_manager import EasyTierBinaryManager, sha256_file


def _b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _sign_headers(
    private_key: ec.EllipticCurvePrivateKey,
    device_id: str,
    method: str,
    path_and_query: str,
    body_bytes: bytes = b"",
    timestamp: int | None = None,
    nonce: str | None = None,
    extra_headers: dict[str, str] | None = None,
) -> dict[str, str]:
    ts = str(int(time.time()) if timestamp is None else timestamp)
    nc = secrets.token_hex(16) if nonce is None else nonce
    body_hash = hashlib.sha256(body_bytes).hexdigest()
    canonical = f"{method.upper()}\n{path_and_query}\n{ts}\n{nc}\n{body_hash}".encode()
    sig = private_key.sign(canonical, ec.ECDSA(hashes.SHA256()))
    headers = {
        "X-MaiPanel-Device-Id": device_id,
        "X-MaiPanel-Timestamp": ts,
        "X-MaiPanel-Nonce": nc,
        "X-MaiPanel-Signature": _b64url(sig),
    }
    if extra_headers:
        headers.update(extra_headers)
    return headers


def test_upstream_resolution_loopback_constraints() -> None:
    u1 = resolve_webui_upstream("0.0.0.0", 8002, env={})
    assert u1.base_url == "http://127.0.0.1:8002" and u1.loopback_allowed
    u2 = resolve_webui_upstream("127.0.0.1", 8001, allowed_ips=["192.168.1.0/24"], env={})
    assert not u2.loopback_allowed and "127.0.0.1" in u2.warning
    u3 = resolve_webui_upstream("127.0.0.1", 8001, env={"HTTP_HOST": "::1"})
    assert u3.base_url == "http://[::1]:8001"
    u4 = resolve_webui_upstream("127.0.0.1", 8001, upstream_override="http://127.0.0.1:9999/", env={})
    assert u4.base_url == "http://127.0.0.1:9999" and u4.source == "override"
    u5 = resolve_webui_upstream("127.0.0.1", 8001, upstream_override="http://localhost:8001", env={})
    assert u5.base_url == "http://localhost:8001"
    u6 = resolve_webui_upstream("127.0.0.1", 8001, upstream_override="http://[::1]:8001/", env={})
    assert u6.base_url == "http://[::1]:8001"

    # 非回环自动推导收敛为本机回环
    u_lan_auto = resolve_webui_upstream("192.168.1.10", 8001, env={})
    assert u_lan_auto.base_url == "http://127.0.0.1:8001"

    for invalid_override in (
        "https://example.com:8001",
        "http://192.168.1.10:8001",
        "http://0.0.0.0:8001",
        "http://[::]:8001",
        "http://127.0.0.1:8001/api",
        "http://127.0.0.1:8001?x=1",
        "http://127.0.0.1:8001#frag",
        "http://user:pass@127.0.0.1:8001",
        "ftp://127.0.0.1:8001",
    ):
        with pytest.raises(ValueError):
            resolve_webui_upstream("127.0.0.1", 8001, upstream_override=invalid_override, env={})


def test_verify_response_strict_whitelist_and_session_cipher() -> None:
    assert evaluate_upstream_verify_response(200, b'{"valid": true}') == (True, 200, "")
    ok_false, status_false, _ = evaluate_upstream_verify_response(200, b'{"valid": false, "message": "bad"}')
    assert not ok_false and status_false == 401
    for bad_body in (b"", b"not-json", b"[]", b"{}", b'{"valid": "true"}', b'{"valid": 1}'):
        ok, status, code = evaluate_upstream_verify_response(200, bad_body)
        assert not ok and status == 502 and code == "BRIDGE_UPSTREAM_INVALID_RESPONSE"

    cipher = SessionCipher("ab" * 32)
    sealed, exp = cipher.seal(
        device_id="dev-1",
        session_version=1,
        webui_token="密码-secret!@#",
        ttl_seconds=3600,
        now=1000.0,
    )
    assert is_sealed_session_token(sealed)
    assert exp == 4600

    unsealed = cipher.unseal(token=sealed, device_id="dev-1", session_version=1, now=1500.0)
    assert unsealed.webui_token == "密码-secret!@#"

    # 跨设备、版本递增、密文篡改均拒绝
    with pytest.raises(SessionCipherError) as err_dev:
        cipher.unseal(token=sealed, device_id="dev-2", session_version=1, now=1500.0)
    assert err_dev.value.code == "BRIDGE_SESSION_INVALID"

    with pytest.raises(SessionCipherError) as err_ver:
        cipher.unseal(token=sealed, device_id="dev-1", session_version=2, now=1500.0)
    assert err_ver.value.code == "BRIDGE_SESSION_INVALID"

    tampered = sealed[:-1] + ("A" if sealed[-1] != "A" else "B")
    with pytest.raises(SessionCipherError) as err_tamper:
        cipher.unseal(token=tampered, device_id="dev-1", session_version=1, now=1500.0)
    assert err_tamper.value.code == "BRIDGE_SESSION_INVALID"

    with pytest.raises(SessionCipherError) as err_exp:
        cipher.unseal(token=sealed, device_id="dev-1", session_version=1, now=5000.0)
    assert err_exp.value.code == "BRIDGE_SESSION_EXPIRED"


@pytest.mark.asyncio
async def test_proxy_e2e_aead_session_cookie_translation_ws_revoke_and_header_sanitization(tmp_path: Path) -> None:
    received_headers: list[dict[str, str]] = []
    received_verify_tokens: list[str] = []
    active_webui_token = {"value": "初始令牌-测试123"}

    async def handle_webui_health(_request: web.Request) -> web.Response:
        return web.json_response({"status": "healthy", "service": "MaiBot WebUI"})

    async def handle_auth_verify(request: web.Request) -> web.Response:
        body = await request.json()
        token = str(body.get("token", ""))
        received_verify_tokens.append(token)
        if token != active_webui_token["value"]:
            return web.json_response({"valid": False, "message": "Token 无效"})
        resp = web.json_response({"valid": True, "is_first_setup": False})
        encoded = urllib.parse.quote(token, safe="") if not token.isascii() else token
        resp.set_cookie("maibot_session", encoded, path="/", httponly=True, max_age=86400)
        return resp

    async def handle_auth_check(request: web.Request) -> web.Response:
        cookie_val = request.cookies.get("maibot_session", "")
        expected = (
            urllib.parse.quote(active_webui_token["value"], safe="")
            if not active_webui_token["value"].isascii()
            else active_webui_token["value"]
        )
        return web.json_response({"authenticated": cookie_val == expected})

    async def handle_auth_update(request: web.Request) -> web.Response:
        body = await request.json()
        new_token = str(body.get("new_token", ""))
        active_webui_token["value"] = new_token
        resp = web.json_response({"success": True, "message": "Token updated"})
        resp.del_cookie("maibot_session", path="/")
        return resp

    async def handle_auth_regenerate(_request: web.Request) -> web.Response:
        regenerated = "regen-token-999"
        active_webui_token["value"] = regenerated
        resp = web.json_response({"success": True, "token": regenerated})
        resp.del_cookie("maibot_session", path="/")
        return resp

    async def handle_setup_reset(_request: web.Request) -> web.Response:
        temp_token = "临时重置密码-42"
        active_webui_token["value"] = temp_token
        resp = web.json_response({"success": True})
        resp.set_cookie("maibot_session", urllib.parse.quote(temp_token, safe=""), path="/", max_age=3600)
        return resp

    async def handle_system_health(request: web.Request) -> web.Response:
        received_headers.append(dict(request.headers))
        resp = web.json_response({"status": "ok", "cookie": request.cookies.get("maibot_session", "")})
        resp.set_cookie("maibot_session", "should-never-leak", path="/", httponly=True, max_age=3600)
        return resp

    async def handle_ws_echo(request: web.Request) -> web.WebSocketResponse:
        received_headers.append(dict(request.headers))
        ws = web.WebSocketResponse()
        await ws.prepare(request)
        async for msg in ws:
            if msg.type == aiohttp.WSMsgType.TEXT:
                await ws.send_str(f"echo:{msg.data}")
            elif msg.type == aiohttp.WSMsgType.BINARY:
                await ws.send_bytes(b"bin:" + msg.data)
        return ws

    upstream_app = web.Application()
    upstream_app.router.add_get("/api/webui/health", handle_webui_health)
    upstream_app.router.add_post("/api/webui/auth/verify", handle_auth_verify)
    upstream_app.router.add_get("/api/webui/auth/check", handle_auth_check)
    upstream_app.router.add_post("/api/webui/auth/update", handle_auth_update)
    upstream_app.router.add_post("/api/webui/auth/regenerate", handle_auth_regenerate)
    upstream_app.router.add_post("/api/webui/setup/reset", handle_setup_reset)
    upstream_app.router.add_get("/api/v1/system/health", handle_system_health)
    upstream_app.router.add_get("/api/webui/ws", handle_ws_echo)

    upstream_runner = web.AppRunner(upstream_app)
    await upstream_runner.setup()
    upstream_site = web.TCPSite(upstream_runner, "127.0.0.1", 0)
    await upstream_site.start()
    assert isinstance(upstream_site._server, asyncio.Server) and upstream_site._server.sockets
    upstream_port = upstream_site._server.sockets[0].getsockname()[1]

    state_store = BridgeStateStore(tmp_path / "maipanel_bridge.sqlite3")
    crypto_store = BridgeCryptoStore(tmp_path, state_store)
    ring = RedactedLogRing(maxlen=100)
    proxy = BridgeProxyServer(
        crypto_store=crypto_store,
        log_ring=ring,
        upstream_resolver=lambda: UpstreamTarget(base_url=f"http://127.0.0.1:{upstream_port}", source="auto"),
        server_name_provider=lambda: "TestMaiBot",
        runtime_profile_provider=lambda: {
            "peers": ["tcp://relay-2.example.invalid:11010"],
            "tunnel_flags": TunnelFlags().to_dict(),
        },
        session_ttl_hours_provider=lambda: 24,
    )
    proxy_port = await proxy.start(bind_host="127.0.0.1", port=0)
    pairing = await crypto_store.generate_pairing(peers=["tcp://relay-2.example.invalid:11010"])

    ssl_ctx = ssl.create_default_context()
    ssl_ctx.check_hostname = False
    ssl_ctx.verify_mode = ssl.CERT_NONE
    base_url = f"https://127.0.0.1:{proxy_port}"

    client_id = "mp-a1b2c3d4e5f6"
    client_key = ec.generate_private_key(ec.SECP256R1())
    client_pub_spki_b64 = base64.b64encode(
        client_key.public_key().public_bytes(
            encoding=serialization.Encoding.DER,
            format=serialization.PublicFormat.SubjectPublicKeyInfo,
        )
    ).decode("ascii")
    proof_sig = _b64url(client_key.sign(pairing.pair_token_hex.encode("utf-8"), ec.ECDSA(hashes.SHA256())))

    try:
        async with aiohttp.ClientSession(
            connector=aiohttp.TCPConnector(ssl=ssl_ctx),
            cookie_jar=aiohttp.DummyCookieJar(),
        ) as client:
            async with client.post(
                f"{base_url}/_bridge/v1/pair/begin",
                json={
                    "pair_token": pairing.pair_token_hex,
                    "client_id": client_id,
                    "device_model": "V2329A",
                    "device_public_key_spki_b64": client_pub_spki_b64,
                    "proof_sig": proof_sig,
                },
            ) as resp:
                assert resp.status == 200

            async with client.post(
                f"{base_url}/_bridge/v1/pair/complete",
                json={
                    "pair_token": pairing.pair_token_hex,
                    "client_id": client_id,
                    "proof_sig": proof_sig,
                    "webui_token": active_webui_token["value"],
                },
            ) as resp:
                assert resp.status == 200
                assert "Set-Cookie" not in resp.headers
                complete_data = await resp.json()
                sealed_token = complete_data["session_token"]
                assert is_sealed_session_token(sealed_token)
                assert complete_data["session_expires_at"] > time.time()

            # 携带 mpbs1. 访问业务接口：上游收到编码后的原始 Cookie、代理来源头被清洗、原始 Set-Cookie 不流出
            path_q = "/api/v1/system/health"
            headers = _sign_headers(
                client_key,
                client_id,
                "GET",
                path_q,
                extra_headers={
                    "Cookie": f"maibot_session={sealed_token}",
                    "X-Forwarded-For": "1.2.3.4",
                    "X-Real-IP": "5.6.7.8",
                    "Forwarded": "for=9.9.9.9",
                },
            )
            async with client.get(f"{base_url}{path_q}", headers=headers) as resp:
                assert resp.status == 200
                data = await resp.json()
                assert data["cookie"] == urllib.parse.quote(active_webui_token["value"], safe="")
                assert "Set-Cookie" not in resp.headers

            last_upstream_headers = {k.lower(): v for k, v in received_headers[-1].items()}
            assert "x-forwarded-for" not in last_upstream_headers
            assert "x-real-ip" not in last_upstream_headers
            assert "forwarded" not in last_upstream_headers
            assert not any(k.startswith("x-maipanel-") for k in last_upstream_headers)

            # 裸明文 Cookie 被拒绝；auth/check 平稳返回 authenticated: false
            raw_cookie_headers = _sign_headers(
                client_key,
                client_id,
                "GET",
                path_q,
                extra_headers={"Cookie": f"maibot_session={active_webui_token['value']}"},
            )
            async with client.get(f"{base_url}{path_q}", headers=raw_cookie_headers) as resp:
                assert resp.status == 401
                assert (await resp.json())["error_code"] == "BRIDGE_SESSION_INVALID"

            check_bad_headers = _sign_headers(
                client_key,
                client_id,
                "GET",
                "/api/webui/auth/check",
                extra_headers={"Cookie": "maibot_session=mpbs1.invalid"},
            )
            async with client.get(f"{base_url}/api/webui/auth/check", headers=check_bad_headers) as resp:
                assert resp.status == 200
                assert (await resp.json())["authenticated"] is False

            # auth/verify 传旧 mpbs1. 成功换取带正数 Max-Age 的新 mpbs1.
            verify_body = json.dumps({"token": sealed_token}).encode("utf-8")
            verify_headers = _sign_headers(client_key, client_id, "POST", "/api/webui/auth/verify", verify_body)
            async with client.post(
                f"{base_url}/api/webui/auth/verify",
                headers=verify_headers,
                data=verify_body,
            ) as resp:
                assert resp.status == 200
                sc = resp.headers.get("Set-Cookie", "")
                assert "maibot_session=mpbs1." in sc and "Max-Age=" in sc
                assert active_webui_token["value"] not in sc

            # auth/update 签发新 mpbs1.
            update_body = json.dumps({"new_token": "updated-ascii-token"}).encode("utf-8")
            update_headers = _sign_headers(
                client_key,
                client_id,
                "POST",
                "/api/webui/auth/update",
                update_body,
                extra_headers={"Cookie": f"maibot_session={sealed_token}", "Content-Type": "application/json"},
            )
            async with client.post(
                f"{base_url}/api/webui/auth/update",
                headers=update_headers,
                data=update_body,
            ) as resp:
                assert resp.status == 200
                sc_update = resp.headers.get("Set-Cookie", "")
                assert "maibot_session=mpbs1." in sc_update and "updated-ascii-token" not in sc_update
                sealed_token = sc_update.split("maibot_session=", 1)[1].split(";", 1)[0]

            # auth/regenerate 签发新 mpbs1. 且保留 JSON 供一次性展示
            regen_headers = _sign_headers(
                client_key,
                client_id,
                "POST",
                "/api/webui/auth/regenerate",
                extra_headers={"Cookie": f"maibot_session={sealed_token}"},
            )
            async with client.post(f"{base_url}/api/webui/auth/regenerate", headers=regen_headers) as resp:
                assert resp.status == 200
                regen_json = await resp.json()
                assert regen_json["token"] == "regen-token-999"
                sc_regen = resp.headers.get("Set-Cookie", "")
                assert "maibot_session=mpbs1." in sc_regen and "regen-token-999" not in sc_regen
                sealed_token = sc_regen.split("maibot_session=", 1)[1].split(";", 1)[0]

            # setup/reset 重写上游 Set-Cookie 为 mpbs1.
            reset_headers = _sign_headers(
                client_key,
                client_id,
                "POST",
                "/api/webui/setup/reset",
                extra_headers={"Cookie": f"maibot_session={sealed_token}"},
            )
            async with client.post(f"{base_url}/api/webui/setup/reset", headers=reset_headers) as resp:
                assert resp.status == 200
                sc_reset = resp.headers.get("Set-Cookie", "")
                assert "maibot_session=mpbs1." in sc_reset
                sealed_token = sc_reset.split("maibot_session=", 1)[1].split(";", 1)[0]

            # 未带 Cookie 连接 WebSocket 被 401 拒绝
            ws_no_cookie = _sign_headers(client_key, client_id, "GET", "/api/webui/ws")
            async with client.get(f"{base_url}/api/webui/ws", headers=ws_no_cookie) as resp:
                assert resp.status == 401
                assert (await resp.json())["error_code"] == "BRIDGE_SESSION_MISSING"

            # 带有效 mpbs1. 建立 WebSocket，关闭授权并主动断连时客户端立即收到 4001
            ws_headers = _sign_headers(
                client_key,
                client_id,
                "GET",
                "/api/webui/ws",
                extra_headers={"Cookie": f"maibot_session={sealed_token}"},
            )
            async with client.ws_connect(f"{base_url}/api/webui/ws", headers=ws_headers) as ws:
                await ws.send_str("ping")
                assert await ws.receive_str() == "echo:ping"
                assert proxy.active_ws_count(client_id) == 1

                assert await crypto_store.set_device_authorized(client_id, False) is True
                closed_num = await proxy.disconnect_devices([client_id], code=4001, reason="device_revoked")
                assert closed_num == 1
                close_msg = await asyncio.wait_for(ws.receive(), timeout=2.0)
                assert close_msg.type in {aiohttp.WSMsgType.CLOSE, aiohttp.WSMsgType.CLOSED}
                assert ws.close_code == 4001

            # 重开授权后，因关闭授权时已递增 session_version，旧 mpbs1. 仍不可复用
            assert await crypto_store.set_device_authorized(client_id, True) is True
            old_token_headers = _sign_headers(
                client_key,
                client_id,
                "GET",
                path_q,
                extra_headers={"Cookie": f"maibot_session={sealed_token}"},
            )
            async with client.get(f"{base_url}{path_q}", headers=old_token_headers) as resp:
                assert resp.status == 401
                assert (await resp.json())["error_code"] == "BRIDGE_SESSION_INVALID"

            # 日志脱敏检查
            ring.add("INFO", f'leak test {sealed_token} "webui_token": "abc" "session_token": "xyz"')
            last_msg = ring.query("INFO")[-1]["message"]
            assert sealed_token not in last_msg and "abc" not in last_msg and "xyz" not in last_msg
    finally:
        await proxy.stop()
        await state_store.close()
        await upstream_runner.cleanup()


@pytest.mark.asyncio
async def test_gateway_identity_check_and_auth_rate_limit_isolation(tmp_path: Path) -> None:
    upstream_verify_calls = 0
    upstream_service_name = {"value": "NotMaiBot"}

    async def handle_health(_request: web.Request) -> web.Response:
        return web.json_response({"service": upstream_service_name["value"]})

    async def handle_verify(_request: web.Request) -> web.Response:
        nonlocal upstream_verify_calls
        upstream_verify_calls += 1
        return web.json_response({"valid": False, "message": "wrong"})

    upstream_app = web.Application()
    upstream_app.router.add_get("/api/webui/health", handle_health)
    upstream_app.router.add_post("/api/webui/auth/verify", handle_verify)
    upstream_runner = web.AppRunner(upstream_app)
    await upstream_runner.setup()
    upstream_site = web.TCPSite(upstream_runner, "127.0.0.1", 0)
    await upstream_site.start()
    assert isinstance(upstream_site._server, asyncio.Server) and upstream_site._server.sockets
    upstream_port = upstream_site._server.sockets[0].getsockname()[1]

    state_store = BridgeStateStore(tmp_path / "state.sqlite3")
    crypto_store = BridgeCryptoStore(tmp_path, state_store)
    proxy = BridgeProxyServer(
        crypto_store=crypto_store,
        log_ring=RedactedLogRing(maxlen=50),
        upstream_resolver=lambda: UpstreamTarget(base_url=f"http://127.0.0.1:{upstream_port}", source="auto"),
        server_name_provider=lambda: "TestMaiBot",
    )
    proxy_port = await proxy.start(bind_host="127.0.0.1", port=0)
    base_url = f"https://127.0.0.1:{proxy_port}"
    ssl_ctx = ssl.create_default_context()
    ssl_ctx.check_hostname = False
    ssl_ctx.verify_mode = ssl.CERT_NONE

    client_id = "mp-rate-limit-1"
    client_key = ec.generate_private_key(ec.SECP256R1())
    client_pub_spki_b64 = base64.b64encode(
        client_key.public_key().public_bytes(
            encoding=serialization.Encoding.DER,
            format=serialization.PublicFormat.SubjectPublicKeyInfo,
        )
    ).decode("ascii")

    try:
        async with aiohttp.ClientSession(connector=aiohttp.TCPConnector(ssl=ssl_ctx)) as client:
            pairing = await crypto_store.generate_pairing(peers=["tcp://relay.example.invalid:11010"])
            proof_sig = _b64url(client_key.sign(pairing.pair_token_hex.encode("utf-8"), ec.ECDSA(hashes.SHA256())))
            async with client.post(
                f"{base_url}/_bridge/v1/pair/begin",
                json={
                    "pair_token": pairing.pair_token_hex,
                    "client_id": client_id,
                    "device_model": "Pixel",
                    "device_public_key_spki_b64": client_pub_spki_b64,
                    "proof_sig": proof_sig,
                },
            ) as resp:
                assert resp.status == 200

            # 上游健康检查身份不符时拒绝核验
            async with client.post(
                f"{base_url}/_bridge/v1/pair/complete",
                json={
                    "pair_token": pairing.pair_token_hex,
                    "client_id": client_id,
                    "proof_sig": proof_sig,
                    "webui_token": "bad",
                },
            ) as resp:
                assert resp.status == 502
                assert (await resp.json())["error_code"] == "BRIDGE_UPSTREAM_IDENTITY_MISMATCH"
            assert upstream_verify_calls == 0

            # 修正上游身份后，连续 3 次错误触发 BRIDGE_PAIR_LOCKED 并作废配对码
            upstream_service_name["value"] = "MaiBot WebUI"
            for idx in range(2):
                async with client.post(
                    f"{base_url}/_bridge/v1/pair/complete",
                    json={
                        "pair_token": pairing.pair_token_hex,
                        "client_id": client_id,
                        "proof_sig": proof_sig,
                        "webui_token": f"bad-{idx}",
                    },
                ) as resp:
                    assert resp.status == 401
            async with client.post(
                f"{base_url}/_bridge/v1/pair/complete",
                json={
                    "pair_token": pairing.pair_token_hex,
                    "client_id": client_id,
                    "proof_sig": proof_sig,
                    "webui_token": "bad-3",
                },
            ) as resp:
                assert resp.status == 403
                assert (await resp.json())["error_code"] == "BRIDGE_PAIR_LOCKED"
            assert crypto_store.current_pairing() is None
            assert upstream_verify_calls == 3

            # 第 4 次新配对在窗口内被网关熔断直接返回 429，不继续消耗上游本机 127.0.0.1 失败额度
            pairing2 = await crypto_store.generate_pairing(peers=["tcp://relay.example.invalid:11010"])
            proof2 = _b64url(client_key.sign(pairing2.pair_token_hex.encode("utf-8"), ec.ECDSA(hashes.SHA256())))
            async with client.post(
                f"{base_url}/_bridge/v1/pair/begin",
                json={
                    "pair_token": pairing2.pair_token_hex,
                    "client_id": client_id,
                    "device_model": "Pixel",
                    "device_public_key_spki_b64": client_pub_spki_b64,
                    "proof_sig": proof2,
                },
            ) as resp:
                assert resp.status == 200
            async with client.post(
                f"{base_url}/_bridge/v1/pair/complete",
                json={
                    "pair_token": pairing2.pair_token_hex,
                    "client_id": client_id,
                    "proof_sig": proof2,
                    "webui_token": "bad-4",
                },
            ) as resp:
                assert resp.status == 429
                assert int(resp.headers["Retry-After"]) >= 1
            assert upstream_verify_calls == 3
    finally:
        await proxy.stop()
        await state_store.close()
        await upstream_runner.cleanup()


@pytest.mark.asyncio
async def test_plugin_api_returns_structured_validation_errors(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    data_dir = tmp_path / "data"
    runtime_dir = tmp_path / "runtime"
    plugin = create_plugin()
    monkeypatch.setattr(plugin, "_resolve_runtime_paths", lambda: (data_dir, runtime_dir))
    try:
        missing_res = await plugin.api_bridge_start()
        assert missing_res["ok"] is False
        assert "缺失" in str(missing_res["error"])

        await plugin._ensure_initialized()
        assert plugin._binary_manager is not None
        assert plugin._state_store is not None

        archive = tmp_path / plugin._binary_manager.asset_name
        with zipfile.ZipFile(archive, "w") as zf:
            zf.writestr(f"pkg/{plugin._binary_manager.binary_path.name}", b"CORE")
            zf.writestr(f"pkg/{plugin._binary_manager.cli_path.name}", b"CLI")
            zf.writestr("pkg/Packet.dll", b"PACKET")
            zf.writestr("pkg/wintun.dll", b"WINTUN")
        plugin._binary_manager = EasyTierBinaryManager(
            data_dir,
            runtime_dir,
            log_cb=plugin._log_ring.add,
            state_store=plugin._state_store,
            official_sha256sums={plugin._binary_manager.asset_name: sha256_file(archive)},
        )

        import_res = await plugin.api_bridge_import_core(str(archive))
        assert import_res.get("installed") is True

        no_peer_start = await plugin.api_bridge_start()
        assert no_peer_start == {
            "ok": False,
            "error": "尚未配置任何可用节点，请先前往「节点管理」选择公共节点或添加自定义节点",
        }

        no_peer_pair = await plugin.api_bridge_generate_pairing()
        assert no_peer_pair == {
            "ok": False,
            "error": "尚未配置任何可用节点，请先前往「节点管理」配置至少一个节点",
        }

        invalid_port = await plugin.api_bridge_save_settings(proxy_port=99999)
        assert invalid_port["ok"] is False
        assert invalid_port["error"]

        invalid_upstream = await plugin.api_bridge_save_settings(upstream_url="http://192.168.1.10:8001")
        assert invalid_upstream["ok"] is False
        assert "回环" in str(invalid_upstream["error"])
    finally:
        await plugin.on_unload()


@pytest.mark.asyncio
async def test_gateway_client_telemetry_endpoint_auth_and_ttl(tmp_path: Path) -> None:
    state_store = BridgeStateStore(tmp_path / "telemetry_gw.sqlite3")
    crypto_store = BridgeCryptoStore(tmp_path, state_store)
    log_ring = RedactedLogRing()
    sample_topology: TopologyGraphDict = {
        "available": True,
        "host_node_id": "peer:1001",
        "nodes": [
            {
                "id": "peer:1001",
                "role": "host",
                "peer_id": 1001,
                "label": "HostPC",
                "hostname": "HostPC",
                "device_id": None,
                "ipv4": "10.168.126.1",
                "version": "2.7.1",
                "udp_nat_type": "FullCone",
                "tcp_nat_type": "FullCone",
                "status": "online",
                "is_public_server": False,
                "avoid_relay_data": False,
                "active_ws_count": 1,
                "telemetry_source": "host_cli",
            }
        ],
        "edges": [],
        "routes": [],
        "client_report_count": 1,
        "collected_at": 1700000000.0,
    }

    async def _fake_topology_provider() -> TopologyGraphDict | None:
        return sample_topology

    proxy = BridgeProxyServer(
        crypto_store=crypto_store,
        log_ring=log_ring,
        upstream_resolver=lambda: UpstreamTarget(base_url="http://127.0.0.1:8001", source="auto"),
        server_name_provider=lambda: "MaiBot-Test",
        topology_provider=_fake_topology_provider,
    )
    await crypto_store.initialize()
    port = await proxy.start(bind_host="127.0.0.1", port=0)
    base_url = f"https://127.0.0.1:{port}"

    ssl_ctx = ssl.create_default_context()
    ssl_ctx.check_hostname = False
    ssl_ctx.verify_mode = ssl.CERT_NONE

    device_key = ec.generate_private_key(ec.SECP256R1())
    pub_spki_b64 = base64.b64encode(
        device_key.public_key().public_bytes(
            serialization.Encoding.DER,
            serialization.PublicFormat.SubjectPublicKeyInfo,
        )
    ).decode("ascii")

    try:
        # 走正规状态存储写入已授权设备
        from plugin.storage.models import AuthorizedDeviceRecord

        await state_store.upsert_device(
            AuthorizedDeviceRecord(
                device_id="mp-dev-tel-1",
                device_name="Pixel 9",
                public_key_spki_b64=pub_spki_b64,
                created_at=1000.0,
                last_seen_at=1000.0,
                revoked=False,
            )
        )
        # 刷新 crypto_store 内存设备表
        crypto_store._initialized = False
        await crypto_store.initialize()

        payload_bytes = json.dumps(
            {
                "local_peer_id": 4001,
                "local_virtual_ipv4": "10.168.126.9",
                "local_udp_nat_type": "Symmetric",
                "local_tcp_nat_type": "Symmetric",
                "route_mode": "relay",
                "host_next_hop_peer_id": 2001,
                "direct_links": [
                    {
                        "remote_peer_id": 2001,
                        "remote_hostname": "PublicServer_hz",
                        "remote_ipv4": "",
                        "is_public_server": True,
                        "tunnel_protos": ["wss"],
                        "latency_ms": 22.0,
                        "loss_rate": 0.01,
                        "rx_bytes": 1200,
                        "tx_bytes": 3400,
                        "fec_active": True,
                    }
                ],
            }
        ).encode("utf-8")

        async with aiohttp.ClientSession(connector=aiohttp.TCPConnector(ssl=ssl_ctx)) as client:
            # 未签名请求被拒绝
            async with client.post(f"{base_url}/_bridge/v1/telemetry", data=payload_bytes) as resp:
                assert resp.status == 403

            # 正常签名请求入缓存
            headers = _sign_headers(
                device_key,
                "mp-dev-tel-1",
                "POST",
                "/_bridge/v1/telemetry",
                body_bytes=payload_bytes,
                extra_headers={"Content-Type": "application/json"},
            )
            async with client.post(f"{base_url}/_bridge/v1/telemetry", data=payload_bytes, headers=headers) as resp:
                assert resp.status == 200
                body = await resp.json()
                assert body["ok"] is True
                assert body["topology"]["available"] is True
                assert body["topology"]["host_node_id"] == "peer:1001"

            snapshot = proxy.snapshot_client_telemetry()
            assert "mp-dev-tel-1" in snapshot
            assert snapshot["mp-dev-tel-1"]["local_peer_id"] == 4001
            assert snapshot["mp-dev-tel-1"]["direct_links"][0]["tunnel_protos"] == ["wss"]

            # 超过 TTL 后自动过期清除
            expired_snapshot = proxy.snapshot_client_telemetry(now=time.time() + 120.0)
            assert expired_snapshot == {}
    finally:
        await proxy.stop()
        await state_store.close()
