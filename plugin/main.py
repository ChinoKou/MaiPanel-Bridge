"""MaiPanel 远程隧道桥 MaiBot 插件主类与组件注册。"""

import asyncio
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import ClassVar

from maibot_sdk import API, ConfigWidget, ConfigWidgetState, MaiBotPlugin
from pydantic import ValidationError

from .core.config import BridgeSettings, MaiPanelBridgeConfig, TunnelFlags
from .core.logging import RedactedLogRing
from .core.peer_uri import extract_peer_protocol, normalize_peer_list, strip_peer_protocol
from .core.schemas import (
    ApiErrorDict,
    BinaryStatusDict,
    BridgeOverviewDict,
    CustomPeerEntryDict,
    DeviceSummaryDict,
    LogEntryDict,
    NodesListResponseDict,
    PairingPayloadDict,
    PeersSavedDict,
    RuntimeBridgeProfileDict,
    SettingsSavedDict,
    StatusTone,
    TopologyGraphDict,
    TunnelTelemetryDict,
)
from .gateway.proxy_server import BridgeProxyServer, probe_upstream_identity
from .gateway.upstream import UpstreamTarget, resolve_webui_upstream
from .security.store import BridgeCryptoStore
from .storage.store import BridgeStateStore
from .tunnel.binary_manager import EasyTierBinaryManager
from .tunnel.node_directory import EasyTierNodeDirectory
from .tunnel.runner import EasyTierTunnelProcess


class MaiPanelBridgePlugin(MaiBotPlugin):
    """MaiPanel 远程隧道桥插件。"""

    config_model = MaiPanelBridgeConfig

    config_widgets: ClassVar[list[ConfigWidget]] = [
        ConfigWidget(id="bridge_status", kind="status", label="远程隧道桥状态"),
    ]

    def __init__(self) -> None:
        super().__init__()
        self._log_ring = RedactedLogRing(maxlen=500)
        self._state_store: BridgeStateStore | None = None
        self._crypto_store: BridgeCryptoStore | None = None
        self._binary_manager: EasyTierBinaryManager | None = None
        self._node_directory = EasyTierNodeDirectory()
        self._tunnel: EasyTierTunnelProcess | None = None
        self._proxy: BridgeProxyServer | None = None
        self._cached_upstream = UpstreamTarget(base_url="http://127.0.0.1:8001", source="auto")
        self._cached_bot_name = "MaiBot"
        self._settings = BridgeSettings()
        self._selected_peers: list[str] = []
        self._custom_peers: list[str] = []
        self._state_loaded = False
        self._lifecycle_lock = asyncio.Lock()

    def _resolve_runtime_paths(self) -> tuple[Path, Path]:
        if self._ctx is None:
            raise RuntimeError("插件运行时上下文尚未初始化")
        return self.ctx.paths.data_dir, self.ctx.paths.runtime_dir

    def _runtime_profile_snapshot(self) -> RuntimeBridgeProfileDict:
        return {
            "peers": self._effective_peers(),
            "tunnel_flags": self._settings.tunnel_flags.to_dict(),
        }

    async def _ensure_initialized(self) -> None:
        if self._state_store is None:
            data_dir, runtime_dir = self._resolve_runtime_paths()
            self._state_store = BridgeStateStore(data_dir / "maipanel_bridge.sqlite3")
            self._crypto_store = BridgeCryptoStore(data_dir, self._state_store)
            self._binary_manager = EasyTierBinaryManager(
                data_dir,
                runtime_dir,
                log_cb=self._log_ring.add,
                state_store=self._state_store,
            )
            self._tunnel = EasyTierTunnelProcess(runtime_dir, self._log_ring)
            self._proxy = BridgeProxyServer(
                crypto_store=self._crypto_store,
                log_ring=self._log_ring,
                upstream_resolver=lambda: self._cached_upstream,
                server_name_provider=lambda: self._cached_bot_name,
                runtime_profile_provider=self._runtime_profile_snapshot,
                session_ttl_hours_provider=lambda: self._settings.session_ttl_hours,
                topology_provider=self._snapshot_bridge_topology,
            )
        assert self._crypto_store is not None
        assert self._state_store is not None
        await self._crypto_store.initialize()
        if not self._state_loaded:
            self._settings = await self._state_store.load_settings()
            saved = await self._state_store.load_peer_selection()
            if saved is not None:
                self._selected_peers = list(saved.selected_peers)
                self._custom_peers = list(saved.custom_peers)
            else:
                self._selected_peers = []
                self._custom_peers = []
            await self._node_directory.initialize(
                self._state_store,
                poll_enabled=self._settings.nodes_poll_enabled,
                poll_interval_minutes=self._settings.nodes_poll_interval_minutes,
                api_url=self._settings.nodes_api_url,
            )
            self._state_loaded = True

    def _effective_peers(self) -> list[str]:
        return normalize_peer_list([*self._selected_peers, *self._custom_peers], limit=16)

    async def _collect_bridge_telemetry(
        self,
        *,
        devices: list[DeviceSummaryDict] | None = None,
    ) -> TunnelTelemetryDict:
        assert self._crypto_store is not None
        assert self._binary_manager is not None
        assert self._tunnel is not None
        resolved_devices = devices if devices is not None else self._crypto_store.list_devices()
        active_ws_counts = self._proxy.active_ws_counts_by_device() if self._proxy is not None else {}
        client_reports = self._proxy.snapshot_client_telemetry() if self._proxy is not None else {}
        return await self._tunnel.collect_telemetry(
            self._binary_manager.cli_path,
            cli_verifier=self._binary_manager.verify_cli_integrity,
            devices=resolved_devices,
            active_ws_counts=active_ws_counts,
            client_reports=client_reports,
        )

    async def _snapshot_bridge_topology(self) -> TopologyGraphDict | None:
        if self._tunnel is None or self._tunnel.state != "running":
            return None
        telemetry = await self._collect_bridge_telemetry()
        return telemetry["topology"]

    async def _refresh_host_context(self) -> UpstreamTarget:
        http_host: object = None
        http_port: object = None
        allowed_ips: object = None
        if self._ctx is not None:
            try:
                http_host = await self.ctx.config.get("http.host", None)
                http_port = await self.ctx.config.get("http.port", None)
                allowed_ips = await self.ctx.config.get("webui.allowed_ips", None)
                nickname = await self.ctx.config.get("bot.nickname", None)
                if isinstance(nickname, str) and nickname.strip():
                    self._cached_bot_name = nickname.strip()
            except Exception as exc:
                self._log_ring.add("WARN", f"读取宿主 WebUI 配置失败，使用默认上游：{exc}")
        self._cached_upstream = resolve_webui_upstream(
            http_host=http_host,
            http_port=http_port,
            allowed_ips=allowed_ips,
            upstream_override=self._settings.upstream_url,
        )
        return self._cached_upstream

    async def on_load(self) -> None:
        await self._ensure_initialized()
        await self._refresh_host_context()
        self._node_directory.start_polling()
        self._log_ring.add("INFO", f"MaiPanel 远程隧道桥已加载，目标上游：{self._cached_upstream.base_url}")
        if (
            self._settings.service_enabled
            and self._binary_manager is not None
            and self._binary_manager.is_installed()
            and self._effective_peers()
        ):
            try:
                await self._start_bridge()
            except Exception as exc:
                self._log_ring.add("ERROR", f"自动恢复远程隧道桥失败：{exc}")

    async def on_unload(self) -> None:
        await self._node_directory.stop_polling()
        await self._stop_bridge()
        if self._tunnel is not None:
            self._tunnel.close_guard()
        if self._state_store is not None:
            await self._state_store.close()
            self._state_store = None
            self._crypto_store = None
            self._state_loaded = False

    async def on_config_update(self, scope: str, config_data: dict[str, object], version: str) -> None:
        del scope, config_data, version
        await self._ensure_initialized()
        await self._refresh_host_context()

    async def _start_bridge(self) -> None:
        await self._ensure_initialized()
        assert self._crypto_store is not None
        assert self._binary_manager is not None
        assert self._tunnel is not None
        assert self._proxy is not None

        async with self._lifecycle_lock:
            await self._binary_manager.verify_installed_integrity()
            peers = self._effective_peers()
            if not peers:
                raise ValueError("尚未配置任何可用节点，请先前往「节点管理」选择公共节点或添加自定义节点")
            await self._refresh_host_context()
            cfg = self._settings
            await self._proxy.start(
                bind_host="127.0.0.1",
                port=cfg.proxy_port,
                overlay_ipv4=cfg.overlay_ipv4,
                sni_host=cfg.sni_host,
            )
            try:
                await self._tunnel.start(
                    binary_path=self._binary_manager.binary_path,
                    network_name=self._crypto_store.network_name,
                    network_secret=self._crypto_store.network_secret,
                    peers=peers,
                    overlay_ipv4=cfg.overlay_ipv4,
                    proxy_port=cfg.proxy_port,
                    tunnel_flags=cfg.tunnel_flags,
                )
            except Exception:
                await self._proxy.stop()
                raise

    async def _stop_bridge(self) -> None:
        async with self._lifecycle_lock:
            if self._tunnel is not None:
                await self._tunnel.stop()
            if self._proxy is not None:
                await self._proxy.stop()

    def _service_state_label(self) -> str:
        assert self._binary_manager is not None
        assert self._tunnel is not None
        assert self._proxy is not None
        if not self._binary_manager.is_installed():
            return "not_installed"
        if self._tunnel.state == "starting":
            return "starting"
        if self._tunnel.state == "running" and self._proxy.running:
            return "running"
        return "stopped"

    async def _run_api_guarded[T](self, action: Callable[[], Awaitable[T]]) -> T | ApiErrorDict:
        """将可预期的校验与运行异常转为结构化错误载荷，避免宿主 WebUI 统一屏蔽为 502。"""
        try:
            return await action()
        except ValidationError as exc:
            details = exc.errors()
            raw_msg = str(details[0].get("msg", "")) if details else str(exc)
            message = raw_msg.removeprefix("Value error, ").strip() or "参数校验失败"
            self._log_ring.add("WARN", f"参数校验未通过：{message}")
            return {"ok": False, "error": message}
        except (ValueError, OSError, RuntimeError) as exc:
            message = str(exc).strip() or exc.__class__.__name__
            self._log_ring.add("WARN", f"操作未完成：{message}")
            return {"ok": False, "error": message}

    async def _persist_service_enabled(self, enabled: bool) -> None:
        assert self._state_store is not None
        if self._settings.service_enabled == enabled:
            return
        updated = self._settings.model_copy(update={"service_enabled": enabled})
        self._settings = await self._state_store.save_settings(updated)

    # ===== ConfigWidgetsPanel 极简摘要 =====

    async def get_config_widget_state(self) -> dict[str, ConfigWidgetState]:
        await self._ensure_initialized()
        assert self._crypto_store is not None
        assert self._binary_manager is not None
        cfg = self._settings
        state = self._service_state_label()
        status_map: dict[str, tuple[str, StatusTone]] = {
            "not_installed": ("核心未安装 · 请前往侧边栏「MaiPanel 远程隧道桥」完成初始化与管理", "warning"),
            "stopped": ("已停止 · 所有节点、配置设置与设备配对均在侧边栏「MaiPanel 远程隧道桥」管理", "neutral"),
            "starting": ("正在启动远程隧道…", "neutral"),
            "running": (
                f"运行中 · 虚拟局域网 WebUI {cfg.overlay_ipv4}:{cfg.proxy_port} · 已授权设备 {self._crypto_store.active_device_count()} 台",
                "success",
            ),
        }
        status_text, status_tone = status_map[state]
        return {
            "bridge_status": ConfigWidgetState(text=status_text, tone=status_tone),
        }

    # ===== WebUI CustomPage APIs =====

    @API("bridge_overview", description="读取远程隧道桥运行概览、实时隧道遥测、业务配置与已授权设备", version="1")
    async def api_bridge_overview(self) -> BridgeOverviewDict:
        await self._ensure_initialized()
        assert self._crypto_store is not None
        assert self._binary_manager is not None
        assert self._tunnel is not None
        cfg = self._settings
        await self._refresh_host_context()
        await self._crypto_store.ensure_tls_certificate(
            overlay_ipv4=cfg.overlay_ipv4,
            sni_host=cfg.sni_host,
        )
        pairing = self._crypto_store.current_pairing()
        peers = self._effective_peers()
        pairing_payload: PairingPayloadDict | None = (
            {
                "pairing_id": pairing.pairing_id,
                "pairing_code": pairing.pairing_code,
                "qr_svg": pairing.qr_svg,
                "created_at": pairing.created_at,
                "expires_at": pairing.expires_at,
                "ttl_seconds": pairing.ttl_seconds,
                "stage": pairing.stage,
                "pending_device_id": pairing.pending_device_id,
                "pending_device_model": pairing.pending_device_model,
                "pending_key_short": pairing.pending_key_short,
            }
            if pairing is not None
            else None
        )
        devices = self._crypto_store.list_devices()
        telemetry = await self._collect_bridge_telemetry(devices=devices)
        cached_nodes = self._node_directory.get_cached_nodes(only_online=False)
        return {
            "state": self._service_state_label(),
            "uptime_seconds": round(self._tunnel.uptime_seconds(), 1),
            "settings": cfg.to_dict(),
            "cert_fingerprint_short": self._crypto_store.cert_fingerprint_short,
            "selected_peers": list(self._selected_peers),
            "custom_peers": list(self._custom_peers),
            "effective_peers": peers,
            "relay_warning": self._node_directory.relay_warning_for(self._selected_peers, self._custom_peers),
            "active_device_count": self._crypto_store.active_device_count(),
            "devices": devices,
            "upstream": {
                "base_url": self._cached_upstream.base_url,
                "source": self._cached_upstream.source,
                "loopback_allowed": self._cached_upstream.loopback_allowed,
                "warning": self._cached_upstream.warning,
            },
            "last_error": self._tunnel.last_error,
            "binary": self._binary_manager.status_snapshot(),
            "telemetry": telemetry,
            "pairing": pairing_payload,
            "last_paired_event": self._crypto_store.last_paired_event,
            "directory_summary": {
                "total": cached_nodes["total"],
                "source": cached_nodes["source"],
                "fetched_at": cached_nodes["fetched_at"],
                "fetch_error": cached_nodes["fetch_error"],
                "poll": cached_nodes["poll"],
            },
        }

    @API("bridge_start", description="启动远程隧道桥网关与 EasyTier 隧道并持久化运行态", version="1")
    async def api_bridge_start(self) -> dict[str, str] | ApiErrorDict:
        async def _execute() -> dict[str, str]:
            await self._start_bridge()
            await self._persist_service_enabled(True)
            return {"state": self._service_state_label()}

        return await self._run_api_guarded(_execute)

    @API("bridge_stop", description="停止远程隧道桥网关与 EasyTier 隧道并持久化停止态", version="1")
    async def api_bridge_stop(self) -> dict[str, str]:
        await self._ensure_initialized()
        await self._stop_bridge()
        await self._persist_service_enabled(False)
        return {"state": self._service_state_label()}

    @API("bridge_restart", description="重启远程隧道桥使最新节点或传输参数生效", version="1")
    async def api_bridge_restart(self) -> dict[str, str] | ApiErrorDict:
        async def _execute() -> dict[str, str]:
            await self._ensure_initialized()
            await self._stop_bridge()
            await self._start_bridge()
            await self._persist_service_enabled(True)
            return {"state": self._service_state_label()}

        return await self._run_api_guarded(_execute)

    @API("bridge_generate_pairing", description="生成短期有效的一次性扫码配对码与 SVG 二维码", version="1")
    async def api_bridge_generate_pairing(self) -> PairingPayloadDict | ApiErrorDict:
        async def _execute() -> PairingPayloadDict:
            await self._ensure_initialized()
            assert self._crypto_store is not None
            cfg = self._settings
            peers = self._effective_peers()
            if not peers:
                raise ValueError("尚未配置任何可用节点，请先前往「节点管理」配置至少一个节点")
            session = await self._crypto_store.generate_pairing(
                peers=peers,
                overlay_ipv4=cfg.overlay_ipv4,
                remote_port=cfg.proxy_port,
                sni_host=cfg.sni_host,
                tunnel_flags=cfg.tunnel_flags,
            )
            return {
                "pairing_id": session.pairing_id,
                "pairing_code": session.pairing_code,
                "qr_svg": session.qr_svg,
                "created_at": session.created_at,
                "expires_at": session.expires_at,
                "ttl_seconds": session.ttl_seconds,
                "stage": session.stage,
                "pending_device_id": session.pending_device_id,
                "pending_device_model": session.pending_device_model,
                "pending_key_short": session.pending_key_short,
            }

        return await self._run_api_guarded(_execute)

    @API("bridge_cancel_pairing", description="立即终止当前配对流程并作废配对码", version="1")
    async def api_bridge_cancel_pairing(self) -> dict[str, bool]:
        await self._ensure_initialized()
        assert self._crypto_store is not None
        cancelled = self._crypto_store.cancel_pairing()
        if cancelled:
            self._log_ring.add("INFO", "管理员已终止当前配对流程")
        return {"cancelled": cancelled}

    def _build_nodes_list_response(self, *, only_online: bool) -> NodesListResponseDict:
        data = self._node_directory.get_cached_nodes(only_online=only_online)
        custom_entries: list[CustomPeerEntryDict] = [
            {
                "address": addr,
                "protocol": extract_peer_protocol(addr),
                "host_display": strip_peer_protocol(addr),
            }
            for addr in self._custom_peers
        ]
        return {
            **data,
            "selected_peers": list(self._selected_peers),
            "custom_peers": list(self._custom_peers),
            "custom_peer_entries": custom_entries,
            "relay_warning": self._node_directory.relay_warning_for(self._selected_peers, self._custom_peers),
        }

    @API("bridge_nodes_list", description="瞬间读取后端维护的国内 EasyTier 公共节点缓存列表", version="1")
    async def api_bridge_nodes_list(self, only_online: bool = False) -> NodesListResponseDict:
        await self._ensure_initialized()
        return self._build_nodes_list_response(only_online=only_online)

    @API("bridge_refresh_nodes", description="手动立即执行一次公共节点目录上游同步周期", version="1")
    async def api_bridge_refresh_nodes(self) -> NodesListResponseDict | ApiErrorDict:
        async def _execute() -> NodesListResponseDict:
            await self._ensure_initialized()
            await self._node_directory.trigger_manual_refresh()
            return self._build_nodes_list_response(only_online=False)

        return await self._run_api_guarded(_execute)

    @API("bridge_save_peers", description="保存归一化后的公共节点与自定义节点列表", version="1")
    async def api_bridge_save_peers(
        self,
        selected_peers: list[str],
        custom_peers: list[str] | None = None,
    ) -> PeersSavedDict | ApiErrorDict:
        async def _execute() -> PeersSavedDict:
            await self._ensure_initialized()
            assert self._state_store is not None
            cleaned_selected = normalize_peer_list(selected_peers)
            cleaned_custom = normalize_peer_list(custom_peers or [])
            merged = normalize_peer_list([*cleaned_selected, *cleaned_custom])
            if len(merged) > 16:
                raise ValueError("生效节点总数不能超过 16 个")
            if not merged and self._service_state_label() in {"running", "starting"}:
                raise ValueError("远程隧道桥运行中至少需要保留 1 个节点，请先停止服务再清空")

            saved = await self._state_store.save_peer_selection(cleaned_selected, cleaned_custom)
            self._selected_peers = list(saved.selected_peers)
            self._custom_peers = list(saved.custom_peers)
            effective = self._effective_peers()
            self._log_ring.add("INFO", f"已保存节点配置，共 {len(effective)} 个生效节点")
            return {
                "selected_peers": list(self._selected_peers),
                "custom_peers": list(self._custom_peers),
                "effective_peers": effective,
                "relay_warning": self._node_directory.relay_warning_for(self._selected_peers, self._custom_peers),
            }

        return await self._run_api_guarded(_execute)

    @API("bridge_save_settings", description="保存 EasyTier 高级设置、宿主机网关与目录轮询配置", version="1")
    async def api_bridge_save_settings(
        self,
        overlay_ipv4: str | None = None,
        proxy_port: int | None = None,
        sni_host: str | None = None,
        upstream_url: str | None = None,
        custom_mirror_url: str | None = None,
        log_level: str | None = None,
        nodes_poll_enabled: bool | None = None,
        nodes_poll_interval_minutes: int | None = None,
        nodes_api_url: str | None = None,
        session_ttl_hours: int | None = None,
        tunnel_flags: dict[str, object] | None = None,
    ) -> SettingsSavedDict | ApiErrorDict:
        async def _execute() -> SettingsSavedDict:
            await self._ensure_initialized()
            assert self._state_store is not None
            merged = self._settings.model_dump()
            updates: dict[str, object] = {
                "overlay_ipv4": overlay_ipv4,
                "proxy_port": proxy_port,
                "sni_host": sni_host,
                "upstream_url": upstream_url,
                "custom_mirror_url": custom_mirror_url,
                "log_level": log_level,
                "nodes_poll_enabled": nodes_poll_enabled,
                "nodes_poll_interval_minutes": nodes_poll_interval_minutes,
                "nodes_api_url": nodes_api_url,
                "session_ttl_hours": session_ttl_hours,
            }
            for key, value in updates.items():
                if value is not None:
                    merged[key] = value
            if tunnel_flags is not None:
                current_flags = self._settings.tunnel_flags.model_dump()
                current_flags.update(tunnel_flags)
                merged["tunnel_flags"] = TunnelFlags.model_validate(current_flags).model_dump()

            validated = BridgeSettings.model_validate(merged)
            if validated.upstream_url:
                resolved = resolve_webui_upstream(None, None, upstream_override=validated.upstream_url)
                identity_ok, identity_err = await probe_upstream_identity(resolved.base_url)
                if not identity_ok:
                    raise ValueError(f"自定义上游身份核验未通过：{identity_err}")
            self._settings = await self._state_store.save_settings(validated)
            self._node_directory.update_poll_config(
                poll_enabled=self._settings.nodes_poll_enabled,
                poll_interval_minutes=self._settings.nodes_poll_interval_minutes,
                api_url=self._settings.nodes_api_url,
            )
            await self._refresh_host_context()
            self._log_ring.add("INFO", "已更新远程隧道桥配置设置")
            return {
                "settings": self._settings.to_dict(),
                "restart_required": self._service_state_label() == "running",
            }

        return await self._run_api_guarded(_execute)

    @API("bridge_set_device_authorized", description="切换指定设备的隧道访问授权开关", version="1")
    async def api_bridge_set_device_authorized(
        self, device_id: str, authorized: bool
    ) -> dict[str, bool | str] | ApiErrorDict:
        async def _execute() -> dict[str, bool | str]:
            await self._ensure_initialized()
            assert self._crypto_store is not None
            cleaned_id = device_id.strip()
            if not await self._crypto_store.set_device_authorized(cleaned_id, authorized):
                raise ValueError("设备不存在")
            if not authorized and self._proxy is not None:
                await self._proxy.disconnect_devices([cleaned_id], code=4001, reason="device_revoked")
            action_text = "开启" if authorized else "关闭"
            self._log_ring.add("INFO", f"已{action_text}设备隧道授权：{cleaned_id}")
            return {"device_id": cleaned_id, "authorized": authorized}

        return await self._run_api_guarded(_execute)

    @API("bridge_reset_device_session", description="递增指定设备的会话版本号并立即断开其在线连接", version="1")
    async def api_bridge_reset_device_session(self, device_id: str) -> dict[str, int | str] | ApiErrorDict:
        async def _execute() -> dict[str, int | str]:
            await self._ensure_initialized()
            assert self._crypto_store is not None
            cleaned_id = device_id.strip()
            new_version = await self._crypto_store.bump_device_session_version(cleaned_id)
            if new_version is None:
                raise ValueError("设备不存在")
            disconnected = 0
            if self._proxy is not None:
                disconnected = await self._proxy.disconnect_devices([cleaned_id], code=4001, reason="session_reset")
            self._log_ring.add(
                "INFO", f"已重置设备会话（v{new_version}，断开 {disconnected} 条在线连接）：{cleaned_id}"
            )
            return {
                "device_id": cleaned_id,
                "session_version": new_version,
                "disconnected": disconnected,
            }

        return await self._run_api_guarded(_execute)

    @API("bridge_rename_device", description="在插件端重命名已绑定设备的显示名称", version="1")
    async def api_bridge_rename_device(self, device_id: str, device_name: str) -> DeviceSummaryDict | ApiErrorDict:
        async def _execute() -> DeviceSummaryDict:
            await self._ensure_initialized()
            assert self._crypto_store is not None
            updated = await self._crypto_store.rename_device(device_id.strip(), device_name)
            if updated is None:
                raise ValueError("设备不存在")
            self._log_ring.add("INFO", f"已重命名设备 {updated['device_id']} -> {updated['device_name']}")
            return updated

        return await self._run_api_guarded(_execute)

    @API("bridge_remove_devices", description="批量或单个永久删除设备记录", version="1")
    async def api_bridge_remove_devices(self, device_ids: list[str]) -> dict[str, int]:
        await self._ensure_initialized()
        assert self._crypto_store is not None
        deleted = await self._crypto_store.remove_devices(device_ids)
        if deleted > 0:
            if self._proxy is not None:
                await self._proxy.disconnect_devices(device_ids, code=4001, reason="device_removed")
            self._log_ring.add("INFO", f"已删除 {deleted} 台设备记录")
        return {"removed": deleted}

    @API("bridge_download_core", description="启动后台 EasyTier v2.7.1 核心与 CLI 下载校验任务", version="1")
    async def api_bridge_download_core(self, custom_mirror_url: str = "") -> BinaryStatusDict | ApiErrorDict:
        async def _execute() -> BinaryStatusDict:
            await self._ensure_initialized()
            assert self._binary_manager is not None
            mirror = custom_mirror_url.strip() or self._settings.custom_mirror_url
            return self._binary_manager.start_download_task(mirror)

        return await self._run_api_guarded(_execute)

    @API("bridge_import_core", description="从宿主机本地官方压缩包路径导入 EasyTier 核心与 CLI", version="1")
    async def api_bridge_import_core(self, local_path: str) -> BinaryStatusDict | ApiErrorDict:
        async def _execute() -> BinaryStatusDict:
            await self._ensure_initialized()
            assert self._binary_manager is not None
            return await self._binary_manager.import_local_path(local_path)

        return await self._run_api_guarded(_execute)

    @API("bridge_logs", description="按级别读取脱敏后的隧道与网关运行日志", version="1")
    async def api_bridge_logs(self, level: str = "ALL") -> dict[str, list[LogEntryDict]]:
        await self._ensure_initialized()
        return {"entries": self._log_ring.query(level=level, limit=500)}

    @API("bridge_clear_logs", description="清空运行日志缓冲", version="1")
    async def api_bridge_clear_logs(self) -> dict[str, bool]:
        await self._ensure_initialized()
        self._log_ring.clear()
        return {"cleared": True}


def create_plugin() -> MaiPanelBridgePlugin:
    """创建 MaiPanel Bridge 插件实例。"""
    return MaiPanelBridgePlugin()
