import { AlertTriangle, ChevronDown, Wifi } from "lucide-react";
import { AnimatePresence, motion } from "motion/react";
import { useState } from "react";

import {
  formatRouteBadge,
  formatShortVersion,
  hasNonZeroTraffic,
  splitPeerProtocol,
} from "@/lib/format";
import type {
  BridgeOverview,
  DeviceSummary,
  RouteKey,
  TunnelConnector,
  TunnelPeer,
} from "@/types/bridge";

interface TunnelTopologyCardProps {
  overview: BridgeOverview | null;
  onNavigate: (route: RouteKey) => void;
}

function connectorMeta(status: TunnelConnector["status"]): { label: string; color: string } {
  if (status === "connected") return { label: "已连通", color: "var(--mpb-ok)" };
  if (status === "connecting") return { label: "连接中", color: "var(--mpb-amber)" };
  if (status === "disconnected") return { label: "已断开", color: "var(--mpb-danger)" };
  return { label: "未知", color: "var(--mpb-muted)" };
}

function protocolBadgeStyle(proto: string): { color: string; background: string } {
  const key = proto.trim().toLowerCase();
  const colorVar =
    key === "tcp"
      ? "var(--mpb-proto-tcp)"
      : key === "udp"
        ? "var(--mpb-proto-udp)"
        : key === "wss"
          ? "var(--mpb-proto-wss)"
          : key === "https"
            ? "var(--mpb-proto-https)"
            : key === "ws"
              ? "var(--mpb-proto-ws)"
              : key === "txt"
                ? "var(--mpb-proto-txt)"
                : key === "wg"
                  ? "var(--mpb-proto-wg)"
                  : "var(--mpb-muted)";
  return {
    color: colorVar,
    background: `color-mix(in srgb, ${colorVar} 12%, transparent)`,
  };
}

function latencyMeta(raw: string): { display: string; color: string; bars: number } {
  const num = Number.parseFloat(raw);
  if (!Number.isFinite(num)) {
    return { display: "-", color: "var(--mpb-muted)", bars: 0 };
  }
  const display = num >= 100 ? String(Math.round(num)) : num.toFixed(1).replace(/\.0$/, "");
  if (num < 65) return { display, color: "var(--mpb-ok)", bars: 3 };
  if (num < 160) return { display, color: "var(--mpb-fg)", bars: 2 };
  return { display, color: "var(--mpb-amber)", bars: 1 };
}

function peerProtoList(raw: string): string[] {
  const cleaned = raw.trim();
  if (!cleaned || cleaned === "-") return [];
  return cleaned
    .split(",")
    .map((item) => item.trim())
    .filter((item) => item.length > 0 && item !== "-");
}

function peerVersionLabel(raw: string): string {
  const cleaned = raw.trim();
  if (!cleaned || cleaned.toLowerCase() === "unknown") return "";
  return formatShortVersion(cleaned);
}

function resolveClientDeviceLabel(
  peer: TunnelPeer,
  devices: DeviceSummary[],
  totalClients: number,
): { title: string; subtitleId: string; ip: string } {
  const rawHost = peer.hostname.trim();
  const matchedById = rawHost ? devices.find((dev) => dev.device_id === rawHost) : undefined;
  if (matchedById) {
    return {
      title: matchedById.device_name,
      subtitleId: matchedById.device_id,
      ip: peer.ipv4,
    };
  }
  const isGeneric =
    !rawHost || rawHost.toLowerCase() === "localhost" || rawHost.toLowerCase() === "android";
  if (!isGeneric) {
    return { title: rawHost, subtitleId: "", ip: peer.ipv4 };
  }
  const activeDevices = devices.filter((dev) => !dev.revoked);
  if (totalClients === 1 && activeDevices.length === 1) {
    return {
      title: activeDevices[0].device_name,
      subtitleId: activeDevices[0].device_id,
      ip: peer.ipv4,
    };
  }
  return { title: peer.ipv4 || "MaiPanel 设备", subtitleId: "", ip: "" };
}

function SignalBars({ level, color }: { level: number; color: string }) {
  return (
    <span className="inline-flex items-end gap-[2px]" aria-hidden="true">
      {[1, 2, 3].map((step) => (
        <span
          key={step}
          className="w-[3px] rounded-full"
          style={{
            height: `${5 + step * 3}px`,
            background: step <= level ? color : "var(--mpb-border)",
          }}
        />
      ))}
    </span>
  );
}

export function TunnelTopologyCard({ overview, onNavigate }: TunnelTopologyCardProps) {
  const [connectorsExpanded, setConnectorsExpanded] = useState(false);

  const state = overview?.state ?? "stopped";
  const running = state === "running";
  const telemetry = overview?.telemetry;

  const connectors = telemetry?.connectors ?? [];
  const publicPeers =
    telemetry?.peers.filter((peer) => !peer.is_local && peer.is_public_server) ?? [];
  const clientPeers =
    telemetry?.peers.filter((peer) => !peer.is_local && !peer.is_public_server) ?? [];
  const allDevices = overview?.devices ?? [];
  const connectedConns = telemetry?.summary.connected_connectors ?? 0;
  const totalConns = telemetry?.summary.total_connectors ?? overview?.effective_peers.length ?? 0;
  const displayConnTotal = connectors.length > 0 ? connectors.length : totalConns;
  const p2pClients = telemetry?.summary.p2p_clients ?? 0;
  const relayClients = telemetry?.summary.relay_clients ?? 0;

  return (
    <div>
      {running ? (
        <div className="grid grid-cols-1 lg:grid-cols-2">
          {/* 左栏：EasyTier 节点状态（右上角提供折叠连接器面板） */}
          <div className="flex flex-col gap-3 px-5 py-4.5">
            <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
              <span className="font-semibold">节点状态</span>
              {displayConnTotal > 0 ? (
                <button
                  type="button"
                  aria-expanded={connectorsExpanded}
                  onClick={() => setConnectorsExpanded((prev) => !prev)}
                  className="inline-flex cursor-pointer items-center gap-1.5 rounded-md border px-2 py-0.5 text-[11.5px] font-semibold tabular-nums transition hover:opacity-85 active:scale-[0.98]"
                  style={{
                    background: "var(--mpb-card-soft)",
                    borderColor: "var(--mpb-border)",
                    color: connectedConns > 0 ? "var(--mpb-ok)" : "var(--mpb-amber)",
                  }}
                >
                  <span
                    className="h-1.5 w-1.5 shrink-0 rounded-full"
                    style={{
                      background: connectedConns > 0 ? "var(--mpb-ok)" : "var(--mpb-amber)",
                    }}
                  />
                  <span>
                    {connectedConns}/{displayConnTotal} 连接器已连
                  </span>
                  <ChevronDown
                    className={`h-3.5 w-3.5 shrink-0 transition-transform duration-200 ${
                      connectorsExpanded ? "rotate-180" : ""
                    }`}
                    style={{ color: "var(--mpb-muted)" }}
                  />
                </button>
              ) : null}
            </div>

            <AnimatePresence initial={false}>
              {connectorsExpanded ? (
                <motion.div
                  key="connectors-drawer"
                  initial={{ height: 0, opacity: 0 }}
                  animate={{ height: "auto", opacity: 1 }}
                  exit={{ height: 0, opacity: 0 }}
                  transition={{ duration: 0.2, ease: [0.22, 1, 0.36, 1] }}
                  className="overflow-hidden"
                >
                  <div
                    className="rounded-lg border"
                    style={{
                      background: "var(--mpb-card-soft)",
                      borderColor: "var(--mpb-border)",
                    }}
                  >
                    {connectors.length > 0 ? (
                      <div className="divide-y" style={{ borderColor: "var(--mpb-border)" }}>
                        {connectors.map((conn) => {
                          const statusMeta = connectorMeta(conn.status);
                          const { proto, host } = splitPeerProtocol(conn.url);
                          const protoStyle = protocolBadgeStyle(proto);
                          return (
                            <div
                              key={conn.url}
                              title={conn.url}
                              className="flex items-center justify-between gap-3 px-3 py-2 text-[11.5px]"
                              style={{ borderColor: "var(--mpb-border)" }}
                            >
                              <div className="flex min-w-0 items-center gap-2">
                                <span
                                  className="shrink-0 rounded px-1.5 py-0.5 font-mono text-[10px] font-bold uppercase"
                                  style={protoStyle}
                                >
                                  {proto}
                                </span>
                                <span className="truncate font-mono font-semibold">{host}</span>
                              </div>
                              <span
                                className="inline-flex shrink-0 items-center gap-1.5 font-medium"
                                style={{ color: statusMeta.color }}
                              >
                                <span
                                  className="h-1.5 w-1.5 rounded-full"
                                  style={{ background: statusMeta.color }}
                                />
                                <span>{statusMeta.label}</span>
                              </span>
                            </div>
                          );
                        })}
                      </div>
                    ) : (
                      <div
                        className="px-3 py-2.5 text-center text-[11.5px]"
                        style={{ color: "var(--mpb-muted)" }}
                      >
                        正在等待 EasyTier 返回连接器状态…
                      </div>
                    )}
                  </div>
                </motion.div>
              ) : null}
            </AnimatePresence>

            {publicPeers.length > 0 ? (
              <div className="flex flex-col divide-y" style={{ borderColor: "var(--mpb-border)" }}>
                {publicPeers.map((peer) => {
                  const lat = latencyMeta(peer.lat_ms);
                  const protos = peerProtoList(peer.tunnel_proto);
                  const primaryProto = protos[0] ?? "";
                  const protoStyle = protocolBadgeStyle(primaryProto || "tcp");
                  const isPublicTagged = /^PublicServer_/i.test(peer.hostname);
                  const displayHost =
                    (isPublicTagged
                      ? peer.hostname.replace(/^PublicServer_/i, "")
                      : peer.hostname) ||
                    peer.ipv4 ||
                    "-";
                  const showTraffic = hasNonZeroTraffic(peer.rx_bytes, peer.tx_bytes);
                  const etVersion = peerVersionLabel(peer.version);
                  return (
                    <div
                      key={`${peer.hostname}-${peer.ipv4}-${peer.tunnel_proto}`}
                      className="flex items-center justify-between gap-3 py-2.5 first:pt-0 last:pb-0"
                      style={{ borderColor: "var(--mpb-border)" }}
                    >
                      <div className="min-w-0">
                        <div className="flex flex-wrap items-center gap-1.5">
                          <span
                            className="h-2 w-2 shrink-0 rounded-full"
                            style={{
                              background:
                                lat.display !== "-" ? "var(--mpb-ok)" : "var(--mpb-amber)",
                            }}
                          />
                          {primaryProto ? (
                            <span
                              className="shrink-0 rounded px-1.5 py-0.5 font-mono text-[10.5px] font-bold uppercase"
                              style={protoStyle}
                            >
                              {protos.join("/")}
                            </span>
                          ) : null}
                          <span
                            className="truncate font-mono text-[12.5px] font-semibold"
                            title={peer.hostname}
                          >
                            {displayHost}
                          </span>
                          {isPublicTagged ? (
                            <span
                              className="shrink-0 rounded border px-1.5 py-px text-[10px] font-semibold"
                              style={{
                                background: "var(--mpb-card-soft)",
                                borderColor: "var(--mpb-border)",
                                color: "var(--mpb-muted)",
                              }}
                            >
                              公共节点
                            </span>
                          ) : null}
                        </div>
                        <div
                          className="mt-1 flex flex-wrap items-center gap-x-2.5 gap-y-0.5 pl-4 text-[11px]"
                          style={{ color: "var(--mpb-muted)" }}
                        >
                          <span>{formatRouteBadge(peer.route_type, peer.cost)}</span>
                          {peer.loss_rate && peer.loss_rate !== "-" ? (
                            <span className="font-mono tabular-nums">丢包 {peer.loss_rate}</span>
                          ) : null}
                          {showTraffic ? (
                            <span className="font-mono tabular-nums">
                              ↓{peer.rx_bytes} ↑{peer.tx_bytes}
                            </span>
                          ) : null}
                          {etVersion ? (
                            <span className="font-mono tabular-nums">EasyTier {etVersion}</span>
                          ) : null}
                        </div>
                      </div>

                      <div className="flex shrink-0 items-center gap-2">
                        <SignalBars level={lat.bars} color={lat.color} />
                        <div
                          className="font-mono text-[14px] leading-none font-bold tabular-nums"
                          style={{ color: lat.color }}
                        >
                          {lat.display}
                          {lat.display !== "-" ? (
                            <span
                              className="ml-0.5 text-[10.5px] font-normal"
                              style={{ color: "var(--mpb-muted)" }}
                            >
                              ms
                            </span>
                          ) : null}
                        </div>
                      </div>
                    </div>
                  );
                })}
              </div>
            ) : (
              <div
                className="flex flex-1 flex-col items-center justify-center py-4 text-center text-xs"
                style={{ color: "var(--mpb-muted)" }}
              >
                <div>
                  {connectors.length > 0
                    ? "连接器已接入，正在同步远端节点路由…"
                    : "正在同步 EasyTier 节点连接状态…"}
                </div>
              </div>
            )}

            {telemetry?.error ? (
              <div
                className="flex flex-wrap items-center justify-between gap-2 border px-3 py-2 text-xs"
                style={{
                  borderRadius: "var(--mpb-radius)",
                  background: "var(--mpb-amber-soft)",
                  borderColor: "var(--mpb-amber-border)",
                }}
              >
                <div className="flex items-center gap-2">
                  <AlertTriangle
                    className="h-3.5 w-3.5 shrink-0"
                    style={{ color: "var(--mpb-amber)" }}
                  />
                  <span>{telemetry.error}</span>
                </div>
                {!telemetry.cli_available ? (
                  <button
                    type="button"
                    onClick={() => onNavigate("core")}
                    className="cursor-pointer rounded border px-2 py-0.5 font-semibold"
                    style={{
                      background: "var(--mpb-card)",
                      borderColor: "var(--mpb-border)",
                      color: "var(--mpb-fg)",
                    }}
                  >
                    补齐 CLI
                  </button>
                ) : null}
              </div>
            ) : null}
          </div>

          {/* 右栏：在线设备列表 */}
          <div
            className="flex flex-col border-t px-5 py-4.5 lg:border-t-0 lg:border-l"
            style={{ borderColor: "var(--mpb-border)" }}
          >
            <div className="mb-3 flex items-center justify-between gap-2 text-xs">
              <span className="font-semibold">在线设备</span>
              <span className="tabular-nums" style={{ color: "var(--mpb-muted)" }}>
                {clientPeers.length > 0
                  ? `直连 ${p2pClients} · 中转 ${relayClients}`
                  : `已授权 ${overview?.active_device_count ?? 0} 台`}
              </span>
            </div>

            {clientPeers.length > 0 ? (
              <div className="flex flex-col divide-y" style={{ borderColor: "var(--mpb-border)" }}>
                {clientPeers.map((peer) => {
                  const isP2p = peer.route_type === "p2p";
                  const label = resolveClientDeviceLabel(peer, allDevices, clientPeers.length);
                  const lat = latencyMeta(peer.lat_ms);
                  const showTraffic = hasNonZeroTraffic(peer.rx_bytes, peer.tx_bytes);
                  const etVersion = peerVersionLabel(peer.version);
                  return (
                    <div
                      key={`${peer.ipv4}-${peer.hostname}`}
                      className="flex items-center justify-between gap-3 py-2.5 first:pt-0 last:pb-0"
                      style={{ borderColor: "var(--mpb-border)" }}
                    >
                      <div className="min-w-0">
                        <div className="flex items-center gap-2">
                          <span
                            className="h-2 w-2 shrink-0 rounded-full"
                            style={{ background: isP2p ? "var(--mpb-ok)" : "var(--mpb-primary)" }}
                          />
                          <span
                            className="truncate text-[13px] font-semibold"
                            title={label.subtitleId || undefined}
                          >
                            {label.title}
                          </span>
                          {label.ip ? (
                            <span
                              className="font-mono text-[11px]"
                              style={{ color: "var(--mpb-muted)" }}
                            >
                              {label.ip}
                            </span>
                          ) : null}
                        </div>
                        <div
                          className="mt-1 flex flex-wrap items-center gap-x-2.5 gap-y-0.5 pl-4 text-[11px]"
                          style={{ color: "var(--mpb-muted)" }}
                        >
                          <span className="inline-flex items-center gap-1">
                            <Wifi className="h-3 w-3" />
                            <span>{formatRouteBadge(peer.route_type, peer.cost)}</span>
                          </span>
                          {peer.loss_rate && peer.loss_rate !== "-" ? (
                            <span className="font-mono tabular-nums">丢包 {peer.loss_rate}</span>
                          ) : null}
                          {showTraffic ? (
                            <span className="font-mono tabular-nums">
                              ↓{peer.rx_bytes} ↑{peer.tx_bytes}
                            </span>
                          ) : null}
                          {etVersion ? (
                            <span className="font-mono tabular-nums">EasyTier {etVersion}</span>
                          ) : null}
                        </div>
                      </div>

                      <div className="flex shrink-0 items-center gap-2">
                        <SignalBars level={lat.bars} color={lat.color} />
                        <div
                          className="font-mono text-[15px] leading-none font-bold tabular-nums"
                          style={{ color: lat.color }}
                        >
                          {lat.display}
                          {lat.display !== "-" ? (
                            <span
                              className="ml-0.5 text-[10.5px] font-normal"
                              style={{ color: "var(--mpb-muted)" }}
                            >
                              ms
                            </span>
                          ) : null}
                        </div>
                      </div>
                    </div>
                  );
                })}
              </div>
            ) : (
              <div
                className="flex flex-1 flex-col items-center justify-center py-4 text-center text-xs"
                style={{ color: "var(--mpb-muted)" }}
              >
                <div>当前暂无设备连入</div>
                <div className="mt-1 opacity-80">可通过右上角「扫码配对」绑定新设备</div>
              </div>
            )}
          </div>
        </div>
      ) : (
        <div className="grid grid-cols-1 lg:grid-cols-2">
          <div className="flex flex-col gap-3 px-5 py-4.5">
            <div className="flex items-center justify-between gap-2 text-xs">
              <span className="font-semibold">节点状态</span>
              <span className="tabular-nums" style={{ color: "var(--mpb-muted)" }}>
                已配 {overview?.effective_peers.length ?? 0} 个节点
              </span>
            </div>
            <div
              className="flex flex-1 flex-col items-center justify-center py-6 text-center text-xs"
              style={{ color: "var(--mpb-muted)" }}
            >
              <div>
                {state === "not_installed"
                  ? "请先安装 EasyTier 核心后再启动服务"
                  : (overview?.effective_peers.length ?? 0) === 0
                    ? "请先在「节点管理」选择至少一个可用节点"
                    : "启动服务后将在此展示连接器与远端节点实时状态"}
              </div>
            </div>
          </div>

          <div
            className="flex flex-col border-t px-5 py-4.5 lg:border-t-0 lg:border-l"
            style={{ borderColor: "var(--mpb-border)" }}
          >
            <div className="mb-3 flex items-center justify-between gap-2 text-xs">
              <span className="font-semibold">在线设备</span>
              <span className="tabular-nums" style={{ color: "var(--mpb-muted)" }}>
                已授权 {overview?.active_device_count ?? 0} 台
              </span>
            </div>
            <div
              className="flex flex-1 flex-col items-center justify-center py-6 text-center text-xs"
              style={{ color: "var(--mpb-muted)" }}
            >
              <div>启动服务后将在此展示在线客户端与隧道延迟</div>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
