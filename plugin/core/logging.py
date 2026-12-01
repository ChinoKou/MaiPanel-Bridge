"""全局敏感凭证脱敏与固定容量内存环形日志缓冲。"""

import re
import time
from collections import deque
from dataclasses import dataclass

from .schemas import LogEntryDict

_SECRET_PATTERN = re.compile(
    r'(network_secret\s*=\s*"[^"]*"'
    r'|maibot_session=[^\s;"]+'
    r"|X-MaiPanel-[A-Za-z-]+:\s*[^\s]+"
    r"|mpbs1\.[A-Za-z0-9_-]+"
    r'|"webui_token"\s*:\s*"[^"]*"'
    r'|"session_token"\s*:\s*"[^"]*")',
    re.IGNORECASE,
)


@dataclass(slots=True)
class LogEntry:
    """单条脱敏后的结构化日志记录。"""

    timestamp: float
    level: str
    message: str


class RedactedLogRing:
    """带脱敏与按级别独立容量池的内存日志缓冲。"""

    def __init__(self, maxlen: int = 500) -> None:
        self._maxlen = max(1, maxlen)
        self._seq = 0
        self._buckets: dict[str, deque[tuple[int, LogEntry]]] = {
            "INFO": deque(maxlen=self._maxlen),
            "WARN": deque(maxlen=self._maxlen),
            "ERROR": deque(maxlen=self._maxlen),
        }

    def add(self, level: str, message: str) -> None:
        sanitized = _SECRET_PATTERN.sub("[REDACTED]", message.strip())
        if not sanitized:
            return
        level_upper = level.upper()
        bucket = self._buckets.get(level_upper)
        if bucket is None:
            bucket = deque(maxlen=self._maxlen)
            self._buckets[level_upper] = bucket
        self._seq += 1
        bucket.append(
            (
                self._seq,
                LogEntry(timestamp=time.time(), level=level_upper, message=sanitized[:500]),
            )
        )

    def query(self, level: str = "ALL", limit: int = 500) -> list[LogEntryDict]:
        wanted = level.upper()
        if wanted != "ALL":
            bucket = self._buckets.get(wanted)
            if not bucket:
                return []
            selected = list(bucket)[-limit:] if limit > 0 else []
        else:
            merged: list[tuple[int, LogEntry]] = []
            for bucket in self._buckets.values():
                merged.extend(bucket)
            merged.sort(key=lambda item: item[0])
            selected = merged[-limit:] if limit > 0 else []
        return [
            {
                "timestamp": entry.timestamp,
                "level": entry.level,
                "message": entry.message,
            }
            for _, entry in selected
        ]

    def clear(self) -> None:
        for bucket in self._buckets.values():
            bucket.clear()
        self._seq = 0
