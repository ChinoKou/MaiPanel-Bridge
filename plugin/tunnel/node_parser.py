"""EasyTier 国内公共节点条目模型、内建种子列表、上游 JSON 解析与排序纯函数。"""

from dataclasses import dataclass, field

from pydantic import BaseModel, ConfigDict

from ..core.peer_uri import extract_peer_protocol, normalize_peer_uri, strip_peer_protocol
from ..core.schemas import PublicNodeDict
from ..storage.models import PublicNodeRow

DOMESTIC_GROUP_NAME = "国内"


def normalize_tags(raw: list[str] | str | None) -> list[str]:
    """将上游节点标签字段归一化为非空字符串列表。"""
    if raw is None:
        return []
    if isinstance(raw, str):
        return [part.strip() for part in raw.split() if part.strip()]
    return [str(part).strip() for part in raw if str(part).strip()]


def normalize_response_time_ms(raw: int | float | None) -> int | None:
    """将节点响应耗时四舍五入为非负整数毫秒。"""
    if raw is None:
        return None
    val = int(round(raw))
    return val if val >= 0 else None


class _RemoteNodeGroup(BaseModel):
    model_config = ConfigDict(extra="ignore")

    name: str | None = None
    node_ids: list[int] | None = None


class _RemoteNodeEntry(BaseModel):
    model_config = ConfigDict(extra="ignore")

    id: int = 0
    name: str | None = None
    address: str | None = None
    monitor_type: str | None = None
    version: str | None = None
    description: str | None = None
    allow_relay: bool | None = None
    is_online: bool | None = None
    load_available: bool | None = None
    current_connections: int | None = None
    max_connections: int | None = None
    last_response_time: int | float | None = None
    uptime_percentage_24h: float | None = None
    uptime_percentage_30d: float | None = None
    tags: list[str] | str | None = None
    secure_mode: bool | None = None


class _RemoteNodesContainer(BaseModel):
    model_config = ConfigDict(extra="ignore")

    items: list[_RemoteNodeEntry] | None = None


class _RemoteNodesData(BaseModel):
    model_config = ConfigDict(extra="ignore")

    nodes: _RemoteNodesContainer | None = None
    groups: list[_RemoteNodeGroup] | None = None
    server_info: str | None = None


class RemoteNodesResponse(BaseModel):
    """上游 Uptime 节点目录 API 响应结构。"""

    model_config = ConfigDict(extra="ignore")

    data: _RemoteNodesData | None = None


@dataclass(slots=True)
class PublicNodeItem:
    """经过过滤与地址归一后的国内 EasyTier 公共节点条目。"""

    id: int
    name: str
    address: str
    version: str
    description: str
    allow_relay: bool
    is_online: bool
    load_available: bool
    current_connections: int
    max_connections: int
    response_time_ms: int | None = None
    uptime_24h: float | None = None
    uptime_30d: float | None = None
    tags: list[str] = field(default_factory=list)
    secure_mode: bool = False
    original_index: int = 0

    @property
    def load_ratio(self) -> float:
        if not self.load_available or self.max_connections <= 0:
            return 999.0
        return self.current_connections / self.max_connections

    def to_db_row(self) -> PublicNodeRow:
        return PublicNodeRow(
            address=self.address,
            node_id=self.id,
            name=self.name,
            version=self.version,
            description=self.description,
            allow_relay=self.allow_relay,
            is_online=self.is_online,
            load_available=self.load_available,
            current_connections=self.current_connections,
            max_connections=self.max_connections,
            uptime_24h=round(self.uptime_24h, 2) if self.uptime_24h is not None else None,
            uptime_30d=round(self.uptime_30d, 2) if self.uptime_30d is not None else None,
            tags=" ".join(self.tags),
            secure_mode=self.secure_mode,
            original_index=self.original_index,
            response_time_ms=self.response_time_ms,
        )

    def to_dict(self) -> PublicNodeDict:
        return {
            "id": self.id,
            "name": self.name,
            "address": self.address,
            "protocol": extract_peer_protocol(self.address),
            "host_display": strip_peer_protocol(self.address),
            "version": self.version,
            "description": self.description,
            "allow_relay": self.allow_relay,
            "is_online": self.is_online,
            "load_available": self.load_available,
            "current_connections": self.current_connections,
            "max_connections": self.max_connections,
            "load_ratio": round(self.load_ratio, 4) if self.load_available and self.max_connections > 0 else None,
            "response_time_ms": self.response_time_ms,
            "uptime_24h": round(self.uptime_24h, 2) if self.uptime_24h is not None else None,
            "uptime_30d": round(self.uptime_30d, 2) if self.uptime_30d is not None else None,
            "tags": list(self.tags),
            "secure_mode": self.secure_mode,
        }


def sort_nodes(nodes: list[PublicNodeItem]) -> list[PublicNodeItem]:
    """固定按在线且可中转优先排序，并保持上游原始顺序。"""
    return sorted(
        nodes,
        key=lambda n: (
            0 if n.is_online else 1,
            0 if n.allow_relay else 1,
            n.original_index,
        ),
    )


def build_seed_nodes() -> list[PublicNodeItem]:
    """数据库初始化时写入的最新内建国内节点列表；缺失的监测数据均保持为空。"""
    seeds: tuple[tuple[int, str, str, bool, bool], ...] = (
        (4, "tcp://225284.xyz:11010", "刚刚：上海电信 / 可中转", True, True),
        (2, "tcp://easytier.weiai.org.cn:11010", "唯爱-厦门-电信-20m 个人主页：http://onlylove.ltd", True, True),
        (1, "tcp://us01.225284.xyz:11010", "刚刚：云南电信 / 禁中转", False, True),
        (3, "https://et-public.lctn.top", "凉城听暖の节点：云南联通 / 限速5mbps/IP中转", True, True),
        (5, "txt://net.qicwken.top", "Qicwkenの家里云：江西电信移动 / 限速中转", True, True),
        (8, "wss://et-pub.lctn.top", "凉城听暖の节点：EO+ESA / 禁中转", False, True),
        (7, "tcp://et.sumnight.top:11010", "不懂技术的夏夜：上海BGP / 可中转/限速500kb", True, True),
        (6, "wss://bja-etpbc.teleseon.cn", "SuichTEL：北京UCLOUD / 阿里云ESA全球可用区 / 禁中转", False, True),
        (15, "tcp://et-cn-02.kivotos.online:11010", "电獭：杭州阿里云 / 限速中转", True, True),
        (13, "tcp://net.vpspersonxu.xyz:11010", "Ustinian：杭州阿里云 / 禁中转", False, True),
        (12, "wss://et.w0m.top", "百忧解不加氟西汀：杭州阿里云 / 阿里云ESA全球可用区 / 禁中转", False, True),
        (11, "wss://et.chinokou.cn", "ChinoKou：Edgeone全球可用区 / 限速中转", True, True),
        (10, "tcp://183.230.36.171:11010", "Just the Two of Us：重庆移动跨网专线 / 可中转", True, True),
        (9, "tcp://et1.fuis.top:11010", "饭小米：上海火山云 / 可中转", True, True),
        (24, "wss://eo.w0m.top", "百忧解不加氟西汀：枣庄联通云 / edgeone全球可用区 / 限速中转", True, True),
        (14, "tcp://et.basd1.de:11010", "宇智波.希：襄阳电信 / 可中转", True, True),
    )
    items: list[PublicNodeItem] = []
    for idx, (node_id, raw_addr, desc, allow_relay, is_online) in enumerate(seeds):
        normalized = normalize_peer_uri(raw_addr)
        items.append(
            PublicNodeItem(
                id=node_id,
                name=normalized,
                address=normalized,
                version="",
                description=desc,
                allow_relay=allow_relay,
                is_online=is_online,
                load_available=False,
                current_connections=0,
                max_connections=0,
                response_time_ms=None,
                uptime_24h=None,
                uptime_30d=None,
                tags=[],
                secure_mode=False,
                original_index=idx,
            )
        )
    return sort_nodes(items)


def parse_domestic_easytier_nodes(payload: object) -> list[PublicNodeItem]:
    """严格筛选 monitor_type == 'easytier' 且属于国内分组的节点，并对地址做统一归一化。"""
    parsed = RemoteNodesResponse.model_validate(payload)
    data = parsed.data
    if data is None:
        return []
    domestic_ids: set[int] | None = None
    for grp in data.groups or []:
        if (grp.name or "").strip() == DOMESTIC_GROUP_NAME:
            domestic_ids = set(grp.node_ids or [])
            break

    items = data.nodes.items if data.nodes is not None and data.nodes.items is not None else []
    result: list[PublicNodeItem] = []
    seen_addresses: set[str] = set()
    for order_idx, raw in enumerate(items):
        if (raw.monitor_type or "").lower() != "easytier":
            continue
        if domestic_ids is not None and raw.id not in domestic_ids:
            continue
        address = normalize_peer_uri(raw.address or raw.name or "")
        if not address or address in seen_addresses:
            continue
        seen_addresses.add(address)
        display_name = normalize_peer_uri(raw.name or "") or address
        result.append(
            PublicNodeItem(
                id=raw.id,
                name=display_name,
                address=address,
                version=raw.version or "",
                description=raw.description or "",
                allow_relay=bool(raw.allow_relay),
                is_online=bool(raw.is_online),
                load_available=bool(raw.load_available),
                current_connections=raw.current_connections or 0,
                max_connections=raw.max_connections or 0,
                response_time_ms=normalize_response_time_ms(raw.last_response_time),
                uptime_24h=raw.uptime_percentage_24h,
                uptime_30d=raw.uptime_percentage_30d,
                tags=normalize_tags(raw.tags),
                secure_mode=bool(raw.secure_mode),
                original_index=order_idx,
            )
        )
    return sort_nodes(result)
