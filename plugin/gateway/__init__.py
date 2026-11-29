"""宿主机上游 WebUI 探测与 HTTPS/WSS 鉴权反代网关子包。"""

from .proxy_server import BridgeProxyServer
from .upstream import UpstreamTarget, resolve_webui_upstream

__all__ = [
    "BridgeProxyServer",
    "UpstreamTarget",
    "resolve_webui_upstream",
]
