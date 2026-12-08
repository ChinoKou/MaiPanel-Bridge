import { Check, Copy } from "lucide-react";
import { useState } from "react";

import { NetworkTopologyGraph } from "@/components/NetworkTopologyGraph";
import { TunnelTopologyCard } from "@/components/TunnelTopologyCard";
import { formatNatTypeLabel, formatShortVersion, formatUptime } from "@/lib/format";
import type { BridgeOverview, RouteKey, ServiceState } from "@/types/bridge";

interface OverviewPageProps {
  overview: BridgeOverview | null;
  onCopyOverlay: (addr: string) => void;
  onNavigate: (route: RouteKey) => void;
}

export function OverviewPage({ overview, onCopyOverlay, onNavigate }: OverviewPageProps) {
  const [copied, setCopied] = useState(false);

  const state: ServiceState = overview?.state ?? "stopped";
  const running = state === "running";
  const notInstalled = state === "not_installed";
  const starting = state === "starting";

  const confirmedVirtualIpv4 = running ? (overview?.telemetry?.virtual_ipv4?.trim() ?? "") : "";
  const proxyPort = overview?.settings?.proxy_port;
  const overlayAddr =
    confirmedVirtualIpv4 && proxyPort ? `${confirmedVirtualIpv4}:${proxyPort}` : "";
  const uptimeSeconds = overview?.uptime_seconds ?? 0;
  const natLabel =
    running && overview?.telemetry?.available
      ? formatNatTypeLabel(overview.telemetry.udp_nat_type)
      : "";
  const shortVersion = formatShortVersion(
    overview?.telemetry?.easytier_version || overview?.binary?.version || "",
  );

  const dotColor = running
    ? "var(--mpb-ok)"
    : notInstalled
      ? "var(--mpb-amber)"
      : starting
        ? "var(--mpb-primary)"
        : "var(--mpb-muted)";

  const runningFacts: string[] = [];
  if (uptimeSeconds > 0) {
    runningFacts.push(`已运行 ${formatUptime(uptimeSeconds)}`);
  }
  if (natLabel) {
    runningFacts.push(natLabel);
  }
  if (shortVersion) {
    runningFacts.push(`EasyTier ${shortVersion}`);
  }

  const handleCopy = () => {
    if (!overlayAddr) return;
    onCopyOverlay(overlayAddr);
    setCopied(true);
    window.setTimeout(() => setCopied(false), 1600);
  };

  return (
    <div className="flex flex-col divide-y" style={{ borderColor: "var(--mpb-border)" }}>
      {/* 本机状态：置于节点状态与在线设备上方，单独占据一行 */}
      <section
        className="flex flex-wrap items-center justify-between gap-x-6 gap-y-2.5 px-5 py-3.5 text-xs"
        style={{ borderColor: "var(--mpb-border)" }}
      >
        <div className="flex flex-wrap items-center gap-x-3 gap-y-1.5">
          <div className="inline-flex items-center gap-2">
            <span className="h-2 w-2 shrink-0 rounded-full" style={{ background: dotColor }} />
            <span className="font-semibold">本机状态</span>
          </div>

          {running ? (
            overlayAddr ? (
              <button
                type="button"
                onClick={handleCopy}
                title="点击复制虚拟局域网 WebUI 地址"
                className="inline-flex cursor-pointer items-center gap-1.5 rounded-md border px-2 py-0.5 transition hover:opacity-85 active:scale-[0.98]"
                style={{
                  background: "var(--mpb-card-soft)",
                  borderColor: "var(--mpb-border)",
                  color: "var(--mpb-muted)",
                }}
              >
                <span>虚拟局域网 WebUI</span>
                <span className="font-mono font-semibold" style={{ color: "var(--mpb-fg)" }}>
                  {overlayAddr}
                </span>
                {copied ? (
                  <Check className="h-3 w-3" style={{ color: "var(--mpb-ok)" }} />
                ) : (
                  <Copy className="h-3 w-3 opacity-65" />
                )}
              </button>
            ) : (
              <span style={{ color: "var(--mpb-muted)" }}>
                正在等待 EasyTier 分配本机虚拟 IPv4…
              </span>
            )
          ) : (
            <span style={{ color: "var(--mpb-muted)" }}>
              {notInstalled
                ? "EasyTier 核心尚未部署"
                : starting
                  ? "正在启动远程隧道桥…"
                  : "隧道未启动，启动后将分配并展示虚拟 IPv4"}
            </span>
          )}
        </div>

        {running ? (
          runningFacts.length > 0 ? (
            <div
              className="flex flex-wrap items-center gap-x-2.5 gap-y-1 tabular-nums"
              style={{ color: "var(--mpb-muted)" }}
            >
              {runningFacts.map((fact, idx) => (
                <span key={fact} className="inline-flex items-center gap-2.5">
                  {idx > 0 ? <span className="opacity-45">·</span> : null}
                  <span>{fact}</span>
                </span>
              ))}
            </div>
          ) : null
        ) : (
          <span className="tabular-nums" style={{ color: "var(--mpb-muted)" }}>
            EasyTier {shortVersion || "v2.7.1"}
          </span>
        )}
      </section>

      <TunnelTopologyCard overview={overview} onNavigate={onNavigate} />

      <NetworkTopologyGraph overview={overview} onNavigate={onNavigate} />
    </div>
  );
}
