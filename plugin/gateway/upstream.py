"""宿主机 MaiBot WebUI 上游地址动态推导与本机回环白名单探测。"""

import ipaddress
import os
from collections.abc import Mapping
from dataclasses import dataclass
from urllib.parse import urlsplit


@dataclass(slots=True)
class UpstreamTarget:
    """动态解析得到的 MaiBot WebUI 上游配置。"""

    base_url: str
    source: str
    loopback_allowed: bool = True
    warning: str = ""


def _normalize_host_list(raw: object) -> list[str]:
    if isinstance(raw, str):
        return [item.strip() for item in raw.split(",") if item.strip()]
    if isinstance(raw, (list, tuple)):
        return [str(item).strip() for item in raw if str(item).strip()]
    return []


def _is_loopback_allowed(allowed_ips: object) -> bool:
    entries = _normalize_host_list(allowed_ips)
    if not entries:
        return True
    loopback_v4 = ipaddress.IPv4Address("127.0.0.1")
    for raw in entries:
        item = raw.strip()
        if item in {"*", "0.0.0.0/0", "::/0", "localhost", "127.0.0.1"}:
            return True
        try:
            if "/" in item:
                net = ipaddress.ip_network(item, strict=False)
                if loopback_v4 in net:
                    return True
            else:
                addr = ipaddress.ip_address(item)
                if addr == loopback_v4:
                    return True
        except ValueError:
            continue
    return False


def _is_loopback_hostname(hostname: str) -> bool:
    cleaned = hostname.strip().lower()
    if not cleaned:
        return False
    if cleaned == "localhost":
        return True
    try:
        addr = ipaddress.ip_address(cleaned)
    except ValueError:
        return False
    return addr.is_loopback


def _normalize_override_url(raw_override: str) -> str:
    raw = raw_override.strip()
    parsed = urlsplit(raw)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise ValueError(f"自定义上游地址格式无效：{raw}")
    if parsed.username is not None or parsed.password is not None:
        raise ValueError("自定义上游地址不允许包含用户名或密码")
    if parsed.query or parsed.fragment:
        raise ValueError("自定义上游地址不允许包含查询参数或锚点")
    if parsed.path not in {"", "/"}:
        raise ValueError("自定义上游地址仅允许指定协议、主机与端口，不允许包含路径")
    hostname = parsed.hostname
    if hostname is None or not _is_loopback_hostname(hostname):
        raise ValueError(f"自定义上游地址仅允许本机回环地址（localhost、127.0.0.0/8 或 ::1）：{raw}")
    # 校验端口范围合法性，非法端口由 urlsplit.port 直接抛出 ValueError。
    _ = parsed.port
    return f"{parsed.scheme}://{parsed.netloc}"


def resolve_webui_upstream(
    http_host: object,
    http_port: object,
    allowed_ips: object = None,
    upstream_override: str = "",
    env: Mapping[str, str] | None = None,
) -> UpstreamTarget:
    """按 MaiBot 启动绑定规则动态推导本机 WebUI 上游地址。"""
    override = (upstream_override or "").strip()
    if override:
        normalized = _normalize_override_url(override)
        return UpstreamTarget(base_url=normalized, source="override", loopback_allowed=True)

    env_map: Mapping[str, str] = env if env is not None else os.environ
    env_host = (env_map.get("HTTP_HOST") or env_map.get("WEBUI_HOST") or "").strip()
    hosts = _normalize_host_list(env_host) if env_host else _normalize_host_list(http_host)

    port = 8001
    if isinstance(http_port, int) and not isinstance(http_port, bool):
        port = http_port
    elif isinstance(http_port, str):
        try:
            port = int(http_port.strip())
        except ValueError:
            port = 8001
    if not (1 <= port <= 65535):
        port = 8001

    chosen_host = "127.0.0.1"
    if hosts:
        if any(h in {"0.0.0.0", "127.0.0.1", "localhost"} for h in hosts):
            chosen_host = "127.0.0.1"
        elif all(":" in h for h in hosts):
            chosen_host = "[::1]"
        else:
            first = hosts[0].strip().strip("[]")
            if _is_loopback_hostname(first):
                chosen_host = f"[{first}]" if ":" in first else first
            else:
                chosen_host = "127.0.0.1"

    loopback_ok = _is_loopback_allowed(allowed_ips)
    warning = ""
    if not loopback_ok:
        warning = "检测到 MaiBot 的 webui.allowed_ips 未放行 127.0.0.1，本机反代请求可能被 WebUI 拒绝，请将 127.0.0.1 加入允许列表。"

    return UpstreamTarget(
        base_url=f"http://{chosen_host}:{port}",
        source="auto",
        loopback_allowed=loopback_ok,
        warning=warning,
    )
