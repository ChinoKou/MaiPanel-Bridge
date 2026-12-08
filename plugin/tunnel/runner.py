"""宿主机 easytier-core 子进程启停管理、输出流采集与本地 RPC 遥测并发轮询。"""

import asyncio
import json
import os
import sys
import time
from collections.abc import Awaitable, Callable, Mapping, Sequence
from pathlib import Path

from ..core.config import TunnelFlags
from ..core.logging import RedactedLogRing
from ..core.schemas import ClientTelemetryReportDict, DeviceSummaryDict, TunnelTelemetryDict
from .process_guard import _WindowsJobGuard, allocate_loopback_port, linux_set_pdeathsig
from .telemetry import parse_cli_telemetry
from .toml_builder import build_host_easytier_toml


class EasyTierTunnelProcess:
    """管理宿主机 easytier-core 子进程的启停、RPC 遥测采集与输出记录。"""

    _TELEMETRY_CACHE_TTL = 0.4

    def __init__(self, runtime_dir: Path, log_ring: RedactedLogRing) -> None:
        self._runtime_dir = Path(runtime_dir)
        self._runtime_dir.mkdir(parents=True, exist_ok=True)
        self._config_path = self._runtime_dir / "easytier_host.toml"
        self._log_ring = log_ring
        self._process: asyncio.subprocess.Process | None = None
        self._reader_tasks: list[asyncio.Task[None]] = []
        self._job_guard = _WindowsJobGuard()
        self._state = "stopped"
        self._last_error = ""
        self._started_at: float | None = None
        self._rpc_port = 0
        self._cli_cache: tuple[object | None, object | None, object | None, object | None] | None = None
        self._cli_cached_at = 0.0

    @property
    def state(self) -> str:
        if self._process is not None and self._process.returncode is not None:
            self._state = "stopped"
        return self._state

    @property
    def last_error(self) -> str:
        return self._last_error

    @property
    def started_at(self) -> float | None:
        return self._started_at

    @property
    def rpc_port(self) -> int:
        return self._rpc_port

    @property
    def pid(self) -> int | None:
        if self._process is None or self._process.returncode is not None:
            return None
        return self._process.pid

    def uptime_seconds(self) -> float:
        if self.state != "running" or self._started_at is None:
            return 0.0
        return max(0.0, time.time() - self._started_at)

    async def start(
        self,
        binary_path: Path,
        network_name: str,
        network_secret: str,
        peers: list[str],
        overlay_ipv4: str,
        proxy_port: int,
        tunnel_flags: TunnelFlags | None = None,
    ) -> None:
        await self.stop()
        if not binary_path.is_file():
            raise RuntimeError("尚未安装 EasyTier 核心程序")

        toml_text = build_host_easytier_toml(
            network_name=network_name,
            network_secret=network_secret,
            peers=peers,
            overlay_ipv4=overlay_ipv4,
            proxy_port=proxy_port,
            tunnel_flags=tunnel_flags,
        )
        self._runtime_dir.mkdir(parents=True, exist_ok=True)
        self._config_path.write_text(toml_text, encoding="utf-8")
        try:
            os.chmod(self._config_path, 0o600)
        except OSError:
            pass

        rpc_port = allocate_loopback_port()
        self._rpc_port = rpc_port
        self._state = "starting"
        self._last_error = ""
        self._cli_cache = None
        self._cli_cached_at = 0.0

        work_dir = str(binary_path.parent)
        cmd = [
            str(binary_path),
            "-c",
            str(self._config_path),
            "--rpc-portal",
            f"127.0.0.1:{rpc_port}",
        ]
        if sys.platform == "win32":
            self._process = await asyncio.create_subprocess_exec(
                *cmd,
                cwd=work_dir,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                creationflags=0x08000000,
            )
        elif sys.platform.startswith("linux"):
            self._process = await asyncio.create_subprocess_exec(
                *cmd,
                cwd=work_dir,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                preexec_fn=linux_set_pdeathsig,
            )
        else:
            self._process = await asyncio.create_subprocess_exec(
                *cmd,
                cwd=work_dir,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )

        if self._process.pid:
            self._job_guard.assign(self._process.pid)

        self._reader_tasks = [
            asyncio.create_task(self._pump_stream(self._process.stdout, "INFO")),
            asyncio.create_task(self._pump_stream(self._process.stderr, "WARN")),
        ]
        await asyncio.sleep(0.5)
        if self._process.returncode is not None:
            self._state = "stopped"
            self._rpc_port = 0
            self._last_error = f"easytier-core 启动后立即退出（退出码 {self._process.returncode}）"
            self._log_ring.add("ERROR", self._last_error)
            raise RuntimeError(self._last_error)

        self._state = "running"
        self._started_at = time.time()
        self._log_ring.add(
            "INFO",
            f"EasyTier 宿主机隧道已启动（PID {self._process.pid}，本地 RPC 127.0.0.1:{rpc_port}）",
        )

    async def stop(self) -> None:
        proc = self._process
        self._process = None
        if proc is not None and proc.returncode is None:
            try:
                proc.terminate()
                try:
                    await asyncio.wait_for(proc.wait(), timeout=3.0)
                except TimeoutError:
                    proc.kill()
                    await proc.wait()
            except ProcessLookupError:
                pass
            self._log_ring.add("INFO", "EasyTier 宿主机隧道已停止")
        for task in self._reader_tasks:
            task.cancel()
        self._reader_tasks.clear()
        self._config_path.unlink(missing_ok=True)
        self._state = "stopped"
        self._started_at = None
        self._rpc_port = 0
        self._cli_cache = None
        self._cli_cached_at = 0.0

    async def collect_telemetry(
        self,
        cli_path: Path | None,
        *,
        cli_verifier: Callable[[], Awaitable[bool]] | None = None,
        devices: Sequence[DeviceSummaryDict] = (),
        active_ws_counts: Mapping[str, int] | None = None,
        client_reports: Mapping[str, ClientTelemetryReportDict] | None = None,
    ) -> TunnelTelemetryDict:
        """通过 easytier-cli 查询运行中 EasyTier 实例的实时节点、连接器、PeerCenter 与路由遥测。"""
        cli_ready = cli_path is not None and cli_path.is_file() and cli_path.stat().st_size > 0
        uptime = self.uptime_seconds()
        if self.state != "running" or self._rpc_port <= 0:
            return parse_cli_telemetry(
                node_payload=None,
                peer_payload=None,
                connector_payload=None,
                uptime_seconds=0.0,
                rpc_port=0,
                cli_available=cli_ready,
                devices=devices,
                active_ws_counts=active_ws_counts,
                client_reports=client_reports,
            )

        if not cli_ready or cli_path is None:
            return parse_cli_telemetry(
                node_payload=None,
                peer_payload=None,
                connector_payload=None,
                uptime_seconds=uptime,
                rpc_port=self._rpc_port,
                cli_available=False,
                error="未检测到 easytier-cli，请在「核心与日志」重新下载或导入官方压缩包以启用隧道实时遥测",
                devices=devices,
                active_ws_counts=active_ws_counts,
                client_reports=client_reports,
            )

        if cli_verifier is not None and not await cli_verifier():
            return parse_cli_telemetry(
                node_payload=None,
                peer_payload=None,
                connector_payload=None,
                uptime_seconds=uptime,
                rpc_port=self._rpc_port,
                cli_available=False,
                error="easytier-cli 完整性校验未通过，已拒绝执行遥测查询，请重新下载或导入官方压缩包",
                devices=devices,
                active_ws_counts=active_ws_counts,
                client_reports=client_reports,
            )

        now = time.time()
        if self._cli_cache is not None and (now - self._cli_cached_at) < self._TELEMETRY_CACHE_TTL:
            node_data, peer_data, conn_data, peer_center_data = self._cli_cache
        else:
            node_data, peer_data, conn_data, peer_center_data = await asyncio.gather(
                self._invoke_cli_json(cli_path, ["-o", "json", "node"]),
                self._invoke_cli_json(cli_path, ["-v", "peer"]),
                self._invoke_cli_json(cli_path, ["-o", "json", "connector"]),
                self._invoke_cli_json(cli_path, ["-o", "json", "peer-center"]),
            )
            if peer_data is None:
                peer_data = await self._invoke_cli_json(cli_path, ["-o", "json", "peer"])
            self._cli_cache = (node_data, peer_data, conn_data, peer_center_data)
            self._cli_cached_at = time.time()

        err_msg = ""
        if node_data is None and peer_data is None and conn_data is None:
            err_msg = "EasyTier 本地 RPC 暂未返回遥测数据，正在等待隧道初始化"
        return parse_cli_telemetry(
            node_payload=node_data,
            peer_payload=peer_data,
            connector_payload=conn_data,
            peer_center_payload=peer_center_data,
            uptime_seconds=uptime,
            rpc_port=self._rpc_port,
            cli_available=True,
            error=err_msg,
            devices=devices,
            active_ws_counts=active_ws_counts,
            client_reports=client_reports,
        )

    async def _invoke_cli_json(self, cli_path: Path, args: Sequence[str]) -> object | None:
        cmd = [
            str(cli_path),
            "-p",
            f"127.0.0.1:{self._rpc_port}",
            *args,
        ]
        try:
            if sys.platform == "win32":
                proc = await asyncio.create_subprocess_exec(
                    *cmd,
                    cwd=str(cli_path.parent),
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.PIPE,
                    creationflags=0x08000000,
                )
            else:
                proc = await asyncio.create_subprocess_exec(
                    *cmd,
                    cwd=str(cli_path.parent),
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.PIPE,
                )
            stdout, _ = await asyncio.wait_for(proc.communicate(), timeout=2.5)
            if proc.returncode != 0 or not stdout:
                return None
            return json.loads(stdout.decode("utf-8", errors="replace"))
        except Exception:
            return None

    def close_guard(self) -> None:
        self._job_guard.close()

    async def _pump_stream(self, stream: asyncio.StreamReader | None, default_level: str) -> None:
        if stream is None:
            return
        try:
            while True:
                raw = await stream.readline()
                if not raw:
                    break
                line = raw.decode("utf-8", errors="replace").strip()
                if not line:
                    continue
                upper = line.upper()
                level = "ERROR" if "ERROR" in upper else ("WARN" if "WARN" in upper else default_level)
                self._log_ring.add(level, f"[easytier] {line}")
        except asyncio.CancelledError:
            pass
