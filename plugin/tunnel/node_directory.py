"""EasyTier 国内公共节点后台定时轮询调度器与 SQLite 持久化缓存同步。"""

import asyncio
import time
from collections.abc import Awaitable, Callable

import aiohttp

from ..core.config import (
    DEFAULT_POLL_INTERVAL_MINUTES,
    DEFAULT_PUBLIC_NODES_API_URL,
    LOCKED_POLL_RETRY_COUNT,
    LOCKED_POLL_RETRY_DELAY_SECONDS,
)
from ..core.peer_uri import normalize_peer_list, normalize_peer_uri
from ..core.schemas import NodeDirectorySource, NodesPageDict, PollStatusDict
from ..storage.store import BridgeStateStore
from .node_parser import (
    PublicNodeItem,
    RemoteNodesResponse,
    build_seed_nodes,
    normalize_tags,
    parse_domestic_easytier_nodes,
    sort_nodes,
)


async def _default_fetch_json(api_url: str) -> object:
    timeout = aiohttp.ClientTimeout(total=8, connect=5)
    async with aiohttp.ClientSession(timeout=timeout) as session:
        async with session.get(api_url) as resp:
            if resp.status != 200:
                raise RuntimeError(f"节点目录接口返回状态码 {resp.status}")
            return await resp.json()


class EasyTierNodeDirectory:
    """国内公共节点后台周期轮询、SQLite 持久化缓存与保底降级管理器。"""

    def __init__(
        self,
        *,
        fetcher: Callable[[str], Awaitable[object]] | None = None,
        retry_delay_seconds: float = float(LOCKED_POLL_RETRY_DELAY_SECONDS),
    ) -> None:
        self._fetcher = fetcher or _default_fetch_json
        self._retry_delay_seconds = retry_delay_seconds

        self._state_store: BridgeStateStore | None = None
        self._nodes: list[PublicNodeItem] = build_seed_nodes()
        self._source: NodeDirectorySource = "seed"
        self._fetched_at = 0.0
        self._server_info = ""
        self._fetch_error = ""

        self._poll_enabled = False
        self._poll_interval_minutes = DEFAULT_POLL_INTERVAL_MINUTES
        self._api_url = DEFAULT_PUBLIC_NODES_API_URL
        self._poll_running = False
        self._current_attempt = 0
        self._last_attempt_at = 0.0
        self._next_poll_at = 0.0
        self._poll_task: asyncio.Task[None] | None = None
        self._poll_wake = asyncio.Event()
        self._cycle_lock = asyncio.Lock()

    async def initialize(
        self,
        state_store: BridgeStateStore,
        *,
        poll_enabled: bool = False,
        poll_interval_minutes: int = DEFAULT_POLL_INTERVAL_MINUTES,
        api_url: str = DEFAULT_PUBLIC_NODES_API_URL,
    ) -> None:
        """初始化公共节点表：空表时写入内建列表，随后统一从 SQLite 读取当前目录。"""
        self._state_store = state_store
        self._poll_enabled = poll_enabled
        self._poll_interval_minutes = max(5, min(1440, poll_interval_minutes))
        self._api_url = api_url.strip() or DEFAULT_PUBLIC_NODES_API_URL

        seed_items = build_seed_nodes()
        await state_store.seed_public_nodes_if_empty(
            nodes=[node.to_db_row() for node in seed_items],
        )

        snapshot = await state_store.load_public_nodes()
        if snapshot is not None:
            restored: list[PublicNodeItem] = []
            seen: set[str] = set()
            for idx, rec in enumerate(snapshot.nodes):
                addr = normalize_peer_uri(rec.address or rec.name)
                if not addr or addr in seen:
                    continue
                seen.add(addr)
                restored.append(
                    PublicNodeItem(
                        id=rec.node_id,
                        name=normalize_peer_uri(rec.name) or addr,
                        address=addr,
                        version=rec.version,
                        description=rec.description,
                        allow_relay=rec.allow_relay,
                        is_online=rec.is_online,
                        load_available=rec.load_available,
                        current_connections=rec.current_connections,
                        max_connections=rec.max_connections,
                        response_time_ms=rec.response_time_ms,
                        uptime_24h=rec.uptime_24h,
                        uptime_30d=rec.uptime_30d,
                        tags=normalize_tags(rec.tags),
                        secure_mode=rec.secure_mode,
                        original_index=rec.original_index if rec.original_index >= 0 else idx,
                    )
                )
            if restored:
                self._nodes = sort_nodes(restored)
                self._source = "cache" if snapshot.source == "live" or snapshot.fetched_at > 0 else "seed"
                self._fetched_at = snapshot.fetched_at
                self._server_info = snapshot.server_info
                return

        self._nodes = seed_items
        self._source = "seed"
        self._fetched_at = 0.0
        self._server_info = ""

    def update_poll_config(
        self,
        *,
        poll_enabled: bool,
        poll_interval_minutes: int,
        api_url: str,
    ) -> None:
        """更新轮询周期与目录接口地址并唤醒调度循环。"""
        self._poll_enabled = poll_enabled
        self._poll_interval_minutes = max(5, min(1440, poll_interval_minutes))
        self._api_url = api_url.strip() or DEFAULT_PUBLIC_NODES_API_URL
        if not self._poll_enabled:
            self._next_poll_at = 0.0
        self._poll_wake.set()

    def start_polling(self) -> None:
        """启动后台定时轮询循环。"""
        if self._poll_task is not None and not self._poll_task.done():
            return
        self._poll_task = asyncio.create_task(self._poll_loop())

    async def stop_polling(self) -> None:
        """停止后台轮询任务。"""
        task = self._poll_task
        self._poll_task = None
        if task is not None and not task.done():
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass
        self._poll_running = False

    async def _poll_loop(self) -> None:
        try:
            while True:
                if self._poll_enabled:
                    await self.run_poll_cycle()
                    if not self._poll_enabled:
                        self._next_poll_at = 0.0
                        continue
                    wait_seconds = float(self._poll_interval_minutes * 60)
                    self._next_poll_at = time.time() + wait_seconds
                    self._poll_wake.clear()
                    try:
                        await asyncio.wait_for(self._poll_wake.wait(), timeout=wait_seconds)
                    except TimeoutError:
                        pass
                else:
                    self._next_poll_at = 0.0
                    self._poll_wake.clear()
                    await self._poll_wake.wait()
        except asyncio.CancelledError:
            pass

    async def run_poll_cycle(self) -> bool:
        """执行单个完整轮询周期：1 次请求 + 锁定最多 2 次失败重试（间隔 30 秒）。"""
        async with self._cycle_lock:
            self._poll_running = True
            total_attempts = 1 + LOCKED_POLL_RETRY_COUNT
            try:
                for attempt in range(1, total_attempts + 1):
                    self._current_attempt = attempt
                    self._last_attempt_at = time.time()
                    ok = await self._fetch_once()
                    if ok:
                        return True
                    if attempt < total_attempts:
                        await asyncio.sleep(self._retry_delay_seconds)
                return False
            finally:
                self._poll_running = False
                self._current_attempt = 0

    async def trigger_manual_refresh(self) -> bool:
        """立即执行一次同步周期并重新计时下一轮定时轮询。"""
        ok = await self.run_poll_cycle()
        if self._poll_enabled:
            self._next_poll_at = time.time() + float(self._poll_interval_minutes * 60)
        return ok

    async def _fetch_once(self) -> bool:
        try:
            raw_payload = await self._fetcher(self._api_url)
            remote = RemoteNodesResponse.model_validate(raw_payload)
            parsed = parse_domestic_easytier_nodes(raw_payload)
            if not parsed:
                self._fetch_error = "上游目录返回的国内 EasyTier 节点列表为空，已保留当前可用缓存"
                return False
            now = time.time()
            self._nodes = parsed
            self._source = "live"
            self._fetched_at = now
            self._server_info = (remote.data.server_info or "") if remote.data is not None else ""
            self._fetch_error = ""
            if self._state_store is not None:
                await self._state_store.replace_public_nodes(
                    nodes=[node.to_db_row() for node in parsed],
                    server_info=self._server_info,
                    fetched_at=now,
                    now=now,
                )
            return True
        except Exception as exc:
            self._fetch_error = f"同步公共节点目录失败（已保留现有缓存）：{exc}"
            return False

    def get_cached_nodes(self, *, only_online: bool = False) -> NodesPageDict:
        """仅读取后端内存与缓存快照，瞬间返回按中转优先排列的节点列表。"""
        filtered = [node for node in self._nodes if not only_online or node.is_online]
        ordered = sort_nodes(filtered)
        return {
            "nodes": [node.to_dict() for node in ordered],
            "total": len(ordered),
            "source": self._source,
            "fetched_at": self._fetched_at,
            "server_info": self._server_info,
            "fetch_error": self._fetch_error,
            "poll": self.poll_status_dict(),
        }

    def poll_status_dict(self) -> PollStatusDict:
        return {
            "enabled": self._poll_enabled,
            "interval_minutes": self._poll_interval_minutes,
            "retry_count": LOCKED_POLL_RETRY_COUNT,
            "retry_delay_seconds": LOCKED_POLL_RETRY_DELAY_SECONDS,
            "running": self._poll_running,
            "current_attempt": self._current_attempt,
            "last_attempt_at": self._last_attempt_at,
            "next_poll_at": self._next_poll_at,
            "api_url": self._api_url,
        }

    def relay_warning_for(self, selected_peers: list[str], custom_peers: list[str]) -> bool:
        """当所选公共节点均不允许中转且未提供自定义节点时返回 True。"""
        if custom_peers or not selected_peers:
            return False
        by_addr = {node.address: node for node in self._nodes}
        matched = [by_addr[addr] for addr in normalize_peer_list(selected_peers) if addr in by_addr]
        if not matched:
            return False
        return all(not node.allow_relay for node in matched)
