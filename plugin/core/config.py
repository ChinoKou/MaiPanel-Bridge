"""MaiPanel Bridge 插件配置模型、默认常量与 EasyTier 传输调优 Flag 定义。"""

from typing import Literal

from maibot_sdk import Field, PluginConfigBase
from pydantic import BaseModel, ConfigDict, model_validator
from pydantic import Field as PydanticField

from .schemas import BridgeSettingsDict, CompressAlgo, DefaultProtocol, EncryptionAlgo, TunnelFlagsDict

DEFAULT_OVERLAY_HOST = "10.168.126.1"
DEFAULT_REMOTE_PORT = 18443
DEFAULT_SNI_HOST = "bridge.maipanel.internal"
DEFAULT_PUBLIC_NODES_API_URL = "https://ruixuan.online/uptime/easytierv2/api/nodes?page=1&per_page=100"
DEFAULT_POLL_INTERVAL_MINUTES = 15
DEFAULT_SESSION_TTL_HOURS = 168
LOCKED_POLL_RETRY_COUNT = 2
LOCKED_POLL_RETRY_DELAY_SECONDS = 30

ALLOWED_PROTOCOLS: tuple[DefaultProtocol, ...] = ("tcp", "udp", "wg", "ws", "wss")
ALLOWED_COMPRESS_ALGOS: tuple[CompressAlgo, ...] = ("None", "Zstd", "Lzo")
ALLOWED_ENCRYPTION_ALGOS: tuple[EncryptionAlgo, ...] = ("aes-gcm", "aes-256-gcm", "chacha20")

DEFAULT_PROTO_TO_IDX: dict[str, int] = {name: idx for idx, name in enumerate(ALLOWED_PROTOCOLS)}
COMPRESS_TO_IDX: dict[str, int] = {name: idx for idx, name in enumerate(ALLOWED_COMPRESS_ALGOS)}
ENCRYPT_TO_IDX: dict[str, int] = {name: idx for idx, name in enumerate(ALLOWED_ENCRYPTION_ALGOS)}


class TunnelFlags(BaseModel):
    """EasyTier v2.7.1 传输与穿透调优 Flag（安全基线项由运行器强制锁定）。"""

    model_config = ConfigDict(extra="ignore")

    default_protocol: DefaultProtocol = "tcp"
    mtu: int = PydanticField(default=1380, ge=576, le=65535)
    latency_first: bool = False
    enable_ipv6: bool = True
    multi_thread: bool = True
    enable_kcp_proxy: bool = False
    enable_quic_proxy: bool = False
    enable_udp_fec: bool = False
    enable_udp_fec_kcp: bool = False
    enable_udp_fec_quic: bool = False
    data_compress_algo: CompressAlgo = "None"
    encryption_algorithm: EncryptionAlgo = "aes-gcm"
    disable_p2p: bool = False
    disable_udp_hole_punching: bool = False
    disable_tcp_hole_punching: bool = False
    disable_sym_hole_punching: bool = False

    @model_validator(mode="before")
    @classmethod
    def _normalize_enum_casing(cls, raw: object) -> object:
        if not isinstance(raw, dict):
            return raw
        data = dict(raw)
        proto = data.get("default_protocol")
        if isinstance(proto, str):
            low = proto.strip().lower()
            if low in DEFAULT_PROTO_TO_IDX:
                data["default_protocol"] = low
        compress = data.get("data_compress_algo")
        if isinstance(compress, str):
            mapping = {"none": "None", "zstd": "Zstd", "lzo": "Lzo"}
            mapped = mapping.get(compress.strip().lower())
            if mapped is not None:
                data["data_compress_algo"] = mapped
        encrypt = data.get("encryption_algorithm")
        if isinstance(encrypt, str):
            enc_map = {
                "aes-gcm": "aes-gcm",
                "openssl-aes-gcm": "aes-gcm",
                "aes-256-gcm": "aes-256-gcm",
                "openssl-aes-256-gcm": "aes-256-gcm",
                "chacha20": "chacha20",
                "chacha20-poly1305": "chacha20",
                "openssl-chacha20": "chacha20",
            }
            mapped_enc = enc_map.get(encrypt.strip().lower())
            if mapped_enc is not None:
                data["encryption_algorithm"] = mapped_enc
        return data

    @model_validator(mode="after")
    def _validate_fec_and_proxy(self) -> "TunnelFlags":
        if (self.enable_udp_fec or self.enable_udp_fec_kcp or self.enable_udp_fec_quic) and self.mtu < 640:
            raise ValueError("启用 UDP FEC 前向纠错时，MTU 不能低于 640 字节")
        return self

    def is_default(self) -> bool:
        return self == TunnelFlags()

    def to_dict(self) -> TunnelFlagsDict:
        return {
            "default_protocol": self.default_protocol,
            "mtu": self.mtu,
            "latency_first": self.latency_first,
            "enable_ipv6": self.enable_ipv6,
            "multi_thread": self.multi_thread,
            "enable_kcp_proxy": self.enable_kcp_proxy,
            "enable_quic_proxy": self.enable_quic_proxy,
            "enable_udp_fec": self.enable_udp_fec,
            "enable_udp_fec_kcp": self.enable_udp_fec_kcp,
            "enable_udp_fec_quic": self.enable_udp_fec_quic,
            "data_compress_algo": self.data_compress_algo,
            "encryption_algorithm": self.encryption_algorithm,
            "disable_p2p": self.disable_p2p,
            "disable_udp_hole_punching": self.disable_udp_hole_punching,
            "disable_tcp_hole_punching": self.disable_tcp_hole_punching,
            "disable_sym_hole_punching": self.disable_sym_hole_punching,
        }


class BridgeSettings(BaseModel):
    """全部持久化于 SQLite 并由插件 WebUI 统一管理的业务配置。"""

    model_config = ConfigDict(extra="ignore")

    service_enabled: bool = False
    overlay_ipv4: str = DEFAULT_OVERLAY_HOST
    proxy_port: int = PydanticField(default=DEFAULT_REMOTE_PORT, ge=1, le=65535)
    sni_host: str = DEFAULT_SNI_HOST
    upstream_url: str = ""
    custom_mirror_url: str = ""
    log_level: Literal["ALL", "INFO", "WARN", "ERROR"] = "INFO"
    nodes_poll_enabled: bool = False
    nodes_poll_interval_minutes: int = PydanticField(default=DEFAULT_POLL_INTERVAL_MINUTES, ge=5, le=1440)
    nodes_api_url: str = DEFAULT_PUBLIC_NODES_API_URL
    session_ttl_hours: int = PydanticField(default=DEFAULT_SESSION_TTL_HOURS, ge=1, le=2160)
    tunnel_flags: TunnelFlags = PydanticField(default_factory=TunnelFlags)

    @model_validator(mode="after")
    def _clean_fields(self) -> "BridgeSettings":
        self.overlay_ipv4 = self.overlay_ipv4.strip() or DEFAULT_OVERLAY_HOST
        self.sni_host = self.sni_host.strip() or DEFAULT_SNI_HOST
        self.upstream_url = self.upstream_url.strip()
        self.custom_mirror_url = self.custom_mirror_url.strip()
        self.nodes_api_url = self.nodes_api_url.strip() or DEFAULT_PUBLIC_NODES_API_URL
        return self

    def to_dict(self) -> BridgeSettingsDict:
        return {
            "service_enabled": self.service_enabled,
            "overlay_ipv4": self.overlay_ipv4,
            "proxy_port": self.proxy_port,
            "sni_host": self.sni_host,
            "upstream_url": self.upstream_url,
            "custom_mirror_url": self.custom_mirror_url,
            "log_level": self.log_level,
            "nodes_poll_enabled": self.nodes_poll_enabled,
            "nodes_poll_interval_minutes": self.nodes_poll_interval_minutes,
            "nodes_api_url": self.nodes_api_url,
            "session_ttl_hours": self.session_ttl_hours,
            "tunnel_flags": self.tunnel_flags.to_dict(),
        }


class PluginSectionConfig(PluginConfigBase):
    """插件启用开关与版本号（config.toml 仅保留自动生成的基础字段）。"""

    __ui_label__ = "插件"
    __ui_icon__ = "shield"
    __ui_order__ = 0

    enabled: bool = Field(default=True, description="是否启用 MaiPanel 远程隧道桥")
    config_version: str = Field(default="1.0.0", description="配置版本")


class MaiPanelBridgeConfig(PluginConfigBase):
    """MaiPanel Bridge 插件顶层配置模型；所有业务配置由插件 WebUI 统一维护于 SQLite。"""

    plugin: PluginSectionConfig = Field(default_factory=PluginSectionConfig)
