import {
  AlertTriangle,
  Check,
  Clock,
  Copy,
  Database,
  HelpCircle,
  Minus,
  Plus,
  RefreshCw,
  RotateCcw,
  Save,
  Server,
  Trash2,
  X,
} from "lucide-react";
import { AnimatePresence, motion } from "motion/react";
import { useEffect, useMemo, useState } from "react";

import {
  copyToClipboard,
  formatRelativeTime,
  normalizePeerUri,
  splitPeerProtocol,
} from "@/lib/format";
import type { PollStatus, PublicNodeItem } from "@/types/bridge";

interface NodesPageProps {
  running: boolean;
  nodes: PublicNodeItem[];
  fetchedAt: number;
  fetchError: string;
  poll: PollStatus | null;
  onlyOnline: boolean;
  selectedPeers: Set<string>;
  customPeers: string[];
  relayWarning: boolean;
  dirty: boolean;
  saving: boolean;
  restarting: boolean;
  refreshingDir: boolean;
  savingPoll: boolean;
  onToggleOnlyOnline: (value: boolean) => void;
  onTogglePeer: (address: string) => void;
  onSetPeersBatch: (addresses: string[], selected: boolean) => void;
  onAddCustomPeers: (peers: string[]) => void;
  onRemovePeer: (address: string) => void;
  onClearAllPeers: () => void;
  onRefreshDirectory: () => void;
  onSavePeers: (restartAfter: boolean) => void;
  onSavePollConfig: (enabled: boolean, intervalMinutes: number) => void;
  onToast: (message: string, tone?: "ok" | "err") => void;
}

const PEER_URI_PATTERN = /^[a-z][a-z0-9+.-]*:\/\/[^\s]+$/i;
const MAX_INITIAL_PEERS = 16;
const PUBLIC_NODES_SOURCE_URL = "https://ruixuan.online/uptime/easytierv2";

function protocolBadgeStyle(proto: string): {
  color: string;
  background: string;
  borderColor: string;
} {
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
    borderColor: `color-mix(in srgb, ${colorVar} 28%, transparent)`,
  };
}

function formatUptimePct(value: number | null): string {
  if (value === null || !Number.isFinite(value)) return "-";
  const fixed = Number(value.toFixed(1));
  return `${fixed}%`;
}

function renderMonitorLatencyBadge(
  latencyMs: number | null,
  isOnline: boolean,
): { text: string; style: { background: string; color: string } } {
  if (!isOnline || latencyMs === null || !Number.isFinite(latencyMs)) {
    return {
      text: "-",
      style: { background: "var(--mpb-surface)", color: "var(--mpb-muted)" },
    };
  }
  return {
    text: `${latencyMs} ms`,
    style:
      latencyMs < 60
        ? { background: "var(--mpb-ok-soft)", color: "var(--mpb-ok)" }
        : latencyMs < 150
          ? { background: "var(--mpb-amber-soft)", color: "var(--mpb-amber)" }
          : { background: "var(--mpb-danger-soft)", color: "var(--mpb-danger)" },
  };
}

function AddCustomNodeDialog({
  open,
  existingAddresses,
  remainingSlots,
  onClose,
  onConfirm,
}: {
  open: boolean;
  existingAddresses: Set<string>;
  remainingSlots: number;
  onClose: () => void;
  onConfirm: (peers: string[]) => void;
}) {
  const [rawText, setRawText] = useState("");
  const [errorText, setErrorText] = useState("");

  useEffect(() => {
    if (!open) return;
    const prevMinHeight = document.body.style.minHeight;
    document.body.style.minHeight = "max(var(--maibot-viewport-height, 640px), 460px)";
    return () => {
      document.body.style.minHeight = prevMinHeight;
    };
  }, [open]);

  const handleClose = () => {
    setErrorText("");
    onClose();
  };

  const handleSubmit = () => {
    const parts = rawText
      .split(/[,，\n\r\s]+/)
      .map((item) => normalizePeerUri(item))
      .filter(Boolean);

    if (parts.length === 0) {
      setErrorText("请输入至少一个 EasyTier 节点地址");
      return;
    }
    const invalid = parts.find((item) => !PEER_URI_PATTERN.test(item));
    if (invalid) {
      setErrorText(`节点格式无效：${invalid}（需包含协议头，如 tcp:// 或 wss://）`);
      return;
    }

    const uniqueNew = Array.from(new Set(parts)).filter((item) => !existingAddresses.has(item));
    if (uniqueNew.length === 0) {
      setErrorText("输入的节点已存在于当前初始节点列表中");
      return;
    }
    if (uniqueNew.length > remainingSlots) {
      setErrorText(
        remainingSlots <= 0
          ? `初始节点已达上限（${MAX_INITIAL_PEERS} 个），请先移除部分节点再添加`
          : `最多还可添加 ${remainingSlots} 个节点（上限 ${MAX_INITIAL_PEERS} 个）`,
      );
      return;
    }

    onConfirm(uniqueNew);
    setRawText("");
    setErrorText("");
    onClose();
  };

  return (
    <AnimatePresence>
      {open ? (
        <motion.div
          key="mpb-custom-node-backdrop"
          initial={{ opacity: 0 }}
          animate={{ opacity: 1 }}
          exit={{ opacity: 0 }}
          transition={{ duration: 0.16 }}
          onClick={handleClose}
          className="fixed inset-0 z-50 bg-black/45 backdrop-blur-[2px]"
        >
          <div
            className="fixed right-0 left-0 flex items-center justify-center p-4"
            style={{
              top: "var(--maibot-viewport-top, 0px)",
              height: "var(--maibot-viewport-height, 100vh)",
            }}
          >
            <motion.div
              role="dialog"
              aria-modal="true"
              aria-label="添加自定义节点"
              initial={{ opacity: 0, scale: 0.96, y: 10 }}
              animate={{ opacity: 1, scale: 1, y: 0 }}
              exit={{ opacity: 0, scale: 0.96, y: 8 }}
              transition={{ duration: 0.18, ease: [0.22, 1, 0.36, 1] }}
              onClick={(ev) => ev.stopPropagation()}
              className="mpb-card-surface flex max-h-[calc(var(--maibot-viewport-height,100vh)-32px)] w-full max-w-[440px] flex-col overflow-hidden border"
            >
              <div className="flex flex-col gap-4 overflow-y-auto p-5">
                <div className="flex items-start justify-between gap-3">
                  <div>
                    <h3 className="m-0 text-[15px] font-bold">添加自定义节点</h3>
                    <p className="mt-1 mb-0 text-xs" style={{ color: "var(--mpb-muted)" }}>
                      输入自建或他人分享的 EasyTier 节点地址（支持逗号或换行分隔多个）。
                    </p>
                  </div>
                  <button
                    type="button"
                    aria-label="关闭窗口"
                    onClick={handleClose}
                    className="inline-flex h-7 w-7 shrink-0 cursor-pointer items-center justify-center rounded-lg transition hover:opacity-80"
                    style={{ color: "var(--mpb-muted)" }}
                  >
                    <X className="h-4 w-4" />
                  </button>
                </div>

                <textarea
                  rows={4}
                  autoFocus
                  value={rawText}
                  onChange={(ev) => {
                    setRawText(ev.target.value);
                    if (errorText) setErrorText("");
                  }}
                  placeholder={"tcp://your-host:11010\nwss://relay.example.cn"}
                  className="w-full resize-none rounded-lg border p-3 font-mono text-[12.5px] leading-relaxed outline-none"
                  style={{
                    background: "var(--mpb-card-soft)",
                    borderColor: errorText ? "var(--mpb-danger-border)" : "var(--mpb-border)",
                    color: "var(--mpb-fg)",
                  }}
                />

                {errorText ? (
                  <div className="text-xs font-medium" style={{ color: "var(--mpb-danger)" }}>
                    {errorText}
                  </div>
                ) : null}

                <div className="flex items-center justify-end gap-2">
                  <button
                    type="button"
                    onClick={handleClose}
                    className="inline-flex h-8.5 cursor-pointer items-center rounded-lg border px-3.5 text-[12.5px] font-semibold transition active:scale-[0.97]"
                    style={{
                      background: "var(--mpb-card)",
                      borderColor: "var(--mpb-border)",
                      color: "var(--mpb-fg)",
                    }}
                  >
                    取消
                  </button>
                  <button
                    type="button"
                    onClick={handleSubmit}
                    className="inline-flex h-8.5 cursor-pointer items-center gap-1.5 rounded-lg border px-3.5 text-[12.5px] font-semibold transition active:scale-[0.97]"
                    style={{
                      background: "var(--mpb-primary)",
                      borderColor: "var(--mpb-primary)",
                      color: "var(--mpb-primary-fg)",
                    }}
                  >
                    <Plus className="h-3.5 w-3.5" />
                    <span>添加到初始节点</span>
                  </button>
                </div>
              </div>
            </motion.div>
          </div>
        </motion.div>
      ) : null}
    </AnimatePresence>
  );
}

export function NodesPage({
  running,
  nodes,
  fetchedAt,
  fetchError,
  poll,
  onlyOnline,
  selectedPeers,
  customPeers,
  relayWarning,
  dirty,
  saving,
  restarting,
  refreshingDir,
  savingPoll,
  onToggleOnlyOnline,
  onTogglePeer,
  onSetPeersBatch,
  onAddCustomPeers,
  onRemovePeer,
  onClearAllPeers,
  onRefreshDirectory,
  onSavePeers,
  onSavePollConfig,
  onToast,
}: NodesPageProps) {
  const [customDialogOpen, setCustomDialogOpen] = useState(false);
  const [pollEnabledDraft, setPollEnabledDraft] = useState<boolean | null>(null);
  const [pollIntervalDraft, setPollIntervalDraft] = useState<string | null>(null);
  const [copiedSource, setCopiedSource] = useState(false);

  const effectivePollEnabled = pollEnabledDraft ?? poll?.enabled ?? false;
  const effectivePollInterval = pollIntervalDraft ?? String(poll?.interval_minutes ?? 15);
  const pollDirty =
    poll !== null &&
    (effectivePollEnabled !== poll.enabled ||
      Number(effectivePollInterval) !== poll.interval_minutes);

  const publicAddressSet = useMemo(() => new Set(nodes.map((item) => item.address)), [nodes]);

  const effectivePeers = useMemo(() => {
    const seen = new Set<string>();
    const list: Array<{ address: string; isCustom: boolean }> = [];
    for (const addr of selectedPeers) {
      const normalized = normalizePeerUri(addr);
      if (normalized && !seen.has(normalized)) {
        seen.add(normalized);
        list.push({ address: normalized, isCustom: !publicAddressSet.has(normalized) });
      }
    }
    for (const addr of customPeers) {
      const normalized = normalizePeerUri(addr);
      if (normalized && !seen.has(normalized)) {
        seen.add(normalized);
        list.push({ address: normalized, isCustom: true });
      }
    }
    return list;
  }, [selectedPeers, customPeers, publicAddressSet]);

  const existingPeerSet = useMemo(
    () => new Set(effectivePeers.map((item) => item.address)),
    [effectivePeers],
  );

  const selectedVisibleCount = useMemo(
    () => nodes.filter((node) => selectedPeers.has(node.address)).length,
    [nodes, selectedPeers],
  );
  const allVisibleSelected = nodes.length > 0 && selectedVisibleCount === nodes.length;
  const someVisibleSelected = selectedVisibleCount > 0 && !allVisibleSelected;

  const handleToggleAllVisible = () => {
    if (nodes.length === 0) return;
    const addresses = nodes.map((node) => node.address);
    onSetPeersBatch(addresses, !allVisibleSelected);
  };

  const handleSavePoll = () => {
    const parsed = Number.parseInt(effectivePollInterval, 10);
    const clamped = Number.isFinite(parsed) ? Math.max(5, Math.min(1440, parsed)) : 15;
    onSavePollConfig(effectivePollEnabled, clamped);
    setPollEnabledDraft(null);
    setPollIntervalDraft(null);
  };

  const handleCopySourceUrl = async () => {
    const ok = await copyToClipboard(PUBLIC_NODES_SOURCE_URL);
    if (ok) {
      setCopiedSource(true);
      onToast("已复制数据来源地址，请在浏览器中打开", "ok");
      window.setTimeout(() => setCopiedSource(false), 1800);
    } else {
      onToast(`请手动复制：${PUBLIC_NODES_SOURCE_URL}`, "err");
    }
  };

  return (
    <div className="flex flex-col divide-y" style={{ borderColor: "var(--mpb-border)" }}>
      {/* 1. 初始节点区 */}
      <section className="flex flex-col gap-3.5 p-5" style={{ borderColor: "var(--mpb-border)" }}>
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex flex-wrap items-center gap-2">
            <Server className="h-4.5 w-4.5" style={{ color: "var(--mpb-primary)" }} />
            <h2 className="m-0 text-[15px] font-bold">
              初始节点（{effectivePeers.length} / {MAX_INITIAL_PEERS}）
            </h2>

            <span className="group relative inline-flex items-center">
              <button
                type="button"
                aria-label="初始节点说明"
                className="inline-flex h-5 w-5 cursor-help items-center justify-center rounded-full opacity-60 transition hover:opacity-100 focus:opacity-100 focus:outline-none"
                style={{ color: "var(--mpb-muted)" }}
              >
                <HelpCircle className="h-3.5 w-3.5" />
              </button>
              <span
                role="tooltip"
                className="pointer-events-none invisible absolute top-full left-0 z-30 mt-2 w-80 rounded-lg border p-3 text-[11.5px] leading-relaxed font-normal opacity-0 shadow-md transition-opacity group-focus-within:visible group-focus-within:opacity-100 group-hover:visible group-hover:opacity-100"
                style={{
                  background: "var(--mpb-card)",
                  borderColor: "var(--mpb-border)",
                  color: "var(--mpb-fg)",
                }}
              >
                <span className="block font-semibold">EasyTier 不分服务端/客户端。</span>
                <span className="mt-1 block" style={{ color: "var(--mpb-muted)" }}>
                  · 填写“初始节点” = 插上网线，直接加入已有网络。
                </span>
                <span className="mt-0.5 block" style={{ color: "var(--mpb-muted)" }}>
                  · 无论直接还是间接连通（通过其他节点搭桥），都能组网互通。
                </span>
                <span className="mt-1 block" style={{ color: "var(--mpb-muted)" }}>
                  初始节点可使用自己搭建的、他人分享的，或下方勾选的公共节点。
                </span>
              </span>
            </span>

            {dirty ? (
              <span
                className="rounded-full border px-2 py-0.5 text-[11px] font-semibold"
                style={{
                  background: "var(--mpb-amber-soft)",
                  borderColor: "var(--mpb-amber-border)",
                  color: "var(--mpb-amber)",
                }}
              >
                有未保存改动
              </span>
            ) : null}
          </div>

          <div className="flex flex-wrap items-center gap-2">
            {effectivePeers.length > 0 ? (
              <button
                type="button"
                disabled={saving}
                onClick={onClearAllPeers}
                className="inline-flex h-8.5 cursor-pointer items-center gap-1.5 rounded-[9px] border px-2.5 text-xs font-semibold transition active:scale-[0.97] disabled:opacity-50"
                style={{
                  background: "var(--mpb-card)",
                  borderColor: "var(--mpb-border)",
                  color: "var(--mpb-muted)",
                }}
              >
                <Trash2 className="h-3.5 w-3.5" />
                <span>清空选择</span>
              </button>
            ) : null}

            <button
              type="button"
              onClick={() => setCustomDialogOpen(true)}
              className="inline-flex h-8.5 cursor-pointer items-center gap-1.5 rounded-[9px] border px-3 text-[12.5px] font-semibold transition active:scale-[0.97]"
              style={{
                background: "var(--mpb-card)",
                borderColor: "var(--mpb-border)",
                color: "var(--mpb-fg)",
              }}
            >
              <Plus className="h-3.5 w-3.5" />
              <span>添加自定义节点</span>
            </button>

            <button
              type="button"
              disabled={saving || restarting}
              onClick={() => onSavePeers(false)}
              className="inline-flex h-8.5 cursor-pointer items-center gap-1.5 rounded-lg border px-3.5 text-[13px] font-semibold transition active:scale-[0.97] disabled:opacity-50"
              style={{
                background: "var(--mpb-primary)",
                borderColor: "var(--mpb-primary)",
                color: "var(--mpb-primary-fg)",
              }}
            >
              <Save className="h-3.5 w-3.5" />
              <span>{saving ? "保存中…" : "保存节点配置"}</span>
            </button>

            {running && effectivePeers.length > 0 ? (
              <button
                type="button"
                disabled={saving || restarting}
                onClick={() => onSavePeers(true)}
                className="inline-flex h-8.5 cursor-pointer items-center gap-1.5 rounded-[9px] border px-3 text-[12.5px] font-semibold transition active:scale-[0.97] disabled:opacity-50"
                style={{
                  background: "var(--mpb-primary-soft)",
                  borderColor: "var(--mpb-primary-border)",
                  color: "var(--mpb-primary)",
                }}
              >
                <RotateCcw className={`h-3.5 w-3.5 ${restarting ? "animate-spin" : ""}`} />
                <span>保存并重启生效</span>
              </button>
            ) : null}
          </div>
        </div>

        {running && effectivePeers.length === 0 ? (
          <div
            className="flex items-center gap-2 rounded-xl border px-3.5 py-2.5 text-xs"
            style={{
              background: "var(--mpb-amber-soft)",
              borderColor: "var(--mpb-amber-border)",
            }}
          >
            <AlertTriangle className="h-4 w-4 shrink-0" style={{ color: "var(--mpb-amber)" }} />
            <span>远程隧道桥当前正在运行，至少需保留 1 个节点才能保存；如需清空请先停止服务。</span>
          </div>
        ) : null}

        {relayWarning ? (
          <div
            className="flex items-center gap-2 rounded-xl border px-3.5 py-2.5 text-xs"
            style={{
              background: "var(--mpb-amber-soft)",
              borderColor: "var(--mpb-amber-border)",
            }}
          >
            <AlertTriangle className="h-4 w-4 shrink-0" style={{ color: "var(--mpb-amber)" }} />
            <span>
              当前选择的公共节点均不支持中转，受限 NAT
              环境下建议至少保留一个「可中转」节点或自建中转节点。
            </span>
          </div>
        ) : null}

        {effectivePeers.length === 0 ? (
          <div
            className="rounded-xl border border-dashed px-4 py-5 text-center text-xs"
            style={{
              background: "var(--mpb-card-soft)",
              borderColor: "var(--mpb-border)",
              color: "var(--mpb-muted)",
            }}
          >
            当前初始节点为空（未运行时可保存为空；启动远程隧道桥前需至少配置 1 个节点）。
          </div>
        ) : (
          <div className="flex flex-wrap gap-2">
            {effectivePeers.map((entry) => {
              const { proto, host } = splitPeerProtocol(entry.address);
              const protoStyle = protocolBadgeStyle(proto);
              return (
                <div
                  key={entry.address}
                  className="inline-flex items-center gap-2 rounded-xl border px-3 py-1.5 text-xs"
                  style={{
                    background: "var(--mpb-card-soft)",
                    borderColor: "var(--mpb-primary-border)",
                  }}
                >
                  <span
                    className="rounded border px-1.5 py-0.5 font-mono text-[10.5px] font-bold uppercase"
                    style={protoStyle}
                  >
                    {proto}
                  </span>
                  <span className="font-mono font-semibold" title={entry.address}>
                    {host}
                  </span>
                  <span
                    className="rounded px-1.5 py-0.5 text-[10.5px]"
                    style={{ background: "var(--mpb-surface)", color: "var(--mpb-muted)" }}
                  >
                    {entry.isCustom ? "自定义" : "公共"}
                  </span>
                  <button
                    type="button"
                    onClick={() => onRemovePeer(entry.address)}
                    className="cursor-pointer opacity-60 transition hover:opacity-100"
                    title="从初始节点移除"
                  >
                    <X className="h-3.5 w-3.5" />
                  </button>
                </div>
              );
            })}
          </div>
        )}
      </section>

      {/* 2. 公共节点列表区 */}
      <section className="flex flex-col gap-3.5 p-5" style={{ borderColor: "var(--mpb-border)" }}>
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex flex-wrap items-center gap-2.5 text-xs">
            <Database className="h-4 w-4" style={{ color: "var(--mpb-primary)" }} />
            <span className="inline-flex items-center gap-1.5">
              <span className="text-[14px] font-bold">公共节点</span>
              <span className="group relative inline-flex items-center">
                <button
                  type="button"
                  aria-label="公共节点说明"
                  className="inline-flex h-5 w-5 cursor-help items-center justify-center rounded-full opacity-60 transition hover:opacity-100 focus:opacity-100 focus:outline-none"
                  style={{ color: "var(--mpb-muted)" }}
                >
                  <HelpCircle className="h-3.5 w-3.5" />
                </button>
                <span
                  role="tooltip"
                  className="pointer-events-none invisible absolute top-full left-0 z-30 mt-2 w-72 rounded-lg border p-3 text-[11.5px] leading-relaxed font-normal opacity-0 shadow-md transition-opacity group-focus-within:visible group-focus-within:opacity-100 group-hover:visible group-hover:opacity-100"
                  style={{
                    background: "var(--mpb-card)",
                    borderColor: "var(--mpb-border)",
                    color: "var(--mpb-fg)",
                  }}
                >
                  <span className="block font-semibold">公共节点由社区公益维护。</span>
                  <span className="mt-1 block" style={{ color: "var(--mpb-muted)" }}>
                    · 仅作开箱即用与临时备选，请合理使用。
                  </span>
                  <span className="mt-0.5 block" style={{ color: "var(--mpb-muted)" }}>
                    · 感谢监测站与各位共享节点的维护者；长期使用建议自建节点。
                  </span>
                </span>
              </span>
            </span>
            <span style={{ color: "var(--mpb-muted)" }}>
              上次同步：{fetchedAt > 0 ? formatRelativeTime(fetchedAt) : "尚无在线记录"}
            </span>
          </div>

          <div className="flex flex-wrap items-center gap-2 text-xs">
            <label
              className="inline-flex h-8 cursor-pointer items-center gap-2 rounded-lg border px-2.5 font-medium select-none"
              style={{ background: "var(--mpb-card-soft)", borderColor: "var(--mpb-border)" }}
            >
              <input
                type="checkbox"
                checked={onlyOnline}
                onChange={(ev) => onToggleOnlyOnline(ev.target.checked)}
                className="sr-only"
              />
              <span
                className="relative h-4 w-7.5 rounded-full transition-colors"
                style={{
                  background: onlyOnline ? "var(--mpb-primary)" : "var(--mpb-border-strong)",
                }}
              >
                <span
                  className="absolute top-0.5 left-0.5 h-3 w-3 rounded-full bg-white shadow transition-transform"
                  style={{ transform: onlyOnline ? "translateX(14px)" : "translateX(0)" }}
                />
              </span>
              <span>仅看在线</span>
            </label>

            <label
              className="inline-flex h-8 cursor-pointer items-center gap-1.5 rounded-lg border px-2.5 select-none"
              style={{ background: "var(--mpb-card-soft)", borderColor: "var(--mpb-border)" }}
            >
              <input
                type="checkbox"
                checked={effectivePollEnabled}
                onChange={(ev) => setPollEnabledDraft(ev.target.checked)}
                className="accent-[var(--mpb-primary)]"
              />
              <span>定时轮询</span>
            </label>

            <div
              className="inline-flex h-8 items-center gap-1.5 rounded-lg border px-2.5"
              style={{ background: "var(--mpb-card-soft)", borderColor: "var(--mpb-border)" }}
            >
              <Clock className="h-3.5 w-3.5" style={{ color: "var(--mpb-muted)" }} />
              <span style={{ color: "var(--mpb-muted)" }}>周期</span>
              <input
                type="number"
                min={5}
                max={1440}
                disabled={!effectivePollEnabled}
                value={effectivePollInterval}
                onChange={(ev) => setPollIntervalDraft(ev.target.value)}
                className="w-14 rounded border px-1.5 py-0.5 text-center font-mono text-xs outline-none disabled:opacity-45"
                style={{
                  background: "var(--mpb-card)",
                  borderColor: "var(--mpb-border)",
                  color: "var(--mpb-fg)",
                }}
              />
              <span style={{ color: "var(--mpb-muted)" }}>分钟</span>
            </div>

            {pollDirty ? (
              <button
                type="button"
                disabled={savingPoll}
                onClick={handleSavePoll}
                className="inline-flex h-8 cursor-pointer items-center rounded-lg px-2.5 font-semibold"
                style={{
                  background: "var(--mpb-primary)",
                  color: "var(--mpb-primary-fg)",
                }}
              >
                {savingPoll ? "保存中…" : "应用轮询"}
              </button>
            ) : null}

            <button
              type="button"
              disabled={refreshingDir || Boolean(poll?.running)}
              onClick={onRefreshDirectory}
              className="inline-flex h-8 cursor-pointer items-center gap-1.5 rounded-lg border px-2.5 font-semibold transition active:scale-[0.97] disabled:opacity-50"
              style={{
                background: "var(--mpb-card)",
                borderColor: "var(--mpb-border)",
                color: "var(--mpb-fg)",
              }}
            >
              <RefreshCw
                className={`h-3.5 w-3.5 ${refreshingDir || poll?.running ? "animate-spin" : ""}`}
              />
              <span>{refreshingDir || poll?.running ? "同步中…" : "立即同步"}</span>
            </button>
          </div>
        </div>

        {fetchError ? (
          <div
            className="flex items-start gap-2 rounded-xl border px-3 py-2 text-xs"
            style={{
              background: "var(--mpb-amber-soft)",
              borderColor: "var(--mpb-amber-border)",
            }}
          >
            <AlertTriangle
              className="mt-0.5 h-3.5 w-3.5 shrink-0"
              style={{ color: "var(--mpb-amber)" }}
            />
            <span>{fetchError}</span>
          </div>
        ) : null}

        <div
          className="overflow-x-auto rounded-xl border"
          style={{ borderColor: "var(--mpb-border)" }}
        >
          <table className="w-full border-collapse text-left text-[13px]">
            <thead>
              <tr
                className="border-b text-[11.5px] font-semibold"
                style={{
                  background: "var(--mpb-card-soft)",
                  borderColor: "var(--mpb-border)",
                  color: "var(--mpb-muted)",
                }}
              >
                <th className="w-11 py-2.5 pl-3.5">
                  <button
                    type="button"
                    onClick={handleToggleAllVisible}
                    aria-label={allVisibleSelected ? "取消全选当前列表节点" : "全选当前列表节点"}
                    title={
                      allVisibleSelected
                        ? "取消全选"
                        : `全选当前列表（上限 ${MAX_INITIAL_PEERS} 个）`
                    }
                    className="grid h-4.5 w-4.5 cursor-pointer place-items-center rounded border-[1.8px] transition"
                    style={{
                      borderColor:
                        allVisibleSelected || someVisibleSelected
                          ? "var(--mpb-primary)"
                          : "var(--mpb-border-strong)",
                      background:
                        allVisibleSelected || someVisibleSelected
                          ? "var(--mpb-primary)"
                          : "var(--mpb-card)",
                      color: "#ffffff",
                    }}
                  >
                    {allVisibleSelected ? (
                      <Check className="h-3 w-3 stroke-[2.8]" />
                    ) : someVisibleSelected ? (
                      <Minus className="h-3 w-3 stroke-[2.8]" />
                    ) : null}
                  </button>
                </th>
                <th className="w-22 py-2.5 pr-2">协议</th>
                <th className="min-w-[230px] py-2.5 pr-3">节点地址与说明</th>
                <th className="w-22 py-2.5 pr-3">中转</th>
                <th className="w-34 py-2.5 pr-3">负载</th>
                <th className="w-24 py-2.5 pr-3">监测延迟</th>
                <th className="w-22 py-2.5 pr-3 text-right">24h 可用</th>
                <th className="w-22 py-2.5 pr-3.5 text-right">30天可用</th>
              </tr>
            </thead>
            <tbody>
              {nodes.length === 0 ? (
                <tr>
                  <td
                    colSpan={8}
                    className="py-8 text-center text-xs"
                    style={{ color: "var(--mpb-muted)" }}
                  >
                    暂无可用公共节点
                  </td>
                </tr>
              ) : (
                nodes.map((node) => {
                  const selected = selectedPeers.has(node.address);
                  const protoStyle = protocolBadgeStyle(node.protocol);
                  const loadPct =
                    node.load_available && node.max_connections > 0
                      ? Math.round((node.current_connections / node.max_connections) * 100)
                      : null;
                  const loadColor =
                    loadPct === null
                      ? "var(--mpb-primary)"
                      : loadPct >= 90
                        ? "var(--mpb-danger)"
                        : loadPct >= 60
                          ? "var(--mpb-amber)"
                          : "var(--mpb-primary)";
                  const latBadge = renderMonitorLatencyBadge(node.response_time_ms, node.is_online);

                  return (
                    <tr
                      key={node.address}
                      onClick={() => onTogglePeer(node.address)}
                      className={`cursor-pointer border-b transition last:border-b-0 ${
                        node.is_online ? "" : "opacity-55"
                      }`}
                      style={{
                        borderColor: "var(--mpb-border)",
                        background: selected ? "var(--mpb-primary-soft)" : "var(--mpb-card)",
                      }}
                    >
                      <td className="py-2.5 pl-3.5 align-middle">
                        <span
                          className="grid h-4.5 w-4.5 place-items-center rounded border-[1.8px] transition"
                          style={{
                            borderColor: selected
                              ? "var(--mpb-primary)"
                              : "var(--mpb-border-strong)",
                            background: selected ? "var(--mpb-primary)" : "var(--mpb-card)",
                            color: "#ffffff",
                          }}
                        >
                          {selected ? <Check className="h-3 w-3 stroke-[2.8]" /> : null}
                        </span>
                      </td>

                      <td className="py-2.5 pr-2 align-middle">
                        <span
                          className="inline-flex rounded-md border px-2 py-0.5 font-mono text-[11px] font-bold uppercase"
                          style={protoStyle}
                        >
                          {node.protocol}
                        </span>
                      </td>

                      <td className="max-w-[340px] py-2.5 pr-3 align-middle">
                        <div
                          className="truncate font-mono text-[13px] font-semibold"
                          title={node.address}
                        >
                          {node.host_display}
                        </div>
                        <div
                          className="mt-0.5 truncate text-xs"
                          style={{ color: "var(--mpb-muted)" }}
                          title={node.description || node.name}
                        >
                          {node.description || node.name}
                        </div>
                      </td>

                      <td className="py-2.5 pr-3 align-middle">
                        <span
                          className="inline-flex items-center rounded-full border px-2 py-0.5 text-[11px] font-semibold whitespace-nowrap"
                          style={
                            node.allow_relay
                              ? {
                                  background: "var(--mpb-primary-soft)",
                                  borderColor: "var(--mpb-primary-border)",
                                  color: "var(--mpb-primary)",
                                }
                              : {
                                  background: "var(--mpb-surface)",
                                  borderColor: "var(--mpb-border)",
                                  color: "var(--mpb-muted)",
                                }
                          }
                        >
                          {node.allow_relay ? "可中转" : "禁中转"}
                        </span>
                      </td>

                      <td className="py-2.5 pr-3 align-middle">
                        {loadPct !== null ? (
                          <div className="flex flex-col gap-1">
                            <div
                              className="flex justify-between font-mono text-[11px] tabular-nums"
                              style={{ color: "var(--mpb-muted)" }}
                            >
                              <span>
                                {node.current_connections}/{node.max_connections}
                              </span>
                              <span>{loadPct}%</span>
                            </div>
                            <div
                              className="h-1.5 overflow-hidden rounded-full"
                              style={{ background: "var(--mpb-surface)" }}
                            >
                              <div
                                className="h-full rounded-full"
                                style={{
                                  width: `${Math.min(100, Math.max(4, loadPct))}%`,
                                  background: loadColor,
                                }}
                              />
                            </div>
                          </div>
                        ) : (
                          <span className="text-xs" style={{ color: "var(--mpb-muted)" }}>
                            -
                          </span>
                        )}
                      </td>

                      <td className="py-2.5 pr-3 align-middle">
                        <span
                          className="inline-flex rounded-md px-2 py-0.5 font-mono text-xs font-semibold tabular-nums"
                          style={latBadge.style}
                        >
                          {latBadge.text}
                        </span>
                      </td>

                      <td
                        className="py-2.5 pr-3 text-right align-middle font-mono text-xs font-semibold tabular-nums"
                        style={{ color: "var(--mpb-muted)" }}
                      >
                        {node.is_online ? formatUptimePct(node.uptime_24h) : "离线"}
                      </td>

                      <td
                        className="py-2.5 pr-3.5 text-right align-middle font-mono text-xs font-semibold tabular-nums"
                        style={{ color: "var(--mpb-muted)" }}
                      >
                        {formatUptimePct(node.uptime_30d)}
                      </td>
                    </tr>
                  );
                })
              )}
            </tbody>
          </table>
        </div>

        <div
          className="flex flex-wrap items-center justify-end gap-1.5 text-[11.5px]"
          style={{ color: "var(--mpb-muted)" }}
        >
          <span>节点监测数据来源：</span>
          <button
            type="button"
            onClick={() => void handleCopySourceUrl()}
            title="点击复制链接，在浏览器中打开"
            className="inline-flex cursor-pointer items-center gap-1 font-mono underline decoration-dotted underline-offset-3 transition hover:opacity-100"
            style={{
              color: copiedSource ? "var(--mpb-ok)" : "var(--mpb-fg)",
              opacity: copiedSource ? 1 : 0.78,
            }}
          >
            <span>{PUBLIC_NODES_SOURCE_URL}</span>
            {copiedSource ? <Check className="h-3 w-3" /> : <Copy className="h-3 w-3" />}
          </button>
        </div>
      </section>

      <AddCustomNodeDialog
        open={customDialogOpen}
        existingAddresses={existingPeerSet}
        remainingSlots={Math.max(0, MAX_INITIAL_PEERS - effectivePeers.length)}
        onClose={() => setCustomDialogOpen(false)}
        onConfirm={onAddCustomPeers}
      />
    </div>
  );
}
