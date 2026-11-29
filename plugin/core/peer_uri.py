"""EasyTier 节点地址归一化与协议解析工具。"""

from urllib.parse import urlsplit, urlunsplit


def normalize_peer_uri(raw: str) -> str:
    """将节点地址归一化：去除首尾空白、统一协议与主机小写、裁去根路径尾随斜杠。"""
    text = raw.strip()
    if not text:
        return ""
    if "://" not in text:
        return text.rstrip("/")

    parsed = urlsplit(text)
    scheme = parsed.scheme.lower()
    if not scheme:
        return text.rstrip("/")

    netloc = parsed.netloc
    if parsed.hostname is not None:
        host = parsed.hostname.lower()
        if ":" in host and not host.startswith("["):
            host = f"[{host}]"
        auth = ""
        if parsed.username is not None:
            auth = parsed.username
            if parsed.password is not None:
                auth = f"{auth}:{parsed.password}"
            auth = f"{auth}@"
        port_part = f":{parsed.port}" if parsed.port is not None else ""
        netloc = f"{auth}{host}{port_part}"

    path = parsed.path
    if path == "/" or (path and set(path) == {"/"}):
        path = ""
    elif path.endswith("/"):
        path = path.rstrip("/")

    normalized = urlunsplit((scheme, netloc, path, parsed.query, parsed.fragment))
    return normalized


def normalize_peer_list(peers: list[str], *, limit: int | None = None) -> list[str]:
    """对节点列表逐项归一化并按原顺序去重。"""
    result: list[str] = []
    seen: set[str] = set()
    for raw in peers:
        item = normalize_peer_uri(str(raw))
        if item and item not in seen:
            seen.add(item)
            result.append(item)
            if limit is not None and len(result) >= limit:
                break
    return result


def extract_peer_protocol(uri: str) -> str:
    """提取节点协议名称（小写）；无法识别时返回 unknown。"""
    normalized = normalize_peer_uri(uri)
    if "://" not in normalized:
        return "unknown"
    scheme = normalized.split("://", 1)[0].strip().lower()
    return scheme or "unknown"


def strip_peer_protocol(uri: str) -> str:
    """去掉协议前缀，用于表格地址列展示。"""
    normalized = normalize_peer_uri(uri)
    if "://" not in normalized:
        return normalized
    return normalized.split("://", 1)[1]
