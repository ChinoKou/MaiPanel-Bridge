"""全局敏感凭证脱敏与固定容量内存环形日志缓冲。"""

import re
import time
from collections import deque
from dataclasses import dataclass

from .schemas import LogEntryDict

_SECRET_PATTERN = re.compile(
    r'(network_secret\s*=\s*"[^"]*"|maibot_session=[^\s;"]+|X-MaiPanel-[A-Za-z-]+:\s*[^\s]+)',
    re.IGNORECASE,
)


@dataclass(slots=True)
class LogEntry:
    """单条脱敏后的结构化日志记录。"""

    timestamp: float
    level: str
    message: str


class RedactedLogRing:
    """带脱敏与级别过滤的固定容量内存日志缓冲。"""

    def __init__(self, maxlen: int = 200) -> None:
        self._entries: deque[LogEntry] = deque(maxlen=maxlen)

    def add(self, level: str, message: str) -> None:
        sanitized = _SECRET_PATTERN.sub("[REDACTED]", message.strip())
        if not sanitized:
            return
        self._entries.append(LogEntry(timestamp=time.time(), level=level.upper(), message=sanitized[:500]))

    def query(self, level: str = "ALL", limit: int = 120) -> list[LogEntryDict]:
        wanted = level.upper()
        result: list[LogEntryDict] = []
        for entry in reversed(self._entries):
            if wanted != "ALL" and entry.level != wanted:
                continue
            result.append(
                {
                    "timestamp": entry.timestamp,
                    "level": entry.level,
                    "message": entry.message,
                }
            )
            if len(result) >= limit:
                break
        result.reverse()
        return result

    def clear(self) -> None:
        self._entries.clear()
