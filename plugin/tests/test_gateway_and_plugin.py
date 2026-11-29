"""上游探测、两阶段配对网关、HTTPS/WSS 端到端反代与插件主类 API 测试。"""

import asyncio
import base64
import hashlib
import json
import os
import secrets
import ssl
import time
from pathlib import Path

import aiohttp
import pytest
from aiohttp import web
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec

from plugin.core.config import TunnelFlags
from plugin.core.logging import RedactedLogRing
from plugin.gateway import BridgeProxyServer, UpstreamTarget, resolve_webui_upstream
from plugin.main import create_plugin
from plugin.security import BridgeCryptoStore
from plugin.storage import BridgeStateStore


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
) -> dict[str, str]:
    ts = str(int(time.time()) if timestamp is None else timestamp)
    nc = secrets.token_hex(16) if nonce is None else nonce
    body_hash = hashlib.sha256(body_bytes).hexdigest()
    canonical = f"{method.upper()}\n{path_and_query}\n{ts}\n{nc}\n{body_hash}".encode()
    sig = private_key.sign(canonical, ec.ECDSA(hashes.SHA256()))
    return {
        "X-MaiPanel-Device-Id": device_id,
        "X-MaiPanel-Timestamp": ts,
        "X-MaiPanel-Nonce": nc,
        "X-MaiPanel-Signature": _b64url(sig),
    }


def test_upstream_resolution() -> None:
    u1 = resolve_webui_upstream("0.0.0.0", 8002, env={})
    assert u1.base_url == "http://127.0.0.1:8002" and u1.loopback_allowed
    u2 = resolve_webui_upstream("127.0.0.1", 8001, allowed_ips=["192.168.1.0/24"], env={})
    assert not u2.loopback_allowed and "127.0.0.1" in u2.warning
    u3 = resolve_webui_upstream("127.0.0.1", 8001, env={"HTTP_HOST": "::1"})
    assert u3.base_url == "http://[::1]:8001"
    u4 = resolve_webui_upstream("127.0.0.1", 8001, upstream_override="http://127.0.0.1:9999/", env={})
    assert u4.base_url == "http://127.0.0.1:9999" and u4.source == "override"


@pytest.mark.asyncio
async def test_proxy_e2e_two_stage_pairing_profile_http_ws_and_auth_toggle(tmp_path: Path) -> None:
    received_headers: list[dict[str, str]] = []

    async def handle_auth_verify(request: web.Request) -> web.Response:
        body = await request.json()
        token = body.get("token", "")
        if token == "rate-limited":
            return web.json_response({"detail": "too many"}, status=429, headers={"Retry-After": "42"})
        if token != "valid-webui-token":
            return web.json_response({"valid": False, "message": "Token 无效"})
        resp = web.json_response({"valid": True, "is_first_setup": False})
        resp.set_cookie("maibot_session", "mock_session_cookie", path="/", httponly=True)
        return resp

    async def handle_health(request: web.Request) -> web.Response:
        received_headers.append(dict(request.headers))
        resp = web.json_response({"status": "ok", "probe": request.query.get("probe")})
        resp.set_cookie("maibot_session", "mock_cookie_1", path="/", httponly=True)
        return resp

    async def handle_ws_echo(request: web.Request) -> web.WebSocketResponse:
        ws = web.WebSocketResponse()
        await ws.prepare(request)
        async for msg in ws:
            if msg.type == aiohttp.WSMsgType.TEXT:
                await ws.send_str(f"echo:{msg.data}")
            elif msg.type == aiohttp.WSMsgType.BINARY:
                await ws.send_bytes(b"bin:" + msg.data)
        return ws

    upstream_app = web.Application()
    upstream_app.router.add_post("/api/webui/auth/verify", handle_auth_verify)
    upstream_app.router.add_get("/api/v1/system/health", handle_health)
    upstream_app.router.add_get("/api/v1/ws/echo", handle_ws_echo)
    upstream_runner = web.AppRunner(upstream_app)
    await upstream_runner.setup()
    upstream_site = web.TCPSite(upstream_runner, "127.0.0.1", 0)
    await upstream_site.start()
    assert isinstance(upstream_site._server, asyncio.Server) and upstream_site._server.sockets
    upstream_port = upstream_site._server.sockets[0].getsockname()[1]

    state_store = BridgeStateStore(tmp_path / "maipanel_bridge.sqlite3")
    crypto_store = BridgeCryptoStore(tmp_path, state_store)
    ring = RedactedLogRing(maxlen=50)
    host_flags = TunnelFlags(enable_kcp_proxy=True, enable_udp_fec=True, data_compress_algo="Zstd")
    proxy = BridgeProxyServer(
        crypto_store=crypto_store,
        log_ring=ring,
        upstream_resolver=lambda: UpstreamTarget(base_url=f"http://127.0.0.1:{upstream_port}", source="auto"),
        server_name_provider=lambda: "TestMaiBot",
        runtime_profile_provider=lambda: {
            "peers": ["tcp://relay-2.example.invalid:11010"],
            "tunnel_flags": host_flags.to_dict(),
        },
    )
    proxy_port = await proxy.start(bind_host="127.0.0.1", port=0)
    pairing = await crypto_store.generate_pairing(
        peers=["tcp://relay-2.example.invalid:11010"],
        tunnel_flags=host_flags,
    )
    assert crypto_store.network_name.startswith("maipanel-")
    assert pairing.ttl_seconds == 120.0
    initial_expires_at = pairing.expires_at

    ssl_ctx = ssl.create_default_context()
    ssl_ctx.check_hostname = False
    ssl_ctx.verify_mode = ssl.CERT_NONE

    client_id = "mp-a1b2c3d4e5f6"
    client_key = ec.generate_private_key(ec.SECP256R1())
    client_pub_spki_b64 = base64.b64encode(
        client_key.public_key().public_bytes(
            encoding=serialization.Encoding.DER,
            format=serialization.PublicFormat.SubjectPublicKeyInfo,
        )
    ).decode("ascii")
    proof_sig = _b64url(client_key.sign(pairing.pair_token_hex.encode("utf-8"), ec.ECDSA(hashes.SHA256())))
    base_url = f"https://127.0.0.1:{proxy_port}"

    try:
        reader, writer = await asyncio.open_connection("127.0.0.1", proxy_port, ssl=ssl_ctx)
        peer_der = writer.get_extra_info("ssl_object").getpeercert(binary_form=True)
        writer.close()
        await writer.wait_closed()
        assert hashlib.sha256(peer_der).hexdigest() == crypto_store.cert_fingerprint_hex

        async with aiohttp.ClientSession(connector=aiohttp.TCPConnector(ssl=ssl_ctx)) as client:
            begin_body = {
                "pair_token": pairing.pair_token_hex,
                "client_id": client_id,
                "device_model": "V2329A",
                "device_public_key_spki_b64": client_pub_spki_b64,
                "proof_sig": proof_sig,
            }
            async with client.post(f"{base_url}/_bridge/v1/pair/begin", json=begin_body) as resp:
                assert resp.status == 200
                data = await resp.json()
                assert data["device_id"] == client_id
                assert data["server_name"] == "TestMaiBot"
                assert data["peers"] == ["tcp://relay-2.example.invalid:11010"]
                assert data["tunnel_flags"]["enable_kcp_proxy"] is True
                assert data["tunnel_flags"]["enable_udp_fec"] is True
                assert data["tunnel_flags"]["data_compress_algo"] == "Zstd"
                assert data["expires_at"] > initial_expires_at

            # 阶段 1 完成后尚未正式入库设备，会话进入 awaiting_login
            assert crypto_store.list_devices() == []
            active_session = crypto_store.current_pairing()
            assert active_session is not None and active_session.stage == "awaiting_login"

            # 阶段 2 令牌错误时不入库且不消耗会话
            wrong_body = {
                "pair_token": pairing.pair_token_hex,
                "client_id": client_id,
                "proof_sig": proof_sig,
                "webui_token": "wrong-token",
            }
            async with client.post(f"{base_url}/_bridge/v1/pair/complete", json=wrong_body) as resp:
                assert resp.status == 401
            assert crypto_store.list_devices() == []
            assert crypto_store.current_pairing() is not None

            # 阶段 2 命中限流时透传 429 与 Retry-After
            rate_body = {**wrong_body, "webui_token": "rate-limited"}
            async with client.post(f"{base_url}/_bridge/v1/pair/complete", json=rate_body) as resp:
                assert resp.status == 429
                assert resp.headers.get("Retry-After") == "42"
            assert crypto_store.list_devices() == []

            # 阶段 2 正确令牌登录成功后正式入库设备并透传 Cookie
            ok_body = {**wrong_body, "webui_token": "valid-webui-token"}
            async with client.post(f"{base_url}/_bridge/v1/pair/complete", json=ok_body) as resp:
                assert resp.status == 200
                complete_data = await resp.json()
                assert complete_data["device_id"] == client_id
                assert complete_data["device_name"] == "V2329A"
                assert "maibot_session=mock_session_cookie" in resp.headers.get("Set-Cookie", "")
            assert crypto_store.current_pairing() is None
            assert len(crypto_store.list_devices()) == 1
            assert crypto_store.last_paired_event is not None
            assert crypto_store.last_paired_event["device_id"] == client_id

            # 日志中严禁出现明文 WebUI 令牌
            all_logs = "\n".join(entry["message"] for entry in ring.query("ALL", limit=100))
            assert "valid-webui-token" not in all_logs
            assert "wrong-token" not in all_logs

            # 已消耗的配对码再次提交被拒
            async with client.post(f"{base_url}/_bridge/v1/pair/begin", json=begin_body) as resp:
                assert resp.status == 403
                assert (await resp.json())["error_code"] == "BRIDGE_PAIR_EXPIRED"

            # 插件端重命名该设备，随后同一 client_id 再次配对时保留自定义名称
            renamed = await crypto_store.rename_device(client_id, "我的测试机")
            assert renamed is not None and renamed["device_name"] == "我的测试机"

            pairing_cancel = await crypto_store.generate_pairing(peers=["tcp://relay-2.example.invalid:11010"])
            async with client.post(
                f"{base_url}/_bridge/v1/pair/cancel",
                json={"pair_token": pairing_cancel.pair_token_hex},
            ) as resp:
                assert resp.status == 200
                assert (await resp.json())["cancelled"] is True
            assert crypto_store.current_pairing() is None

            pairing2 = await crypto_store.generate_pairing(peers=["tcp://relay-2.example.invalid:11010"])
            proof2 = _b64url(client_key.sign(pairing2.pair_token_hex.encode("utf-8"), ec.ECDSA(hashes.SHA256())))
            async with client.post(
                f"{base_url}/_bridge/v1/pair/begin",
                json={
                    "pair_token": pairing2.pair_token_hex,
                    "client_id": client_id,
                    "device_model": "V2329A",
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
                    "webui_token": "valid-webui-token",
                },
            ) as resp:
                assert resp.status == 200
                assert (await resp.json())["device_name"] == "我的测试机"

            device_id = client_id
            profile_headers = _sign_headers(client_key, device_id, "GET", "/_bridge/v1/profile")
            async with client.get(f"{base_url}/_bridge/v1/profile", headers=profile_headers) as resp:
                assert resp.status == 200
                prof = await resp.json()
                assert prof["peers"] == ["tcp://relay-2.example.invalid:11010"]
                assert prof["tunnel_flags"]["enable_kcp_proxy"] is True

            path_q = "/api/v1/system/health?probe=1"
            fixed_nonce = secrets.token_hex(16)
            headers = _sign_headers(client_key, device_id, "GET", path_q, nonce=fixed_nonce)
            async with client.get(f"{base_url}{path_q}", headers=headers) as resp:
                assert resp.status == 200
                assert "maibot_session=mock_cookie_1" in resp.headers.get("Set-Cookie", "")
            assert not any(k.lower().startswith("x-maipanel-") for k in received_headers[-1])

            async with client.get(f"{base_url}{path_q}", headers=headers) as resp:
                assert resp.status == 403
                assert (await resp.json())["error_code"] == "BRIDGE_REPLAY_DETECTED"

            stale_headers = _sign_headers(client_key, device_id, "GET", path_q, timestamp=int(time.time()) - 300)
            async with client.get(f"{base_url}{path_q}", headers=stale_headers) as resp:
                assert resp.status == 403
                assert (await resp.json())["error_code"] == "BRIDGE_TIMESTAMP_EXPIRED"

            ws_headers = _sign_headers(client_key, device_id, "GET", "/api/v1/ws/echo")
            async with client.ws_connect(f"{base_url}/api/v1/ws/echo", headers=ws_headers) as ws:
                await ws.send_str("hello")
                assert await ws.receive_str() == "echo:hello"
                await ws.send_bytes(b"\x01\x02")
                assert await ws.receive_bytes() == b"bin:\x01\x02"

            # 授权开关关闭 -> 拒绝，重新开启 -> 立即恢复通过
            assert await crypto_store.set_device_authorized(device_id, False) is True
            revoked_headers = _sign_headers(client_key, device_id, "GET", path_q)
            async with client.get(f"{base_url}{path_q}", headers=revoked_headers) as resp:
                assert resp.status == 403
                assert (await resp.json())["error_code"] == "BRIDGE_DEVICE_REVOKED"

            assert await crypto_store.set_device_authorized(device_id, True) is True
            restored_headers = _sign_headers(client_key, device_id, "GET", path_q)
            async with client.get(f"{base_url}{path_q}", headers=restored_headers) as resp:
                assert resp.status == 200

            assert await crypto_store.set_device_authorized(device_id, False) is True
    finally:
        await proxy.stop()
        await state_store.close()
        await upstream_runner.cleanup()
        recheck = BridgeStateStore(tmp_path / "maipanel_bridge.sqlite3")
        try:
            saved_devices = await recheck.list_devices()
            assert len(saved_devices) == 1 and saved_devices[0].revoked is True
        finally:
            await recheck.close()
            json_leftover = tmp_path / "bridge_state.json"
            assert not json_leftover.exists()
            manifest_path = Path(__file__).resolve().parent.parent.parent / "_manifest.json"
            assert json.loads(manifest_path.read_text(encoding="utf-8"))["id"] == "chinokou.maipanel-bridge"


@pytest.mark.asyncio
async def test_plugin_api_returns_structured_validation_errors(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    data_dir = tmp_path / "data"
    runtime_dir = tmp_path / "runtime"
    plugin = create_plugin()
    monkeypatch.setattr(plugin, "_resolve_runtime_paths", lambda: (data_dir, runtime_dir))
    try:
        missing_res = await plugin.api_bridge_start()
        assert missing_res["ok"] is False
        assert "核心" in str(missing_res["error"])

        await plugin._ensure_initialized()
        assert plugin._binary_manager is not None
        local_dir = tmp_path / "easytier_unpacked"
        local_dir.mkdir()
        (local_dir / plugin._binary_manager.binary_path.name).write_bytes(b"CORE")
        (local_dir / plugin._binary_manager.cli_path.name).write_bytes(b"CLI")
        if os.name == "nt":
            (local_dir / "Packet.dll").write_bytes(b"PACKET")
            (local_dir / "wintun.dll").write_bytes(b"WINTUN")

        import_res = await plugin.api_bridge_import_core(str(local_dir))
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
    finally:
        await plugin.on_unload()
