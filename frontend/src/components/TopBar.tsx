import {
  Activity,
  Cpu,
  Loader2,
  Network,
  Play,
  QrCode,
  RefreshCw,
  Settings2,
  Smartphone,
  Square,
} from "lucide-react";
import { motion } from "motion/react";

import { BrandMark } from "@/components/BrandMark";
import type { BridgeOverview, RouteKey, ServiceState } from "@/types/bridge";

interface TopBarProps {
  route: RouteKey;
  overview: BridgeOverview | null;
  busyAction: string | null;
  refreshing: boolean;
  onNavigate: (route: RouteKey) => void;
  onStart: () => void;
  onStop: () => void;
  onOpenPairing: () => void;
  onRefresh: () => void;
}

const NAV_TABS: Array<{
  id: RouteKey;
  label: string;
  icon: typeof Activity;
}> = [
  { id: "overview", label: "概览", icon: Activity },
  { id: "nodes", label: "节点管理", icon: Network },
  { id: "tunnel", label: "配置设置", icon: Settings2 },
  { id: "devices", label: "已授权设备", icon: Smartphone },
  { id: "core", label: "核心与日志", icon: Cpu },
];

export function TopBar({
  route,
  overview,
  busyAction,
  refreshing,
  onNavigate,
  onStart,
  onStop,
  onOpenPairing,
  onRefresh,
}: TopBarProps) {
  const state: ServiceState = overview?.state ?? "stopped";
  const running = state === "running";
  const starting = state === "starting" || busyAction === "start";
  const stopping = busyAction === "stop";
  const notInstalled = state === "not_installed";

  return (
    <header className="flex flex-wrap items-center justify-between gap-3 px-5 py-3.5">
      <div className="flex min-w-0 items-center gap-3">
        <BrandMark />

        <nav aria-label="控制面板导航" className="flex min-w-0 flex-wrap items-center gap-1">
          {NAV_TABS.map((item) => {
            const Icon = item.icon;
            const active = route === item.id;
            return (
              <button
                key={item.id}
                type="button"
                onClick={() => onNavigate(item.id)}
                className="relative inline-flex h-8.5 cursor-pointer items-center gap-1.5 rounded-lg px-3 text-[13px] font-semibold transition-colors"
                style={{ color: active ? "var(--mpb-primary)" : "var(--mpb-muted)" }}
              >
                {active ? (
                  <motion.span
                    layoutId="mpb-main-nav-pill"
                    transition={{ type: "spring", stiffness: 460, damping: 34 }}
                    className="absolute inset-0 rounded-lg border"
                    style={{
                      background: "var(--mpb-primary-soft)",
                      borderColor: "var(--mpb-primary-border)",
                    }}
                  />
                ) : null}
                <Icon className="relative z-10 h-3.5 w-3.5" />
                <span className="relative z-10">{item.label}</span>
              </button>
            );
          })}
        </nav>
      </div>

      <div className="flex flex-wrap items-center gap-2">
        <button
          type="button"
          disabled={!running}
          onClick={onOpenPairing}
          title={running ? "生成一次性二维码配对手机客户端" : "启动远程隧道桥后可扫码配对"}
          className="inline-flex h-8.5 cursor-pointer items-center gap-1.5 rounded-lg border px-3.5 text-[13px] font-semibold transition active:scale-[0.97] disabled:cursor-not-allowed disabled:opacity-45"
          style={
            running
              ? {
                  background: "var(--mpb-primary)",
                  borderColor: "var(--mpb-primary)",
                  color: "var(--mpb-primary-fg)",
                }
              : {
                  background: "var(--mpb-card)",
                  borderColor: "var(--mpb-border)",
                  color: "var(--mpb-muted)",
                }
          }
        >
          <QrCode className="h-3.5 w-3.5" />
          <span>扫码配对</span>
        </button>

        {running ? (
          <button
            type="button"
            disabled={stopping || busyAction === "restart"}
            onClick={onStop}
            title="点击停止远程隧道桥服务"
            className="inline-flex h-8.5 cursor-pointer items-center gap-1.5 rounded-lg border px-3.5 text-[13px] font-semibold transition active:scale-[0.97] disabled:cursor-not-allowed disabled:opacity-55"
            style={{
              background: "var(--mpb-danger-soft)",
              borderColor: "var(--mpb-danger-border)",
              color: "var(--mpb-danger)",
            }}
          >
            {stopping ? (
              <Loader2 className="h-3.5 w-3.5 animate-spin" />
            ) : (
              <Square className="h-3 w-3 fill-current" />
            )}
            <span>{stopping ? "正在停止…" : "停止服务"}</span>
          </button>
        ) : (
          <button
            type="button"
            disabled={notInstalled || starting}
            onClick={onStart}
            title={notInstalled ? "请先在「核心与日志」页面安装 EasyTier 核心" : "启动远程隧道桥"}
            className="inline-flex h-8.5 cursor-pointer items-center gap-1.5 rounded-lg border px-3.5 text-[13px] font-semibold transition active:scale-[0.97] disabled:cursor-not-allowed disabled:opacity-55"
            style={
              notInstalled
                ? {
                    background: "var(--mpb-amber-soft)",
                    borderColor: "var(--mpb-amber-border)",
                    color: "var(--mpb-amber)",
                  }
                : {
                    background: "var(--mpb-primary)",
                    borderColor: "var(--mpb-primary)",
                    color: "var(--mpb-primary-fg)",
                  }
            }
          >
            {starting ? (
              <Loader2 className="h-3.5 w-3.5 animate-spin" />
            ) : (
              <Play className="h-3.5 w-3.5 fill-current" />
            )}
            <span>{notInstalled ? "核心未就绪" : starting ? "正在启动…" : "启动服务"}</span>
          </button>
        )}

        <button
          type="button"
          onClick={onRefresh}
          title="刷新当前页面数据"
          aria-label="刷新当前页面数据"
          className="inline-flex h-8.5 w-8.5 cursor-pointer items-center justify-center rounded-lg border transition active:scale-95"
          style={{
            background: "var(--mpb-card)",
            borderColor: "var(--mpb-border)",
            color: "var(--mpb-fg)",
          }}
        >
          <RefreshCw className={`h-4 w-4 ${refreshing ? "animate-spin" : ""}`} />
        </button>
      </div>
    </header>
  );
}
