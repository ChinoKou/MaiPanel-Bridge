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


def resolve_webui_upstream(
    http_host: object,
    http_port: object,
    allowed_ips: object = None,
    upstream_override: str = "",
    env: Mapping[str, str] | None = None,
) -> UpstreamTarget:
    """按 MaiBot 启动绑定规则动态推导本机 WebUI 上游地址。"""
    override = (upstream_override or "").strip().rstrip("/")
    if override:
        parsed = urlsplit(override)
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            raise ValueError(f"自定义上游地址格式无效：{override}")
        return UpstreamTarget(base_url=override, source="override", loopback_allowed=True)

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
            first = hosts[0]
            chosen_host = f"[{first}]" if ":" in first and not first.startswith("[") else first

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
