import {
  Activity,
  ArrowRight,
  GitBranch,
  Grid2x2,
  Network,
  Radio,
  RotateCcw,
  Server,
  ShieldCheck,
  Smartphone,
  X,
} from "lucide-react";
import { AnimatePresence, motion } from "motion/react";
import type { PointerEvent as ReactPointerEvent } from "react";
import { useEffect, useMemo, useRef, useState } from "react";

import { formatBytes, formatNatTypeLabel, formatShortVersion } from "@/lib/format";
import type {
  BridgeOverview,
  RouteKey,
  TopologyEdge,
  TopologyGraph,
  TopologyNode,
  TopologyRoutePath,
} from "@/types/bridge";

interface NetworkTopologyGraphProps {
  overview: BridgeOverview | null;
  onNavigate: (route: RouteKey) => void;
}

type SelectionState = { kind: "node"; id: string } | { kind: "edge"; id: string } | null;
type ViewTab = "graph" | "matrix";

interface Point {
  x: number;
  y: number;
}

interface PositionedNode {
  node: TopologyNode;
  x: number;
  y: number;
  width: number;
  height: number;
}

interface RoutedEdge {
  edge: TopologyEdge;
  source: PositionedNode;
  target: PositionedNode;
  pathD: string;
  labelX: number;
  labelY: number;
}

interface DragState {
  mode: "node" | "pan";
  nodeId: string | null;
  startClientX: number;
  startClientY: number;
  originX: number;
  originY: number;
  moved: boolean;
}

const CANVAS_WIDTH = 920;
const CANVAS_HEIGHT = 420;
const HOST_SIZE = { width: 136, height: 48 };
const CLIENT_SIZE = { width: 136, height: 48 };
const RELAY_SIZE = { width: 128, height: 42 };
const HIGH_LOSS_RATE = 0.05;

function formatLatencyValue(latencyMs: number | null): string {
  if (latencyMs === null || !Number.isFinite(latencyMs)) return "-";
  if (latencyMs >= 100) return String(Math.round(latencyMs));
  return latencyMs.toFixed(1).replace(/\.0$/, "");
}

function formatLatencyText(latencyMs: number | null): string {
  const val = formatLatencyValue(latencyMs);
  return val === "-" ? "-" : `${val} ms`;
}

function formatLossText(lossRate: number | null): string {
  if (lossRate === null || !Number.isFinite(lossRate)) return "-";
  const pct = lossRate * 100;
  if (pct <= 0) return "0%";
  if (pct < 0.1) return "<0.1%";
  return `${pct.toFixed(1).replace(/\.0$/, "")}%`;
}

function truncateText(text: string, maxChars: number): string {
  const trimmed = text.trim();
  if (trimmed.length <= maxChars) return trimmed;
  return `${trimmed.slice(0, Math.max(1, maxChars - 1))}…`;
}

function estimateTextWidth(text: string, fontSize: number): number {
  let units = 0;
  for (const ch of text) {
    units += ch.charCodeAt(0) > 255 ? 1.0 : 0.62;
  }
  return units * fontSize;
}

function latencyTierColor(latencyMs: number | null): string {
  if (latencyMs === null || !Number.isFinite(latencyMs)) return "var(--mpb-muted)";
  if (latencyMs < 30) return "var(--mpb-lat-1)";
  if (latencyMs < 80) return "var(--mpb-lat-2)";
  if (latencyMs < 150) return "var(--mpb-lat-3)";
  if (latencyMs < 300) return "var(--mpb-lat-4)";
  return "var(--mpb-lat-5)";
}

function edgeStrokeColor(edge: TopologyEdge): string {
  if (edge.kind === "connector_pending") {
    return edge.metrics_source === "connector" ? "var(--mpb-amber)" : "var(--mpb-danger)";
  }
  if (edge.loss_rate !== null && edge.loss_rate >= 0.2) {
    return "var(--mpb-lat-5)";
  }
  if (edge.latency_ms !== null && Number.isFinite(edge.latency_ms)) {
    return latencyTierColor(edge.latency_ms);
  }
  if (edge.kind === "p2p_direct") return "var(--mpb-ok)";
  if (edge.is_active_path) return "var(--mpb-primary)";
  return "var(--mpb-muted)";
}

function edgeMetricsSourceLabel(source: TopologyEdge["metrics_source"]): string {
  if (source === "host_direct") return "宿主机直采";
  if (source === "client_report") return "客户端上报";
  if (source === "peer_center_only") return "PeerCenter 邻接表";
  return "连接器状态";
}

function nodeSourceLabel(source: TopologyNode["telemetry_source"]): string {
  if (source === "host_cli") return "宿主机 CLI";
  if (source === "client_report") return "客户端遥测";
  if (source === "peer_center") return "PeerCenter 发现";
  return "连接器配置";
}

function nodeRoleLabel(role: TopologyNode["role"]): string {
  if (role === "host") return "本机网关";
  if (role === "relay") return "中转节点";
  return "已连入设备";
}

function edgeKindLabel(kind: TopologyEdge["kind"]): string {
  if (kind === "p2p_direct") return "P2P 直连";
  if (kind === "relay_link") return "中转链路";
  if (kind === "client_mesh") return "设备直连";
  return "待连连接器";
}

function statusMeta(status: TopologyNode["status"]): { label: string; color: string } {
  if (status === "online") return { label: "在线", color: "var(--mpb-ok)" };
  if (status === "connecting") return { label: "连接中", color: "var(--mpb-amber)" };
  return { label: "已断开", color: "var(--mpb-danger)" };
}

function formatProtocolShort(protocols: string[]): string {
  if (protocols.length === 0) return "";
  return protocols
    .slice(0, 2)
    .map((item) => item.toUpperCase())
    .join("/");
}

function hasAsymmetricLatency(edge: TopologyEdge): boolean {
  if (edge.forward_latency_ms === null || edge.reverse_latency_ms === null) return false;
  return Math.abs(edge.forward_latency_ms - edge.reverse_latency_ms) >= 6;
}

interface EdgeBadgeToken {
  key: string;
  text: string;
  color: string;
  bgColor: string | null;
  bold: boolean;
}

function protocolAccentVar(proto: string): string {
  const key = proto.trim().toLowerCase();
  if (key === "tcp" || key.endsWith("-tcp")) return "var(--mpb-proto-tcp)";
  if (key === "udp" || key.endsWith("-udp")) return "var(--mpb-proto-udp)";
  if (key === "wss") return "var(--mpb-proto-wss)";
  if (key === "ws") return "var(--mpb-proto-ws)";
  if (key === "wg") return "var(--mpb-proto-wg)";
  if (key.includes("txt")) return "var(--mpb-proto-txt)";
  if (key.startsWith("https")) return "var(--mpb-proto-https)";
  return "var(--mpb-muted)";
}

function buildEdgeBadges(edge: TopologyEdge, detailed: boolean): EdgeBadgeToken[] {
  if (edge.kind === "connector_pending") {
    return [
      {
        key: "pending",
        text: "待连通",
        color: "var(--mpb-amber)",
        bgColor: "var(--mpb-amber-soft)",
        bold: true,
      },
    ];
  }

  const tokens: EdgeBadgeToken[] = [];

  if (detailed && edge.kind === "p2p_direct") {
    tokens.push({
      key: "p2p",
      text: "P2P",
      color: "var(--mpb-ok)",
      bgColor: "var(--mpb-ok-soft)",
      bold: true,
    });
  } else if (detailed && edge.kind === "client_mesh") {
    tokens.push({
      key: "mesh",
      text: "直连",
      color: "var(--mpb-info)",
      bgColor: "var(--mpb-info-soft)",
      bold: true,
    });
  }

  if (edge.protocols.length > 0) {
    const shownProtos = edge.protocols.slice(0, detailed ? 2 : 1);
    shownProtos.forEach((proto, index) => {
      const color = protocolAccentVar(proto);
      tokens.push({
        key: `proto-${proto}-${index}`,
        text: proto.toUpperCase(),
        color,
        bgColor: `color-mix(in srgb, ${color} 15%, transparent)`,
        bold: true,
      });
    });
  } else if (detailed && edge.is_active_path && edge.kind === "relay_link") {
    tokens.push({
      key: "relay",
      text: "中转",
      color: "var(--mpb-primary)",
      bgColor: "var(--mpb-primary-soft)",
      bold: true,
    });
  }

  if (
    edge.loss_rate !== null &&
    Number.isFinite(edge.loss_rate) &&
    edge.loss_rate > 0.005 &&
    (detailed || edge.loss_rate >= HIGH_LOSS_RATE)
  ) {
    const severe = edge.loss_rate >= 0.15;
    tokens.push({
      key: "loss",
      text: `丢包 ${formatLossText(edge.loss_rate)}`,
      color: severe ? "var(--mpb-danger)" : "var(--mpb-amber)",
      bgColor: severe ? "var(--mpb-danger-soft)" : "var(--mpb-amber-soft)",
      bold: true,
    });
  }

  if (detailed && edge.fec_active) {
    tokens.push({
      key: "fec",
      text: "FEC",
      color: "var(--mpb-ok)",
      bgColor: "var(--mpb-ok-soft)",
      bold: true,
    });
  }

  if (edge.latency_ms !== null && Number.isFinite(edge.latency_ms)) {
    const latText =
      detailed && hasAsymmetricLatency(edge)
        ? `${formatLatencyValue(edge.forward_latency_ms)}/${formatLatencyValue(edge.reverse_latency_ms)}ms`
        : `${formatLatencyValue(edge.latency_ms)}ms`;
    tokens.push({
      key: "latency",
      text: latText,
      color: latencyTierColor(edge.latency_ms),
      bgColor: null,
      bold: true,
    });
  }

  if (tokens.length === 0) {
    tokens.push({
      key: "fallback",
      text: edgeKindLabel(edge.kind),
      color: "var(--mpb-muted)",
      bgColor: null,
      bold: false,
    });
  }

  return tokens;
}

function sizeForRole(role: TopologyNode["role"]): { width: number; height: number } {
  if (role === "host") return HOST_SIZE;
  if (role === "client") return CLIENT_SIZE;
  return RELAY_SIZE;
}

/**
 * 开放式辐射初始布局：
 * - 宿主机与设备之间保留无遮挡的中央直达走廊，确保 P2P 直连线干净通透；
 * - 中转节点均匀分布在上下两个弧形轨道，避免竖列堆积挡住主廊；
 * - 仅存在宿主机与中转节点时，宿主机居中、其余节点呈完整椭圆环展开。
 */
function computeInitialPositions(nodes: TopologyNode[]): Map<string, Point> {
  const positions = new Map<string, Point>();
  const hostNodes = nodes.filter((item) => item.role === "host");
  const clientNodes = nodes.filter((item) => item.role === "client");
  const relayNodes = nodes.filter((item) => item.role === "relay");

  const cx = CANVAS_WIDTH / 2;
  const cy = CANVAS_HEIGHT / 2;

  if (clientNodes.length === 0) {
    // 仅有宿主机与中转节点：宿主机居中，中转节点环形围绕。
    hostNodes.forEach((node) => positions.set(node.id, { x: cx, y: cy }));
    const total = relayNodes.length;
    const rx = total <= 3 ? 250 : 300;
    const ry = total <= 3 ? 135 : 152;
    relayNodes.forEach((node, idx) => {
      const angle = -Math.PI / 2 + (idx * Math.PI * 2) / Math.max(1, total);
      positions.set(node.id, {
        x: cx + Math.cos(angle) * rx,
        y: cy + Math.sin(angle) * ry,
      });
    });
    return positions;
  }

  // 宿主机居左中，设备分布于右弧，两者之间留出完全清空的直通走廊。
  const hostX = relayNodes.length > 0 ? 156 : 230;
  hostNodes.forEach((node, idx) => {
    positions.set(node.id, { x: hostX, y: cy + idx * 72 });
  });

  if (clientNodes.length === 1) {
    positions.set(clientNodes[0].id, {
      x: relayNodes.length > 0 ? CANVAS_WIDTH - 156 : CANVAS_WIDTH - 230,
      y: cy,
    });
  } else {
    const spread = Math.min(250, (clientNodes.length - 1) * 76);
    const startY = cy - spread / 2;
    clientNodes.forEach((node, idx) => {
      const ratio = clientNodes.length > 1 ? idx / (clientNodes.length - 1) : 0.5;
      const arcOffset = Math.sin(ratio * Math.PI) * 38;
      positions.set(node.id, {
        x: CANVAS_WIDTH - 172 + arcOffset,
        y: startY + idx * (spread / Math.max(1, clientNodes.length - 1)),
      });
    });
  }

  // 中转节点上下交错排布于开阔的双弧轨道，不进入中央主廊。
  const upperRelays: TopologyNode[] = [];
  const lowerRelays: TopologyNode[] = [];
  relayNodes.forEach((node, idx) => {
    if (idx % 2 === 0) {
      upperRelays.push(node);
    } else {
      lowerRelays.push(node);
    }
  });

  const placeArcBand = (band: TopologyNode[], isUpper: boolean) => {
    if (band.length === 0) return;
    const minX = band.length === 1 ? cx : 326;
    const maxX = band.length === 1 ? cx : CANVAS_WIDTH - 326;
    const baseY = isUpper ? 78 : CANVAS_HEIGHT - 78;
    band.forEach((node, idx) => {
      const t = band.length === 1 ? 0.5 : idx / (band.length - 1);
      const x = minX + (maxX - minX) * t;
      // 两端略微向内收弧，形成优雅椭圆包络。
      const edgeDrop = band.length > 2 ? Math.abs(t - 0.5) * 44 : 0;
      const y = isUpper ? baseY + edgeDrop : baseY - edgeDrop;
      positions.set(node.id, { x, y });
    });
  };

  placeArcBand(upperRelays, true);
  placeArcBand(lowerRelays, false);

  return positions;
}

/** 计算从矩形中心射向目标点时与矩形边界（外扩 pad）的精确交点。 */
function rectEdgeAnchor(
  center: Point,
  towards: Point,
  width: number,
  height: number,
  pad: number,
): Point {
  const dx = towards.x - center.x;
  const dy = towards.y - center.y;
  if (Math.abs(dx) < 0.001 && Math.abs(dy) < 0.001) {
    return center;
  }
  const hw = width / 2 + pad;
  const hh = height / 2 + pad;
  const tx = Math.abs(dx) > 0.001 ? hw / Math.abs(dx) : Number.POSITIVE_INFINITY;
  const ty = Math.abs(dy) > 0.001 ? hh / Math.abs(dy) : Number.POSITIVE_INFINITY;
  const t = Math.min(tx, ty);
  return {
    x: center.x + dx * t,
    y: center.y + dy * t,
  };
}

function quadPoint(p0: Point, ctrl: Point, p2: Point, t: number): Point {
  const inv = 1 - t;
  return {
    x: inv * inv * p0.x + 2 * inv * t * ctrl.x + t * t * p2.x,
    y: inv * inv * p0.y + 2 * inv * t * ctrl.y + t * t * p2.y,
  };
}

function curveHitsOtherNode(p0: Point, ctrl: Point, p2: Point, others: PositionedNode[]): boolean {
  for (let step = 1; step <= 7; step += 1) {
    const pt = quadPoint(p0, ctrl, p2, step / 8);
    for (const node of others) {
      if (
        Math.abs(pt.x - node.x) < node.width / 2 + 12 &&
        Math.abs(pt.y - node.y) < node.height / 2 + 10
      ) {
        return true;
      }
    }
  }
  return false;
}

function routeEdges(edges: TopologyEdge[], positionedNodes: PositionedNode[]): RoutedEdge[] {
  const nodeMap = new Map<string, PositionedNode>();
  for (const item of positionedNodes) {
    nodeMap.set(item.node.id, item);
  }

  const routed: RoutedEdge[] = [];
  edges.forEach((edge, idx) => {
    const rawA = nodeMap.get(edge.source);
    const rawB = nodeMap.get(edge.target);
    if (!rawA || !rawB) return;

    // 统一从左到右（同横坐标时从上到下）保证流光粒子视觉方向一致。
    const [src, dst] =
      rawA.x < rawB.x || (Math.abs(rawA.x - rawB.x) < 1 && rawA.y <= rawB.y)
        ? [rawA, rawB]
        : [rawB, rawA];

    const dx = dst.x - src.x;
    const dy = dst.y - src.y;
    const dist = Math.hypot(dx, dy) || 1;
    const nx = -dy / dist;
    const ny = dx / dist;
    const midX = (src.x + dst.x) / 2;
    const midY = (src.y + dst.y) / 2;

    const others = positionedNodes.filter(
      (item) => item.node.id !== src.node.id && item.node.id !== dst.node.id,
    );

    // 尝试一组逐步增大的法向弯曲偏移，优先选择轻盈柔和且不穿透任何节点卡片的曲线。
    const baseSign = idx % 2 === 0 ? 1 : -1;
    const defaultBend = edge.kind === "p2p_direct" ? 0 : Math.min(26, dist * 0.08) * baseSign;
    const candidates = [
      defaultBend,
      -defaultBend,
      46 * baseSign,
      -46 * baseSign,
      82 * baseSign,
      -82 * baseSign,
      120 * baseSign,
      -120 * baseSign,
      160 * baseSign,
      -160 * baseSign,
    ];

    let chosenCtrl: Point = { x: midX + nx * defaultBend, y: midY + ny * defaultBend };
    let chosenStart = rectEdgeAnchor(src, chosenCtrl, src.width, src.height, 0);
    let chosenEnd = rectEdgeAnchor(dst, chosenCtrl, dst.width, dst.height, 0);

    for (const bend of candidates) {
      const ctrl = { x: midX + nx * bend, y: midY + ny * bend };
      const start = rectEdgeAnchor(src, ctrl, src.width, src.height, 0);
      const end = rectEdgeAnchor(dst, ctrl, dst.width, dst.height, 0);
      if (!curveHitsOtherNode(start, ctrl, end, others)) {
        chosenCtrl = ctrl;
        chosenStart = start;
        chosenEnd = end;
        break;
      }
    }

    const pathD = `M ${chosenStart.x.toFixed(1)} ${chosenStart.y.toFixed(1)} Q ${chosenCtrl.x.toFixed(1)} ${chosenCtrl.y.toFixed(1)} ${chosenEnd.x.toFixed(1)} ${chosenEnd.y.toFixed(1)}`;
    const midPt = quadPoint(chosenStart, chosenCtrl, chosenEnd, 0.5);

    routed.push({
      edge,
      source: src,
      target: dst,
      pathD,
      labelX: midPt.x,
      labelY: midPt.y,
    });
  });

  // 轻量避免邻近边标签重叠。
  const placed: Point[] = [];
  for (const item of routed) {
    let lx = item.labelX;
    let ly = item.labelY;
    for (let attempt = 0; attempt < 5; attempt += 1) {
      const hits = placed.some((prev) => Math.abs(prev.x - lx) < 62 && Math.abs(prev.y - ly) < 18);
      if (!hits) break;
      ly += attempt % 2 === 0 ? -18 : 18;
    }
    item.labelX = lx;
    item.labelY = ly;
    placed.push({ x: lx, y: ly });
  }

  return routed;
}

function InspectorRouteChain({
  route,
  nodeMap,
  onSelectNode,
}: {
  route: TopologyRoutePath;
  nodeMap: Map<string, TopologyNode>;
  onSelectNode: (nodeId: string) => void;
}) {
  const renderHops = (hopIds: string[]) => (
    <div className="flex flex-wrap items-center gap-1">
      {hopIds.map((hopId, index) => {
        const node = nodeMap.get(hopId);
        const label = node?.label ?? hopId;
        return (
          <span key={`${hopId}-${index}`} className="inline-flex items-center gap-1">
            {index > 0 ? (
              <ArrowRight className="h-3 w-3 opacity-60" style={{ color: "var(--mpb-muted)" }} />
            ) : null}
            <button
              type="button"
              onClick={() => onSelectNode(hopId)}
              className="cursor-pointer rounded border px-1.5 py-0.5 text-[11px] font-medium transition hover:opacity-85"
              style={{
                background: "var(--mpb-card)",
                borderColor: "var(--mpb-border)",
                color: "var(--mpb-fg)",
              }}
            >
              {label}
            </button>
          </span>
        );
      })}
    </div>
  );

  const hasAltLatencyPath =
    route.latency_first_hop_node_ids.length > 0 &&
    route.latency_first_hop_node_ids.join("|") !== route.hop_node_ids.join("|");

  return (
    <div
      className="flex flex-col gap-2 rounded-lg border p-3"
      style={{ background: "var(--mpb-card-soft)", borderColor: "var(--mpb-border)" }}
    >
      <div className="flex flex-wrap items-center justify-between gap-2 text-[11.5px]">
        <span className="inline-flex items-center gap-1.5 font-semibold">
          <GitBranch className="h-3.5 w-3.5" style={{ color: "var(--mpb-primary)" }} />
          <span>宿主机至该节点的当前路径</span>
        </span>
        <span className="font-mono tabular-nums" style={{ color: "var(--mpb-muted)" }}>
          {route.mode === "p2p" ? "P2P 直连" : `中转 · ${route.cost} 跳`} ·{" "}
          {formatLatencyText(route.path_latency_ms)}
        </span>
      </div>
      {renderHops(route.hop_node_ids)}

      {hasAltLatencyPath ? (
        <div className="mt-1 border-t pt-2" style={{ borderColor: "var(--mpb-border)" }}>
          <div className="mb-1.5 flex flex-wrap items-center justify-between gap-2 text-[11px]">
            <span style={{ color: "var(--mpb-muted)" }}>延迟优先备选路径</span>
            <span className="font-mono tabular-nums" style={{ color: "var(--mpb-info)" }}>
              {route.latency_first_cost !== null ? `${route.latency_first_cost} 跳 · ` : ""}
              {formatLatencyText(route.latency_first_ms)}
            </span>
          </div>
          {renderHops(route.latency_first_hop_node_ids)}
        </div>
      ) : null}
    </div>
  );
}

function LatencyMatrixTable({
  nodes,
  edges,
  onSelectEdge,
}: {
  nodes: TopologyNode[];
  edges: TopologyEdge[];
  onSelectEdge: (edgeId: string) => void;
}) {
  const edgeLookup = useMemo(() => {
    const map = new Map<string, TopologyEdge>();
    for (const edge of edges) {
      map.set(`${edge.source}->${edge.target}`, edge);
      map.set(`${edge.target}->${edge.source}`, edge);
    }
    return map;
  }, [edges]);

  const onlineNodes = useMemo(() => nodes.filter((item) => item.status === "online"), [nodes]);

  if (onlineNodes.length < 2) {
    return (
      <div
        className="rounded-xl border px-4 py-6 text-center text-xs"
        style={{
          background: "var(--mpb-card-soft)",
          borderColor: "var(--mpb-border)",
          color: "var(--mpb-muted)",
        }}
      >
        在线节点不足 2 个，暂无法构建直连延迟矩阵
      </div>
    );
  }

  return (
    <div
      className="overflow-x-auto rounded-xl border"
      style={{ background: "var(--mpb-card)", borderColor: "var(--mpb-border)" }}
    >
      <table className="w-full border-collapse text-xs">
        <thead>
          <tr
            className="border-b"
            style={{ background: "var(--mpb-card-soft)", borderColor: "var(--mpb-border)" }}
          >
            <th className="px-3 py-2 text-left font-semibold" style={{ color: "var(--mpb-muted)" }}>
              源节点 \ 目标节点
            </th>
            {onlineNodes.map((col) => (
              <th key={col.id} className="px-3 py-2 text-center font-semibold">
                <div className="truncate">{truncateText(col.label, 14)}</div>
                <div
                  className="font-mono text-[10px] font-normal"
                  style={{ color: "var(--mpb-muted)" }}
                >
                  {col.ipv4 || nodeRoleLabel(col.role)}
                </div>
              </th>
            ))}
          </tr>
        </thead>
        <tbody className="divide-y" style={{ borderColor: "var(--mpb-border)" }}>
          {onlineNodes.map((row) => (
            <tr key={row.id} style={{ borderColor: "var(--mpb-border)" }}>
              <td className="px-3 py-2 font-semibold">
                <div className="flex items-center gap-1.5">
                  <span
                    className="h-1.5 w-1.5 shrink-0 rounded-full"
                    style={{
                      background:
                        row.role === "host"
                          ? "var(--mpb-primary)"
                          : row.role === "client"
                            ? "var(--mpb-ok)"
                            : "var(--mpb-amber)",
                    }}
                  />
                  <span className="truncate">{truncateText(row.label, 16)}</span>
                </div>
                <div
                  className="pl-3 font-mono text-[10px] font-normal"
                  style={{ color: "var(--mpb-muted)" }}
                >
                  {row.ipv4 || nodeRoleLabel(row.role)}
                </div>
              </td>
              {onlineNodes.map((col) => {
                if (row.id === col.id) {
                  return (
                    <td
                      key={col.id}
                      className="px-3 py-2 text-center font-mono"
                      style={{ color: "var(--mpb-muted)" }}
                    >
                      ·
                    </td>
                  );
                }
                const edge = edgeLookup.get(`${row.id}->${col.id}`);
                if (!edge) {
                  return (
                    <td
                      key={col.id}
                      className="px-3 py-2 text-center font-mono opacity-40"
                      style={{ color: "var(--mpb-muted)" }}
                    >
                      -
                    </td>
                  );
                }
                const dirLat =
                  edge.source === row.id
                    ? (edge.forward_latency_ms ?? edge.latency_ms)
                    : (edge.reverse_latency_ms ?? edge.latency_ms);
                const color = latencyTierColor(dirLat);
                const protoShort = formatProtocolShort(edge.protocols);
                const asym = hasAsymmetricLatency(edge);

                return (
                  <td key={col.id} className="px-2 py-1.5 text-center">
                    <button
                      type="button"
                      onClick={() => onSelectEdge(edge.id)}
                      title={`${row.label} → ${col.label} · ${edgeKindLabel(edge.kind)}${protoShort ? ` · ${protoShort}` : ""}`}
                      className="inline-flex min-w-[54px] cursor-pointer flex-col items-center rounded-md border px-2 py-1 font-mono transition hover:opacity-85"
                      style={{
                        background: edge.is_active_path
                          ? "color-mix(in srgb, var(--mpb-primary) 8%, var(--mpb-card-soft))"
                          : "var(--mpb-card-soft)",
                        borderColor: asym ? "var(--mpb-amber-border)" : "var(--mpb-border)",
                      }}
                    >
                      <span className="text-[12px] font-semibold tabular-nums" style={{ color }}>
                        {formatLatencyValue(dirLat)}
                      </span>
                      {protoShort ||
                      (edge.loss_rate !== null && edge.loss_rate >= HIGH_LOSS_RATE) ? (
                        <span
                          className="text-[9px] leading-tight"
                          style={{ color: "var(--mpb-muted)" }}
                        >
                          {edge.loss_rate !== null && edge.loss_rate >= HIGH_LOSS_RATE
                            ? `丢${formatLossText(edge.loss_rate)}`
                            : truncateText(protoShort, 10)}
                        </span>
                      ) : null}
                    </button>
                  </td>
                );
              })}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function NetworkTopologyGraph({ overview, onNavigate }: NetworkTopologyGraphProps) {
  const [viewTab, setViewTab] = useState<ViewTab>("graph");
  const [onlyActivePaths, setOnlyActivePaths] = useState(false);
  const [showPendingConnectors, setShowPendingConnectors] = useState(true);
  const [hoveredNodeId, setHoveredNodeId] = useState<string | null>(null);
  const [hoveredEdgeId, setHoveredEdgeId] = useState<string | null>(null);
  const [selection, setSelection] = useState<SelectionState>(null);

  const [nodeOverrides, setNodeOverrides] = useState<Record<string, Point>>({});
  const [viewport, setViewport] = useState<{ x: number; y: number; scale: number }>({
    x: 0,
    y: 0,
    scale: 1,
  });
  const [nowSec, setNowSec] = useState(() => Math.floor(Date.now() / 1000));

  const svgRef = useRef<SVGSVGElement | null>(null);
  const dragRef = useRef<DragState | null>(null);
  const suppressClickRef = useRef(false);

  const running = overview?.state === "running";
  const telemetry = overview?.telemetry;
  const topology: TopologyGraph | undefined = telemetry?.topology;
  const showGraphCanvas =
    running && viewTab === "graph" && Boolean(topology?.available && topology.nodes.length > 0);

  useEffect(() => {
    if (!running) return;
    const timer = window.setInterval(() => setNowSec(Math.floor(Date.now() / 1000)), 1000);
    return () => window.clearInterval(timer);
  }, [running]);

  // 绑定非被动 wheel 监听：指针位于拓扑画布内时直接缩放，不触发页面滚动或浏览器缩放。
  useEffect(() => {
    if (!showGraphCanvas) return;
    const svg = svgRef.current;
    if (!svg) return;

    const handleWheel = (event: WheelEvent) => {
      event.preventDefault();
      event.stopPropagation();
      const rect = svg.getBoundingClientRect();
      if (rect.width <= 0 || rect.height <= 0) return;
      const pointerX = ((event.clientX - rect.left) / rect.width) * CANVAS_WIDTH;
      const pointerY = ((event.clientY - rect.top) / rect.height) * CANVAS_HEIGHT;
      const factor = event.deltaY < 0 ? 1.12 : 0.89;
      setViewport((prev) => {
        const nextScale = Math.max(0.55, Math.min(2.2, Number((prev.scale * factor).toFixed(3))));
        const worldX = (pointerX - prev.x) / prev.scale;
        const worldY = (pointerY - prev.y) / prev.scale;
        return {
          scale: nextScale,
          x: pointerX - worldX * nextScale,
          y: pointerY - worldY * nextScale,
        };
      });
    };

    svg.addEventListener("wheel", handleWheel, { passive: false });
    return () => {
      svg.removeEventListener("wheel", handleWheel);
    };
  }, [showGraphCanvas]);

  const fullNodeMap = useMemo(() => {
    const map = new Map<string, TopologyNode>();
    for (const node of topology?.nodes ?? []) {
      map.set(node.id, node);
    }
    return map;
  }, [topology?.nodes]);

  const routeByTargetId = useMemo(() => {
    const map = new Map<string, TopologyRoutePath>();
    for (const route of topology?.routes ?? []) {
      map.set(route.target_node_id, route);
    }
    return map;
  }, [topology?.routes]);

  const pendingNodeCount = useMemo(
    () => (topology?.nodes ?? []).filter((item) => item.status !== "online").length,
    [topology?.nodes],
  );

  const filteredData = useMemo(() => {
    const rawNodes = topology?.nodes ?? [];
    const rawEdges = topology?.edges ?? [];

    const visibleEdges = rawEdges.filter((edge) => {
      if (!showPendingConnectors && edge.kind === "connector_pending") return false;
      if (onlyActivePaths && !edge.is_active_path) return false;
      return true;
    });

    const referencedIds = new Set<string>();
    for (const edge of visibleEdges) {
      referencedIds.add(edge.source);
      referencedIds.add(edge.target);
    }

    const visibleNodes = rawNodes.filter((node) => {
      if (node.role === "host") return true;
      if (!showPendingConnectors && node.status !== "online") return false;
      if (onlyActivePaths && node.role === "relay" && !referencedIds.has(node.id)) {
        return false;
      }
      return true;
    });

    const visibleSet = new Set(visibleNodes.map((item) => item.id));
    const finalEdges = visibleEdges.filter(
      (edge) => visibleSet.has(edge.source) && visibleSet.has(edge.target),
    );
    return { nodes: visibleNodes, edges: finalEdges };
  }, [topology?.nodes, topology?.edges, onlyActivePaths, showPendingConnectors]);

  const initialPositions = useMemo(
    () => computeInitialPositions(filteredData.nodes),
    [filteredData.nodes],
  );

  const positionedNodes = useMemo<PositionedNode[]>(() => {
    return filteredData.nodes.map((node) => {
      const base = initialPositions.get(node.id) ?? { x: CANVAS_WIDTH / 2, y: CANVAS_HEIGHT / 2 };
      const override = nodeOverrides[node.id];
      const { width, height } = sizeForRole(node.role);
      return {
        node,
        x: override ? override.x : base.x,
        y: override ? override.y : base.y,
        width,
        height,
      };
    });
  }, [filteredData.nodes, initialPositions, nodeOverrides]);

  const routedEdges = useMemo(
    () => routeEdges(filteredData.edges, positionedNodes),
    [filteredData.edges, positionedNodes],
  );

  const activeRelayIds = useMemo(() => {
    const ids = new Set<string>();
    for (const edge of filteredData.edges) {
      if (!edge.is_active_path) continue;
      ids.add(edge.source);
      ids.add(edge.target);
    }
    return ids;
  }, [filteredData.edges]);

  const activeFocusNodeId = hoveredNodeId ?? (selection?.kind === "node" ? selection.id : null);
  const activeFocusEdgeId = hoveredEdgeId ?? (selection?.kind === "edge" ? selection.id : null);

  const highlightedSets = useMemo(() => {
    if (!activeFocusNodeId && !activeFocusEdgeId) return null;

    const nodes = new Set<string>();
    const edges = new Set<string>();
    if (activeFocusEdgeId) {
      const targetEdge = routedEdges.find((item) => item.edge.id === activeFocusEdgeId);
      if (targetEdge) {
        edges.add(targetEdge.edge.id);
        nodes.add(targetEdge.edge.source);
        nodes.add(targetEdge.edge.target);
      }
    }
    if (activeFocusNodeId) {
      nodes.add(activeFocusNodeId);
      for (const item of routedEdges) {
        if (item.edge.source === activeFocusNodeId || item.edge.target === activeFocusNodeId) {
          edges.add(item.edge.id);
          nodes.add(item.edge.source);
          nodes.add(item.edge.target);
        }
      }
    }
    return { nodes, edges };
  }, [activeFocusNodeId, activeFocusEdgeId, routedEdges]);

  const selectedNode = selection?.kind === "node" ? (fullNodeMap.get(selection.id) ?? null) : null;
  const selectedEdge =
    selection?.kind === "edge"
      ? ((topology?.edges ?? []).find((item) => item.id === selection.id) ?? null)
      : null;

  const relatedEdgesForSelectedNode = useMemo(() => {
    if (!selectedNode) return [];
    return (topology?.edges ?? []).filter(
      (edge) => edge.source === selectedNode.id || edge.target === selectedNode.id,
    );
  }, [selectedNode, topology?.edges]);

  if (!running) {
    return null;
  }

  const clientDeltaToLogical = (dxClient: number, dyClient: number): Point => {
    const svg = svgRef.current;
    if (!svg) return { x: dxClient, y: dyClient };
    const rect = svg.getBoundingClientRect();
    if (rect.width <= 0 || rect.height <= 0) return { x: dxClient, y: dyClient };
    const ratioX = CANVAS_WIDTH / rect.width;
    const ratioY = CANVAS_HEIGHT / rect.height;
    return {
      x: (dxClient * ratioX) / viewport.scale,
      y: (dyClient * ratioY) / viewport.scale,
    };
  };

  const handleCanvasPointerDown = (event: ReactPointerEvent<SVGSVGElement>) => {
    if (event.button !== 0) return;
    suppressClickRef.current = false;
    dragRef.current = {
      mode: "pan",
      nodeId: null,
      startClientX: event.clientX,
      startClientY: event.clientY,
      originX: viewport.x,
      originY: viewport.y,
      moved: false,
    };
    event.currentTarget.setPointerCapture(event.pointerId);
  };

  const handleNodePointerDown = (event: ReactPointerEvent<SVGGElement>, item: PositionedNode) => {
    if (event.button !== 0) return;
    event.stopPropagation();
    suppressClickRef.current = false;
    dragRef.current = {
      mode: "node",
      nodeId: item.node.id,
      startClientX: event.clientX,
      startClientY: event.clientY,
      originX: item.x,
      originY: item.y,
      moved: false,
    };
    svgRef.current?.setPointerCapture(event.pointerId);
  };

  const handleCanvasPointerMove = (event: ReactPointerEvent<SVGSVGElement>) => {
    const drag = dragRef.current;
    if (!drag) return;
    const dxRaw = event.clientX - drag.startClientX;
    const dyRaw = event.clientY - drag.startClientY;
    if (!drag.moved && Math.hypot(dxRaw, dyRaw) >= 4) {
      drag.moved = true;
      suppressClickRef.current = true;
    }
    if (!drag.moved) return;

    if (drag.mode === "node" && drag.nodeId) {
      const delta = clientDeltaToLogical(dxRaw, dyRaw);
      const nextX = drag.originX + delta.x;
      const nextY = drag.originY + delta.y;
      const targetId = drag.nodeId;
      setNodeOverrides((prev) => ({ ...prev, [targetId]: { x: nextX, y: nextY } }));
    } else if (drag.mode === "pan") {
      const svg = svgRef.current;
      if (!svg) return;
      const rect = svg.getBoundingClientRect();
      if (rect.width <= 0 || rect.height <= 0) return;
      const ratioX = CANVAS_WIDTH / rect.width;
      const ratioY = CANVAS_HEIGHT / rect.height;
      setViewport((prev) => ({
        ...prev,
        x: drag.originX + dxRaw * ratioX,
        y: drag.originY + dyRaw * ratioY,
      }));
    }
  };

  const handleCanvasPointerUp = (event: ReactPointerEvent<SVGSVGElement>) => {
    if (dragRef.current) {
      dragRef.current = null;
      if (event.currentTarget.hasPointerCapture(event.pointerId)) {
        event.currentTarget.releasePointerCapture(event.pointerId);
      }
    }
  };

  const handleResetView = () => {
    setNodeOverrides({});
    setViewport({ x: 0, y: 0, scale: 1 });
  };

  const isViewDirty =
    Math.abs(viewport.scale - 1) > 0.02 ||
    Math.abs(viewport.x) > 4 ||
    Math.abs(viewport.y) > 4 ||
    Object.keys(nodeOverrides).length > 0;

  const onlineEdgeCount = (topology?.edges ?? []).filter(
    (item) => item.kind !== "connector_pending",
  ).length;
  const clientReportCount = topology?.client_report_count ?? 0;
  const collectedAgoSec =
    topology?.collected_at && topology.collected_at > 0
      ? Math.max(0, Math.floor(nowSec - topology.collected_at))
      : null;

  return (
    <section
      className="flex flex-col gap-3 px-5 py-4.5"
      style={{ borderColor: "var(--mpb-border)" }}
    >
      {/* 标题栏与视图控制 */}
      <div className="flex flex-wrap items-center justify-between gap-2.5">
        <div className="flex flex-wrap items-center gap-2 text-xs">
          <Network className="h-3.5 w-3.5" style={{ color: "var(--mpb-primary)" }} />
          <span className="font-semibold">网络拓扑</span>
          {topology?.available ? (
            <div
              className="flex flex-wrap items-center gap-1.5 text-[11px] tabular-nums"
              style={{ color: "var(--mpb-muted)" }}
            >
              <span
                className="rounded-md border px-1.5 py-0.5"
                style={{ background: "var(--mpb-card-soft)", borderColor: "var(--mpb-border)" }}
              >
                {topology.nodes.length} 节点 · {onlineEdgeCount} 直连
              </span>
              {clientReportCount > 0 ? (
                <span
                  className="inline-flex items-center gap-1 rounded-md border px-1.5 py-0.5 font-medium"
                  style={{
                    background: "var(--mpb-ok-soft)",
                    borderColor: "var(--mpb-ok-border)",
                    color: "var(--mpb-ok)",
                  }}
                >
                  <Activity className="h-3 w-3" />
                  <span>设备遥测 {clientReportCount}</span>
                </span>
              ) : null}
              {collectedAgoSec !== null ? (
                <span className="inline-flex items-center gap-1 opacity-80">
                  <span
                    className="h-1.5 w-1.5 rounded-full"
                    style={{ background: "var(--mpb-ok)" }}
                  />
                  <span>{collectedAgoSec <= 1 ? "刚刚采集" : `${collectedAgoSec} 秒前`}</span>
                </span>
              ) : null}
            </div>
          ) : null}
        </div>

        {topology?.available ? (
          <div className="flex flex-wrap items-center gap-2 text-[11px]">
            {viewTab === "graph" ? (
              <>
                {pendingNodeCount > 0 ? (
                  <button
                    type="button"
                    onClick={() => setShowPendingConnectors((prev) => !prev)}
                    className="cursor-pointer rounded-lg border px-2 py-0.5 font-medium transition hover:opacity-85"
                    style={{
                      background: showPendingConnectors
                        ? "var(--mpb-card-soft)"
                        : "var(--mpb-card)",
                      borderColor: "var(--mpb-border)",
                      color: showPendingConnectors ? "var(--mpb-fg)" : "var(--mpb-muted)",
                    }}
                  >
                    {showPendingConnectors ? "隐藏待连" : `待连 (${pendingNodeCount})`}
                  </button>
                ) : null}

                <div
                  className="inline-flex rounded-lg border p-0.5"
                  style={{ background: "var(--mpb-card-soft)", borderColor: "var(--mpb-border)" }}
                >
                  <button
                    type="button"
                    onClick={() => setOnlyActivePaths(false)}
                    className="cursor-pointer rounded-md px-2 py-0.5 font-medium transition"
                    style={
                      !onlyActivePaths
                        ? { background: "var(--mpb-card)", color: "var(--mpb-fg)" }
                        : { color: "var(--mpb-muted)" }
                    }
                  >
                    全部直连
                  </button>
                  <button
                    type="button"
                    onClick={() => setOnlyActivePaths(true)}
                    className="cursor-pointer rounded-md px-2 py-0.5 font-medium transition"
                    style={
                      onlyActivePaths
                        ? { background: "var(--mpb-card)", color: "var(--mpb-fg)" }
                        : { color: "var(--mpb-muted)" }
                    }
                  >
                    仅主路径
                  </button>
                </div>
              </>
            ) : null}

            {/* 拓扑图 / 延迟矩阵视图切换：固定锚定在最右侧 */}
            <div
              className="inline-flex rounded-lg border p-0.5"
              style={{ background: "var(--mpb-card-soft)", borderColor: "var(--mpb-border)" }}
            >
              <button
                type="button"
                onClick={() => setViewTab("graph")}
                className="inline-flex cursor-pointer items-center gap-1 rounded-md px-2 py-0.5 font-medium transition"
                style={
                  viewTab === "graph"
                    ? { background: "var(--mpb-card)", color: "var(--mpb-fg)" }
                    : { color: "var(--mpb-muted)" }
                }
              >
                <Network className="h-3 w-3" />
                <span>拓扑图</span>
              </button>
              <button
                type="button"
                onClick={() => setViewTab("matrix")}
                className="inline-flex cursor-pointer items-center gap-1 rounded-md px-2 py-0.5 font-medium transition"
                style={
                  viewTab === "matrix"
                    ? { background: "var(--mpb-card)", color: "var(--mpb-fg)" }
                    : { color: "var(--mpb-muted)" }
                }
              >
                <Grid2x2 className="h-3 w-3" />
                <span>延迟矩阵</span>
              </button>
            </div>
          </div>
        ) : null}
      </div>

      {/* 主视图区域：拓扑图 / 延迟矩阵 */}
      {topology?.available && positionedNodes.length > 0 ? (
        viewTab === "matrix" ? (
          <LatencyMatrixTable
            nodes={topology.nodes}
            edges={topology.edges}
            onSelectEdge={(edgeId) => setSelection({ kind: "edge", id: edgeId })}
          />
        ) : (
          <div
            className="relative overflow-hidden rounded-xl border"
            style={{
              background:
                "radial-gradient(circle at 50% 48%, color-mix(in srgb, var(--mpb-card) 86%, var(--mpb-card-soft) 14%), var(--mpb-card-soft))",
              borderColor: "var(--mpb-border)",
            }}
          >
            <svg
              ref={svgRef}
              viewBox={`0 0 ${CANVAS_WIDTH} ${CANVAS_HEIGHT}`}
              className="block h-[360px] w-full cursor-grab select-none active:cursor-grabbing sm:h-[410px]"
              role="img"
              aria-label="EasyTier 实时网络拓扑图"
              onPointerDown={handleCanvasPointerDown}
              onPointerMove={handleCanvasPointerMove}
              onPointerUp={handleCanvasPointerUp}
              onPointerCancel={handleCanvasPointerUp}
              onDoubleClick={handleResetView}
              onClick={() => {
                if (suppressClickRef.current) {
                  suppressClickRef.current = false;
                  return;
                }
                setSelection(null);
              }}
            >
              <g transform={`translate(${viewport.x}, ${viewport.y}) scale(${viewport.scale})`}>
                {/* 第 1 层：全部连线（先画非主路径，再画主转发路径） */}
                {[...routedEdges]
                  .sort((a, b) => Number(a.edge.is_active_path) - Number(b.edge.is_active_path))
                  .map((item) => {
                    const { edge } = item;
                    const stroke = edgeStrokeColor(edge);
                    const isHighlighted =
                      highlightedSets === null || highlightedSets.edges.has(edge.id);
                    const isSelected = selection?.kind === "edge" && selection.id === edge.id;
                    const isHovered = hoveredEdgeId === edge.id;
                    const emphasize = edge.is_active_path || isSelected || isHovered;
                    const opacity = isHighlighted ? (emphasize ? 0.96 : 0.6) : 0.14;

                    return (
                      <g
                        key={edge.id}
                        className="cursor-pointer transition-opacity duration-150"
                        style={{ opacity }}
                        onMouseEnter={() => setHoveredEdgeId(edge.id)}
                        onMouseLeave={() => setHoveredEdgeId(null)}
                        onPointerDown={(event) => event.stopPropagation()}
                        onClick={(event) => {
                          event.stopPropagation();
                          setSelection((prev) =>
                            prev?.kind === "edge" && prev.id === edge.id
                              ? null
                              : { kind: "edge", id: edge.id },
                          );
                        }}
                      >
                        <path d={item.pathD} fill="none" stroke="transparent" strokeWidth={14} />

                        {/* 主路径柔光底边 */}
                        {edge.is_active_path ? (
                          <path
                            d={item.pathD}
                            fill="none"
                            stroke={stroke}
                            strokeOpacity={0.22}
                            strokeWidth={6}
                            strokeLinecap="round"
                          />
                        ) : null}

                        <path
                          d={item.pathD}
                          fill="none"
                          stroke={stroke}
                          strokeWidth={
                            isSelected || isHovered ? 2.6 : edge.is_active_path ? 2.1 : 1.35
                          }
                          strokeLinecap="round"
                          strokeDasharray={
                            edge.kind === "connector_pending"
                              ? "3 4"
                              : edge.is_active_path
                                ? undefined
                                : "4 4"
                          }
                        />

                        {/* 主转发路径流光粒子 */}
                        {edge.is_active_path ? (
                          <path
                            d={item.pathD}
                            fill="none"
                            stroke="var(--mpb-card)"
                            strokeOpacity={0.82}
                            strokeWidth={1.6}
                            strokeLinecap="round"
                            className="mpb-stream-line"
                          />
                        ) : null}
                      </g>
                    );
                  })}

                {/* 第 2 层：紧凑节点卡片 */}
                {positionedNodes.map((item) => {
                  const { node, x, y, width, height } = item;
                  const left = x - width / 2;
                  const top = y - height / 2;
                  const isSelected = selection?.kind === "node" && selection.id === node.id;
                  const isHovered = hoveredNodeId === node.id;
                  const isHighlighted =
                    highlightedSets === null || highlightedSets.nodes.has(node.id);
                  const status = statusMeta(node.status);
                  const route = routeByTargetId.get(node.id);
                  const isActiveRelay = node.role === "relay" && activeRelayIds.has(node.id);

                  const borderColor = isSelected
                    ? "var(--mpb-primary)"
                    : node.role === "host"
                      ? "var(--mpb-primary)"
                      : node.role === "client"
                        ? route?.mode === "p2p"
                          ? "var(--mpb-ok)"
                          : "var(--mpb-info)"
                        : isActiveRelay
                          ? "var(--mpb-amber)"
                          : "var(--mpb-border-strong)";

                  const fillColor =
                    node.role === "host"
                      ? "color-mix(in srgb, var(--mpb-primary) 12%, var(--mpb-card))"
                      : node.role === "client"
                        ? "color-mix(in srgb, var(--mpb-ok) 6%, var(--mpb-card))"
                        : "var(--mpb-card)";

                  const titleText = truncateText(node.label || node.hostname || node.id, 14);
                  const subLeft =
                    node.role === "host"
                      ? node.ipv4 || "宿主机"
                      : node.role === "client"
                        ? node.ipv4 || "客户端"
                        : node.status !== "online"
                          ? status.label
                          : node.is_public_server
                            ? "公共节点"
                            : "自建节点";

                  const subRight =
                    node.role === "host"
                      ? "本机"
                      : node.role === "client"
                        ? route
                          ? route.mode === "p2p"
                            ? "P2P"
                            : `${route.cost}跳`
                          : node.active_ws_count > 0
                            ? `${node.active_ws_count}WS`
                            : ""
                        : node.version
                          ? formatShortVersion(node.version)
                          : "";

                  return (
                    <g
                      key={node.id}
                      className="cursor-grab transition-opacity duration-150 active:cursor-grabbing"
                      style={{ opacity: isHighlighted ? 1 : 0.24 }}
                      onMouseEnter={() => setHoveredNodeId(node.id)}
                      onMouseLeave={() => setHoveredNodeId(null)}
                      onPointerDown={(event) => handleNodePointerDown(event, item)}
                      onClick={(event) => {
                        event.stopPropagation();
                        if (suppressClickRef.current) {
                          suppressClickRef.current = false;
                          return;
                        }
                        setSelection((prev) =>
                          prev?.kind === "node" && prev.id === node.id
                            ? null
                            : { kind: "node", id: node.id },
                        );
                      }}
                    >
                      {isSelected || isHovered ? (
                        <rect
                          x={left - 3}
                          y={top - 3}
                          width={width + 6}
                          height={height + 6}
                          rx={11}
                          fill="none"
                          stroke={borderColor}
                          strokeOpacity={isSelected ? 0.78 : 0.42}
                          strokeWidth={1.6}
                        />
                      ) : null}

                      <rect
                        x={left}
                        y={top}
                        width={width}
                        height={height}
                        rx={8}
                        fill={fillColor}
                        stroke={borderColor}
                        strokeWidth={node.role === "host" || isSelected ? 1.5 : 1}
                      />

                      {/* 第一行：状态点 + 节点名 */}
                      <circle cx={left + 12} cy={top + 16} r={3} fill={status.color} />
                      <text
                        x={left + 20}
                        y={top + 19.5}
                        fontSize="11"
                        fontWeight="600"
                        fill="var(--mpb-fg)"
                      >
                        {titleText}
                      </text>

                      {/* 第二行：虚拟 IP / 节点类型 + 极简右标 */}
                      <text
                        x={left + 11}
                        y={top + height - 10}
                        fontSize="9.5"
                        fill="var(--mpb-muted)"
                        style={{ fontVariantNumeric: "tabular-nums" }}
                      >
                        {truncateText(subLeft, 15)}
                      </text>
                      {subRight ? (
                        <text
                          x={left + width - 9}
                          y={top + height - 10}
                          textAnchor="end"
                          fontSize="9.5"
                          fontWeight="600"
                          fill={
                            node.role === "client" && route?.mode === "p2p"
                              ? "var(--mpb-ok)"
                              : node.role === "host"
                                ? "var(--mpb-primary)"
                                : "var(--mpb-muted)"
                          }
                          style={{ fontVariantNumeric: "tabular-nums" }}
                        >
                          {subRight}
                        </text>
                      ) : null}
                    </g>
                  );
                })}

                {/* 第 3 层（最顶层）：分段彩色链路微徽标组，协议、延迟与丢包各自清晰着色 */}
                {routedEdges.map((item) => {
                  const { edge } = item;
                  const isHighlighted =
                    highlightedSets === null || highlightedSets.edges.has(edge.id);
                  const isSelected = selection?.kind === "edge" && selection.id === edge.id;
                  const isHovered = hoveredEdgeId === edge.id;
                  const detailed = edge.is_active_path || isSelected || isHovered;
                  const badges = buildEdgeBadges(edge, detailed);
                  const fontSize = detailed ? 9.5 : 8.8;
                  const innerH = detailed ? 16 : 14;
                  const outerH = detailed ? 22 : 19;
                  const outerPadX = detailed ? 4.5 : 4;
                  const gap = 4;
                  const stroke = edgeStrokeColor(edge);

                  const measured = badges.map((token) => {
                    const textW = Math.ceil(estimateTextWidth(token.text, fontSize));
                    const chipW = token.bgColor !== null ? textW + 10 : textW + 4;
                    return { token, chipW };
                  });
                  const totalInnerW =
                    measured.reduce((sum, entry) => sum + entry.chipW, 0) +
                    Math.max(0, measured.length - 1) * gap;
                  const outerW = totalInnerW + outerPadX * 2;

                  let cursorX = -totalInnerW / 2;

                  return (
                    <g
                      key={`lbl-${edge.id}`}
                      transform={`translate(${item.labelX.toFixed(1)}, ${item.labelY.toFixed(1)})`}
                      className="cursor-pointer transition-opacity duration-150"
                      style={{ opacity: isHighlighted ? (detailed ? 1 : 0.92) : 0.14 }}
                      onMouseEnter={() => setHoveredEdgeId(edge.id)}
                      onMouseLeave={() => setHoveredEdgeId(null)}
                      onPointerDown={(event) => event.stopPropagation()}
                      onClick={(event) => {
                        event.stopPropagation();
                        setSelection((prev) =>
                          prev?.kind === "edge" && prev.id === edge.id
                            ? null
                            : { kind: "edge", id: edge.id },
                        );
                      }}
                    >
                      <rect
                        x={-outerW / 2}
                        y={-outerH / 2}
                        width={outerW}
                        height={outerH}
                        rx={outerH / 2}
                        fill="var(--mpb-card)"
                        fillOpacity={detailed ? 0.98 : 0.94}
                        stroke={detailed ? stroke : "var(--mpb-border-strong)"}
                        strokeOpacity={detailed ? 0.88 : 0.55}
                        strokeWidth={detailed ? 1.15 : 0.8}
                      />
                      {measured.map(({ token, chipW }) => {
                        const x = cursorX;
                        cursorX += chipW + gap;
                        const centerX = x + chipW / 2;
                        return (
                          <g key={token.key}>
                            {token.bgColor !== null ? (
                              <rect
                                x={x}
                                y={-innerH / 2}
                                width={chipW}
                                height={innerH}
                                rx={innerH / 2}
                                fill={token.bgColor}
                              />
                            ) : null}
                            <text
                              x={centerX}
                              y={fontSize * 0.35}
                              textAnchor="middle"
                              fontSize={fontSize}
                              fontWeight={token.bold ? "600" : "500"}
                              fill={token.color}
                              style={{ fontVariantNumeric: "tabular-nums" }}
                            >
                              {token.text}
                            </text>
                          </g>
                        );
                      })}
                    </g>
                  );
                })}
              </g>
            </svg>

            {/* 仅在缩放、平移或拖拽节点后于画布底部中央浮现轻盈复位胶囊 */}
            <AnimatePresence initial={false}>
              {isViewDirty ? (
                <motion.button
                  key="topo-reset-pill"
                  type="button"
                  initial={{ opacity: 0, y: 8 }}
                  animate={{ opacity: 1, y: 0 }}
                  exit={{ opacity: 0, y: 6 }}
                  transition={{ duration: 0.16 }}
                  onClick={handleResetView}
                  className="absolute bottom-3 left-1/2 z-10 inline-flex -translate-x-1/2 cursor-pointer items-center gap-1.5 rounded-full border px-3 py-1 text-[11px] font-medium tabular-nums shadow-sm transition hover:opacity-90 active:scale-[0.98]"
                  style={{
                    background: "color-mix(in srgb, var(--mpb-card) 92%, transparent)",
                    borderColor: "var(--mpb-border-strong)",
                    color: "var(--mpb-fg)",
                    backdropFilter: "blur(8px)",
                  }}
                >
                  <RotateCcw className="h-3 w-3" style={{ color: "var(--mpb-primary)" }} />
                  <span className="font-mono">{Math.round(viewport.scale * 100)}%</span>
                  <span style={{ color: "var(--mpb-muted)" }}>复位视图</span>
                </motion.button>
              ) : null}
            </AnimatePresence>
          </div>
        )
      ) : (
        <div
          className="flex flex-wrap items-center justify-between gap-3 rounded-xl border px-4 py-5 text-xs"
          style={{
            background: "var(--mpb-card-soft)",
            borderColor: "var(--mpb-border)",
            color: "var(--mpb-muted)",
          }}
        >
          <span>
            {telemetry?.cli_available === false
              ? "未检测到 easytier-cli，无法生成实时拓扑图"
              : "正在等待 EasyTier 返回节点与路由邻接表…"}
          </span>
          {telemetry?.cli_available === false ? (
            <button
              type="button"
              onClick={() => onNavigate("core")}
              className="cursor-pointer rounded-md border px-2.5 py-1 font-semibold"
              style={{
                background: "var(--mpb-card)",
                borderColor: "var(--mpb-border)",
                color: "var(--mpb-fg)",
              }}
            >
              前往核心与日志页补齐
            </button>
          ) : null}
        </div>
      )}

      {/* 节点 / 连线详情检视面板 */}
      <AnimatePresence initial={false}>
        {selectedNode ? (
          <motion.div
            key={`inspector-node-${selectedNode.id}`}
            initial={{ opacity: 0, y: 6 }}
            animate={{ opacity: 1, y: 0 }}
            exit={{ opacity: 0, y: 4 }}
            transition={{ duration: 0.16 }}
            className="flex flex-col gap-3 rounded-xl border p-4 text-xs"
            style={{ background: "var(--mpb-card)", borderColor: "var(--mpb-border-strong)" }}
          >
            <div className="flex items-start justify-between gap-3">
              <div className="flex items-center gap-2.5">
                <span
                  className="inline-flex h-7 w-7 shrink-0 items-center justify-center rounded-lg"
                  style={{ background: "var(--mpb-primary-soft)", color: "var(--mpb-primary)" }}
                >
                  {selectedNode.role === "host" ? (
                    <Server className="h-4 w-4" />
                  ) : selectedNode.role === "client" ? (
                    <Smartphone className="h-4 w-4" />
                  ) : (
                    <Radio className="h-4 w-4" />
                  )}
                </span>
                <div>
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="text-[13px] font-bold">{selectedNode.label}</span>
                    <span
                      className="rounded border px-1.5 py-px text-[10.5px] font-medium"
                      style={{
                        background: "var(--mpb-card-soft)",
                        borderColor: "var(--mpb-border)",
                        color: "var(--mpb-muted)",
                      }}
                    >
                      {nodeRoleLabel(selectedNode.role)}
                    </span>
                    <span
                      className="inline-flex items-center gap-1 text-[11px] font-medium"
                      style={{ color: statusMeta(selectedNode.status).color }}
                    >
                      <span
                        className="h-1.5 w-1.5 rounded-full"
                        style={{ background: statusMeta(selectedNode.status).color }}
                      />
                      <span>{statusMeta(selectedNode.status).label}</span>
                    </span>
                  </div>
                  <div className="mt-0.5 text-[11px]" style={{ color: "var(--mpb-muted)" }}>
                    数据来源：{nodeSourceLabel(selectedNode.telemetry_source)}
                    {selectedNode.hostname && selectedNode.hostname !== selectedNode.label
                      ? ` · 主机名 ${selectedNode.hostname}`
                      : ""}
                  </div>
                </div>
              </div>
              <button
                type="button"
                aria-label="关闭节点详情"
                onClick={() => setSelection(null)}
                className="cursor-pointer rounded-md p-1 transition hover:opacity-75"
                style={{ color: "var(--mpb-muted)" }}
              >
                <X className="h-4 w-4" />
              </button>
            </div>

            <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
              <div
                className="rounded-lg border px-2.5 py-2"
                style={{ background: "var(--mpb-card-soft)", borderColor: "var(--mpb-border)" }}
              >
                <div className="text-[10.5px]" style={{ color: "var(--mpb-muted)" }}>
                  虚拟 IPv4
                </div>
                <div className="mt-0.5 font-mono font-semibold">{selectedNode.ipv4 || "-"}</div>
              </div>
              <div
                className="rounded-lg border px-2.5 py-2"
                style={{ background: "var(--mpb-card-soft)", borderColor: "var(--mpb-border)" }}
              >
                <div className="text-[10.5px]" style={{ color: "var(--mpb-muted)" }}>
                  Peer ID
                </div>
                <div className="mt-0.5 font-mono font-semibold tabular-nums">
                  {selectedNode.peer_id ?? "-"}
                </div>
              </div>
              <div
                className="rounded-lg border px-2.5 py-2"
                style={{ background: "var(--mpb-card-soft)", borderColor: "var(--mpb-border)" }}
              >
                <div className="text-[10.5px]" style={{ color: "var(--mpb-muted)" }}>
                  UDP / TCP NAT
                </div>
                <div className="mt-0.5 font-semibold">
                  {formatNatTypeLabel(selectedNode.udp_nat_type)}
                  {selectedNode.tcp_nat_type &&
                  selectedNode.tcp_nat_type !== "Unknown" &&
                  selectedNode.tcp_nat_type !== selectedNode.udp_nat_type
                    ? ` / ${formatNatTypeLabel(selectedNode.tcp_nat_type)}`
                    : ""}
                </div>
              </div>
              <div
                className="rounded-lg border px-2.5 py-2"
                style={{ background: "var(--mpb-card-soft)", borderColor: "var(--mpb-border)" }}
              >
                <div className="text-[10.5px]" style={{ color: "var(--mpb-muted)" }}>
                  {selectedNode.role === "client" ? "活跃 WebSocket" : "EasyTier 版本"}
                </div>
                <div className="mt-0.5 font-mono font-semibold tabular-nums">
                  {selectedNode.role === "client"
                    ? `${selectedNode.active_ws_count} 条`
                    : selectedNode.version
                      ? formatShortVersion(selectedNode.version)
                      : "-"}
                </div>
              </div>
            </div>

            {routeByTargetId.has(selectedNode.id) ? (
              <InspectorRouteChain
                route={routeByTargetId.get(selectedNode.id) as TopologyRoutePath}
                nodeMap={fullNodeMap}
                onSelectNode={(nodeId) => setSelection({ kind: "node", id: nodeId })}
              />
            ) : null}

            {relatedEdgesForSelectedNode.length > 0 ? (
              <div className="flex flex-col gap-1.5">
                <div className="text-[11px] font-semibold" style={{ color: "var(--mpb-muted)" }}>
                  关联直连链路 ({relatedEdgesForSelectedNode.length})
                </div>
                <div className="grid grid-cols-1 gap-1.5 sm:grid-cols-2">
                  {relatedEdgesForSelectedNode.map((edge) => {
                    const otherId = edge.source === selectedNode.id ? edge.target : edge.source;
                    const otherNode = fullNodeMap.get(otherId);
                    const protoText = formatProtocolShort(edge.protocols);
                    return (
                      <button
                        key={edge.id}
                        type="button"
                        onClick={() => setSelection({ kind: "edge", id: edge.id })}
                        className="flex cursor-pointer items-center justify-between gap-2 rounded-lg border px-3 py-2 text-left transition hover:opacity-85"
                        style={{
                          background: "var(--mpb-card-soft)",
                          borderColor: "var(--mpb-border)",
                        }}
                      >
                        <div className="min-w-0">
                          <div className="truncate font-semibold">
                            ↔ {otherNode?.label ?? otherId}
                          </div>
                          <div
                            className="mt-0.5 text-[10.5px]"
                            style={{ color: "var(--mpb-muted)" }}
                          >
                            {edgeKindLabel(edge.kind)}
                            {protoText ? ` · ${protoText}` : ""} ·{" "}
                            {edgeMetricsSourceLabel(edge.metrics_source)}
                          </div>
                        </div>
                        <div className="shrink-0 text-right font-mono tabular-nums">
                          <div
                            className="font-bold"
                            style={{ color: latencyTierColor(edge.latency_ms) }}
                          >
                            {formatLatencyText(edge.latency_ms)}
                          </div>
                          {edge.loss_rate !== null ? (
                            <div className="text-[10px]" style={{ color: "var(--mpb-muted)" }}>
                              丢包 {formatLossText(edge.loss_rate)}
                            </div>
                          ) : null}
                        </div>
                      </button>
                    );
                  })}
                </div>
              </div>
            ) : null}
          </motion.div>
        ) : null}

        {selectedEdge ? (
          <motion.div
            key={`inspector-edge-${selectedEdge.id}`}
            initial={{ opacity: 0, y: 6 }}
            animate={{ opacity: 1, y: 0 }}
            exit={{ opacity: 0, y: 4 }}
            transition={{ duration: 0.16 }}
            className="flex flex-col gap-3 rounded-xl border p-4 text-xs"
            style={{ background: "var(--mpb-card)", borderColor: "var(--mpb-border-strong)" }}
          >
            <div className="flex items-start justify-between gap-3">
              <div>
                <div className="flex flex-wrap items-center gap-2">
                  <span className="text-[13px] font-bold">
                    {fullNodeMap.get(selectedEdge.source)?.label ?? selectedEdge.source} ↔{" "}
                    {fullNodeMap.get(selectedEdge.target)?.label ?? selectedEdge.target}
                  </span>
                  <span
                    className="rounded border px-1.5 py-px text-[10.5px] font-semibold"
                    style={{
                      background: "var(--mpb-card-soft)",
                      borderColor: "var(--mpb-border)",
                      color: edgeStrokeColor(selectedEdge),
                    }}
                  >
                    {edgeKindLabel(selectedEdge.kind)}
                  </span>
                  {selectedEdge.is_active_path ? (
                    <span
                      className="rounded px-1.5 py-px text-[10.5px] font-semibold"
                      style={{
                        background: "var(--mpb-primary-soft)",
                        color: "var(--mpb-primary)",
                      }}
                    >
                      当前转发路径
                    </span>
                  ) : null}
                  {selectedEdge.fec_active ? (
                    <span
                      className="inline-flex items-center gap-1 rounded px-1.5 py-px text-[10.5px] font-semibold"
                      style={{ background: "var(--mpb-ok-soft)", color: "var(--mpb-ok)" }}
                    >
                      <ShieldCheck className="h-3 w-3" />
                      <span>FEC 已启用</span>
                    </span>
                  ) : null}
                </div>
                <div className="mt-0.5 text-[11px]" style={{ color: "var(--mpb-muted)" }}>
                  指标来源：{edgeMetricsSourceLabel(selectedEdge.metrics_source)}
                  {selectedEdge.metrics_source === "peer_center_only"
                    ? "（仅含往返延迟；客户端上报后自动补全丢包、协议与流量）"
                    : ""}
                </div>
              </div>
              <button
                type="button"
                aria-label="关闭链路详情"
                onClick={() => setSelection(null)}
                className="cursor-pointer rounded-md p-1 transition hover:opacity-75"
                style={{ color: "var(--mpb-muted)" }}
              >
                <X className="h-4 w-4" />
              </button>
            </div>

            <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
              <div
                className="rounded-lg border px-2.5 py-2"
                style={{ background: "var(--mpb-card-soft)", borderColor: "var(--mpb-border)" }}
              >
                <div className="text-[10.5px]" style={{ color: "var(--mpb-muted)" }}>
                  往返延迟
                </div>
                <div
                  className="mt-0.5 font-mono font-bold tabular-nums"
                  style={{ color: latencyTierColor(selectedEdge.latency_ms) }}
                >
                  {formatLatencyText(selectedEdge.latency_ms)}
                </div>
                {hasAsymmetricLatency(selectedEdge) ? (
                  <div
                    className="mt-0.5 font-mono text-[10px]"
                    style={{ color: "var(--mpb-muted)" }}
                  >
                    双向 {formatLatencyValue(selectedEdge.forward_latency_ms)} /{" "}
                    {formatLatencyValue(selectedEdge.reverse_latency_ms)} ms
                  </div>
                ) : null}
              </div>
              <div
                className="rounded-lg border px-2.5 py-2"
                style={{ background: "var(--mpb-card-soft)", borderColor: "var(--mpb-border)" }}
              >
                <div className="text-[10.5px]" style={{ color: "var(--mpb-muted)" }}>
                  丢包率
                </div>
                <div className="mt-0.5 font-mono font-semibold tabular-nums">
                  {formatLossText(selectedEdge.loss_rate)}
                </div>
              </div>
              <div
                className="rounded-lg border px-2.5 py-2"
                style={{ background: "var(--mpb-card-soft)", borderColor: "var(--mpb-border)" }}
              >
                <div className="text-[10.5px]" style={{ color: "var(--mpb-muted)" }}>
                  传输协议
                </div>
                <div className="mt-0.5 font-mono font-semibold uppercase">
                  {selectedEdge.protocols.length > 0 ? selectedEdge.protocols.join(" / ") : "-"}
                </div>
              </div>
              <div
                className="rounded-lg border px-2.5 py-2"
                style={{ background: "var(--mpb-card-soft)", borderColor: "var(--mpb-border)" }}
              >
                <div className="text-[10.5px]" style={{ color: "var(--mpb-muted)" }}>
                  累计流量
                </div>
                <div className="mt-0.5 font-mono font-semibold tabular-nums">
                  {selectedEdge.rx_bytes !== null && selectedEdge.tx_bytes !== null
                    ? `↓${formatBytes(selectedEdge.rx_bytes)} ↑${formatBytes(selectedEdge.tx_bytes)}`
                    : "-"}
                </div>
              </div>
            </div>

            {selectedEdge.conns.length > 0 ? (
              <div className="flex flex-col gap-1.5">
                <div className="text-[11px] font-semibold" style={{ color: "var(--mpb-muted)" }}>
                  物理隧道连接明细 ({selectedEdge.conns.length})
                </div>
                <div
                  className="overflow-x-auto rounded-lg border"
                  style={{ borderColor: "var(--mpb-border)" }}
                >
                  <table className="w-full border-collapse text-left text-[11px]">
                    <thead>
                      <tr
                        className="border-b"
                        style={{
                          background: "var(--mpb-card-soft)",
                          borderColor: "var(--mpb-border)",
                          color: "var(--mpb-muted)",
                        }}
                      >
                        <th className="px-2.5 py-1.5 font-semibold">协议</th>
                        <th className="px-2.5 py-1.5 font-semibold">远端地址</th>
                        <th className="px-2.5 py-1.5 font-semibold">延迟</th>
                        <th className="px-2.5 py-1.5 font-semibold">丢包</th>
                        <th className="px-2.5 py-1.5 font-semibold">收发流量</th>
                        <th className="px-2.5 py-1.5 font-semibold">FEC</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y" style={{ borderColor: "var(--mpb-border)" }}>
                      {selectedEdge.conns.map((conn, idx) => (
                        <tr
                          key={conn.conn_id || `${conn.tunnel_type}-${conn.remote_addr}-${idx}`}
                          style={{ borderColor: "var(--mpb-border)" }}
                        >
                          <td className="px-2.5 py-1.5 font-mono font-semibold uppercase">
                            {conn.tunnel_type || "-"}
                          </td>
                          <td
                            className="max-w-[220px] truncate px-2.5 py-1.5 font-mono"
                            title={conn.remote_addr || conn.local_addr}
                          >
                            {conn.remote_addr || conn.local_addr || "-"}
                          </td>
                          <td className="px-2.5 py-1.5 font-mono tabular-nums">
                            {formatLatencyText(conn.latency_ms)}
                          </td>
                          <td className="px-2.5 py-1.5 font-mono tabular-nums">
                            {formatLossText(conn.loss_rate)}
                          </td>
                          <td className="px-2.5 py-1.5 font-mono tabular-nums">
                            ↓{formatBytes(conn.rx_bytes)} ↑{formatBytes(conn.tx_bytes)}
                          </td>
                          <td className="px-2.5 py-1.5 font-mono tabular-nums">
                            {conn.fec_active ? (
                              <span
                                className="inline-flex items-center gap-1 font-medium"
                                style={{ color: "var(--mpb-ok)" }}
                              >
                                <ShieldCheck className="h-3 w-3" />
                                <span>
                                  {conn.fec_recovered > 0
                                    ? `已恢复 ${conn.fec_recovered}`
                                    : "已启用"}
                                </span>
                              </span>
                            ) : (
                              <span style={{ color: "var(--mpb-muted)" }}>关闭</span>
                            )}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </div>
            ) : null}
          </motion.div>
        ) : null}
      </AnimatePresence>
    </section>
  );
}
