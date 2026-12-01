"""网关配对端点与上游认证转发滑动窗口限流与熔断保护。"""

import math
import time
from collections import deque


class SlidingWindowRateLimiter:
    """按固定时间窗口统计失败次数并在超限时提供精确 Retry-After 的滑窗限流器。"""

    def __init__(self, *, max_failures: int, window_seconds: float) -> None:
        if max_failures < 1:
            raise ValueError("max_failures 必须大于等于 1")
        if window_seconds <= 0:
            raise ValueError("window_seconds 必须大于 0")
        self._max_failures = max_failures
        self._window_seconds = float(window_seconds)
        self._failures: deque[float] = deque()

    def _prune(self, now: float) -> None:
        cutoff = now - self._window_seconds
        while self._failures and self._failures[0] <= cutoff:
            self._failures.popleft()

    def check(self, now: float | None = None) -> tuple[bool, int]:
        """检查当前是否允许继续请求，返回 (allowed, retry_after_seconds)。"""
        current = time.monotonic() if now is None else now
        self._prune(current)
        if len(self._failures) < self._max_failures:
            return True, 0
        oldest = self._failures[0]
        remaining = max(1, math.ceil((oldest + self._window_seconds) - current))
        return False, remaining

    def record_failure(self, now: float | None = None) -> tuple[int, int]:
        """记录一次失败并返回 (当前窗口内失败次数, 若已触发限流时的 Retry-After 秒数)。"""
        current = time.monotonic() if now is None else now
        self._prune(current)
        self._failures.append(current)
        count = len(self._failures)
        if count < self._max_failures:
            return count, 0
        oldest = self._failures[0]
        remaining = max(1, math.ceil((oldest + self._window_seconds) - current))
        return count, remaining

    def reset(self) -> None:
        """清空窗口内失败计数。"""
        self._failures.clear()
