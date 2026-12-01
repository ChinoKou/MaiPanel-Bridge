import {
  AlertTriangle,
  CheckCircle2,
  Download,
  FolderInput,
  RefreshCw,
  Terminal,
  Trash2,
  X,
} from "lucide-react";
import { AnimatePresence, motion } from "motion/react";
import { useEffect, useState } from "react";

import { formatBytes, formatTimestamp } from "@/lib/format";
import type { BinaryStatus, LogEntry, LogLevelFilter } from "@/types/bridge";

interface CoreAndLogsPageProps {
  binary: BinaryStatus | null;
  savedMirrorUrl: string;
  logs: LogEntry[];
  logLevel: LogLevelFilter;
  onChangeLogLevel: (level: LogLevelFilter) => void;
  onDownloadCore: (mirrorUrl: string) => void;
  onImportCore: (localPath: string) => void;
  onRefreshLogs: () => void;
  onClearLogs: () => void;
}

const PHASE_LABELS: Record<string, string> = {
  preparing: "准备下载通道…",
  downloading: "正在下载 EasyTier 官方发行包…",
  verifying: "正在校验官方 SHA-256 摘要…",
  extracting: "正在解压 easytier-core、easytier-cli 与运行库…",
  done: "下载与校验完成",
  failed: "下载失败",
};

function DownloadCoreDialog({
  open,
  version,
  savedMirrorUrl,
  running,
  onClose,
  onConfirm,
}: {
  open: boolean;
  version: string;
  savedMirrorUrl: string;
  running: boolean;
  onClose: () => void;
  onConfirm: (mirrorUrl: string) => void;
}) {
  const [mirrorUrlDraft, setMirrorUrlDraft] = useState<string | null>(null);
  const mirrorUrl = mirrorUrlDraft ?? savedMirrorUrl;

  useEffect(() => {
    if (!open) return;
    const prevMinHeight = document.body.style.minHeight;
    document.body.style.minHeight = "max(var(--maibot-viewport-height, 640px), 420px)";
    return () => {
      document.body.style.minHeight = prevMinHeight;
    };
  }, [open]);

  const handleClose = () => {
    setMirrorUrlDraft(null);
    onClose();
  };

  const handleSubmit = () => {
    onConfirm(mirrorUrl.trim());
    setMirrorUrlDraft(null);
    onClose();
  };

  return (
    <AnimatePresence>
      {open ? (
        <motion.div
          key="mpb-download-core-backdrop"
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
              aria-label="下载 EasyTier 核心"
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
                    <h3 className="m-0 text-[15px] font-bold">下载 EasyTier 核心（{version}）</h3>
                    <p className="mt-1 mb-0 text-xs" style={{ color: "var(--mpb-muted)" }}>
                      默认自动通过内置官方及加速镜像下载，并校验 SHA-256 提取 Core 与 CLI。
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

                <label className="flex flex-col gap-1.5 text-xs">
                  <span className="font-semibold">
                    自定义镜像前缀或 .zip 下载地址
                    <span className="ml-1 font-normal" style={{ color: "var(--mpb-muted)" }}>
                      （选填，留空使用内置多镜像）
                    </span>
                  </span>
                  <input
                    value={mirrorUrl}
                    onChange={(ev) => setMirrorUrlDraft(ev.target.value)}
                    placeholder="https://example.com/..."
                    className="h-9 rounded-lg border px-3 font-mono text-xs outline-none"
                    style={{
                      background: "var(--mpb-card-soft)",
                      borderColor: "var(--mpb-border)",
                      color: "var(--mpb-fg)",
                    }}
                  />
                </label>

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
                    disabled={running}
                    onClick={handleSubmit}
                    className="inline-flex h-8.5 cursor-pointer items-center gap-1.5 rounded-lg border px-3.5 text-[12.5px] font-semibold transition active:scale-[0.97] disabled:opacity-50"
                    style={{
                      background: "var(--mpb-primary)",
                      borderColor: "var(--mpb-primary)",
                      color: "var(--mpb-primary-fg)",
                    }}
                  >
                    <Download className="h-3.5 w-3.5" />
                    <span>{running ? "下载中…" : "开始下载并校验"}</span>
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

function ImportCoreDialog({
  open,
  onClose,
  onConfirm,
}: {
  open: boolean;
  onClose: () => void;
  onConfirm: (localPath: string) => void;
}) {
  const [localPath, setLocalPath] = useState("");
  const [errorText, setErrorText] = useState("");

  useEffect(() => {
    if (!open) return;
    const prevMinHeight = document.body.style.minHeight;
    document.body.style.minHeight = "max(var(--maibot-viewport-height, 640px), 420px)";
    return () => {
      document.body.style.minHeight = prevMinHeight;
    };
  }, [open]);

  const handleClose = () => {
    setErrorText("");
    onClose();
  };

  const handleSubmit = () => {
    const cleaned = localPath.trim();
    if (!cleaned) {
      setErrorText("请输入宿主机本地官方 .zip 压缩包路径");
      return;
    }
    if (!cleaned.toLowerCase().endsWith(".zip")) {
      setErrorText("仅支持官方 .zip 压缩包文件，不支持目录或裸可执行文件");
      return;
    }
    onConfirm(cleaned);
    setLocalPath("");
    setErrorText("");
    onClose();
  };

  return (
    <AnimatePresence>
      {open ? (
        <motion.div
          key="mpb-import-core-backdrop"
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
              aria-label="本地导入 EasyTier 核心"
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
                    <h3 className="m-0 text-[15px] font-bold">本地导入 EasyTier 核心</h3>
                    <p className="mt-1 mb-0 text-xs" style={{ color: "var(--mpb-muted)" }}>
                      填写宿主机本地与当前平台匹配的 EasyTier 官方 .zip 压缩包路径，导入前会校验官方
                      SHA-256 摘要。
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

                <input
                  autoFocus
                  value={localPath}
                  onChange={(ev) => {
                    setLocalPath(ev.target.value);
                    if (errorText) setErrorText("");
                  }}
                  onKeyDown={(ev) => {
                    if (ev.key === "Enter") {
                      ev.preventDefault();
                      handleSubmit();
                    }
                  }}
                  placeholder="例如 C:\downloads\easytier-windows-x86_64-v2.7.1.zip"
                  className="h-9 rounded-lg border px-3 font-mono text-xs outline-none"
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
                    <FolderInput className="h-3.5 w-3.5" />
                    <span>确认导入</span>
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

export function CoreAndLogsPage({
  binary,
  savedMirrorUrl,
  logs,
  logLevel,
  onChangeLogLevel,
  onDownloadCore,
  onImportCore,
  onRefreshLogs,
  onClearLogs,
}: CoreAndLogsPageProps) {
  const [downloadDialogOpen, setDownloadDialogOpen] = useState(false);
  const [importDialogOpen, setImportDialogOpen] = useState(false);

  const versionLabel = binary?.version ?? "v2.7.1";
  const dl = binary?.download;
  const pct = dl ? Math.round((dl.progress || 0) * 100) : 0;

  return (
    <div className="flex flex-col divide-y" style={{ borderColor: "var(--mpb-border)" }}>
      <section className="flex flex-col gap-3.5 p-5" style={{ borderColor: "var(--mpb-border)" }}>
        <div className="flex items-start justify-between gap-4 max-md:flex-col">
          <div className="min-w-0 flex-1">
            <div className="flex flex-wrap items-center gap-2">
              <h2 className="m-0 text-[15px] font-bold">EasyTier 核心（{versionLabel}）</h2>

              <span
                className="inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-[11px] font-semibold"
                style={
                  binary?.installed
                    ? {
                        background: "var(--mpb-primary-soft)",
                        borderColor: "var(--mpb-primary-border)",
                        color: "var(--mpb-primary)",
                      }
                    : {
                        background: "var(--mpb-amber-soft)",
                        borderColor: "var(--mpb-amber-border)",
                        color: "var(--mpb-amber)",
                      }
                }
              >
                {binary?.installed ? (
                  <CheckCircle2 className="h-3 w-3" />
                ) : (
                  <AlertTriangle className="h-3 w-3" />
                )}
                <span>
                  {binary?.installed
                    ? "Core 已就绪"
                    : binary?.missing_runtime_files.length
                      ? `缺少 ${binary.missing_runtime_files.join(" / ")}`
                      : "Core 未安装"}
                </span>
              </span>

              <span
                className="inline-flex items-center rounded-full border px-2 py-0.5 text-[11px] font-semibold"
                style={
                  binary?.cli_installed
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
                <span>{binary?.cli_installed ? "CLI 就绪" : "CLI 未提取"}</span>
              </span>
            </div>

            <div className="mt-1.5 font-mono text-xs" style={{ color: "var(--mpb-muted)" }}>
              平台：{binary?.platform ?? "-"} · 目标包：{binary?.asset_name ?? "-"}
            </div>
            {binary?.binary_path ? (
              <div
                className="mt-1 font-mono text-[11.5px] break-all"
                style={{ color: "var(--mpb-muted)" }}
              >
                Core 路径：{binary.binary_path}
              </div>
            ) : null}
            {binary?.cli_path ? (
              <div
                className="mt-0.5 font-mono text-[11.5px] break-all"
                style={{ color: "var(--mpb-muted)" }}
              >
                CLI 路径：{binary.cli_path}
              </div>
            ) : null}
          </div>

          <div className="flex shrink-0 flex-wrap items-center justify-end gap-2">
            <button
              type="button"
              onClick={() => setImportDialogOpen(true)}
              className="inline-flex h-8.5 cursor-pointer items-center gap-1.5 rounded-[9px] border px-3 text-[12.5px] font-semibold transition active:scale-[0.97]"
              style={{
                background: "var(--mpb-card)",
                borderColor: "var(--mpb-border)",
                color: "var(--mpb-fg)",
              }}
            >
              <FolderInput className="h-3.5 w-3.5" />
              <span>本地导入</span>
            </button>

            <button
              type="button"
              disabled={dl?.running}
              onClick={() => setDownloadDialogOpen(true)}
              className="inline-flex h-8.5 cursor-pointer items-center gap-1.5 rounded-lg border px-3.5 text-[13px] font-semibold transition active:scale-[0.97] disabled:opacity-50"
              style={{
                background: "var(--mpb-primary)",
                borderColor: "var(--mpb-primary)",
                color: "var(--mpb-primary-fg)",
              }}
            >
              <Download className="h-3.5 w-3.5" />
              <span>{dl?.running ? "下载中…" : "下载安装"}</span>
            </button>
          </div>
        </div>

        {binary?.installed && !binary.cli_installed ? (
          <div
            className="flex items-center gap-2 rounded-xl border px-3.5 py-2.5 text-xs"
            style={{
              background: "var(--mpb-amber-soft)",
              borderColor: "var(--mpb-amber-border)",
            }}
          >
            <AlertTriangle className="h-4 w-4 shrink-0" style={{ color: "var(--mpb-amber)" }} />
            <span>
              当前仅检测到 easytier-core，缺少同级 easytier-cli。点击右上角「下载安装」或通过
              「本地导入」重新导入官方压缩包即可补齐。
            </span>
          </div>
        ) : null}

        {dl?.running ? (
          <div className="flex flex-col gap-1.5">
            <div className="flex justify-between text-xs font-semibold">
              <span>{PHASE_LABELS[dl.phase] ?? dl.phase}</span>
              <span className="font-mono tabular-nums">
                {dl.total_bytes > 0
                  ? `${formatBytes(dl.downloaded_bytes)} / ${formatBytes(dl.total_bytes)} (${pct}%)`
                  : `${formatBytes(dl.downloaded_bytes)}`}
              </span>
            </div>
            <div
              className="h-1.5 overflow-hidden rounded-full"
              style={{ background: "var(--mpb-surface)" }}
            >
              <div
                className="mpb-shimmer-bar h-full rounded-full transition-[width] duration-300"
                style={{ width: `${Math.max(6, pct)}%` }}
              />
            </div>
          </div>
        ) : dl?.error ? (
          <div
            className="rounded-xl border px-3 py-2 text-xs"
            style={{
              background: "var(--mpb-danger-soft)",
              borderColor: "var(--mpb-danger-border)",
              color: "var(--mpb-danger)",
            }}
          >
            {dl.error}
          </div>
        ) : null}
      </section>

      <section className="flex flex-col gap-3 p-5" style={{ borderColor: "var(--mpb-border)" }}>
        <div className="flex flex-wrap items-center justify-between gap-2.5">
          <div className="flex items-center gap-2 text-[14.5px] font-bold">
            <Terminal className="h-4 w-4" style={{ color: "var(--mpb-primary)" }} />
            <span>日志</span>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <div
              className="inline-flex items-center rounded-lg border p-0.5"
              style={{ background: "var(--mpb-surface)", borderColor: "var(--mpb-border)" }}
            >
              {(["ALL", "INFO", "WARN", "ERROR"] as const).map((lvl) => (
                <button
                  key={lvl}
                  type="button"
                  onClick={() => onChangeLogLevel(lvl)}
                  className="h-7 cursor-pointer rounded-md px-2.5 font-mono text-xs font-semibold transition"
                  style={
                    logLevel === lvl
                      ? { background: "var(--mpb-card)", color: "var(--mpb-fg)" }
                      : { color: "var(--mpb-muted)" }
                  }
                >
                  {lvl === "ALL" ? "全部" : lvl}
                </button>
              ))}
            </div>

            <button
              type="button"
              onClick={onRefreshLogs}
              className="inline-flex h-8 cursor-pointer items-center gap-1 rounded-lg border px-2.5 text-xs font-semibold transition active:scale-[0.97]"
              style={{
                background: "var(--mpb-card)",
                borderColor: "var(--mpb-border)",
                color: "var(--mpb-fg)",
              }}
            >
              <RefreshCw className="h-3.5 w-3.5" />
              <span>刷新</span>
            </button>

            <button
              type="button"
              onClick={onClearLogs}
              className="inline-flex h-8 cursor-pointer items-center gap-1 rounded-lg border px-2.5 text-xs font-semibold transition active:scale-[0.97]"
              style={{
                background: "var(--mpb-card)",
                borderColor: "var(--mpb-border)",
                color: "var(--mpb-fg)",
              }}
            >
              <Trash2 className="h-3.5 w-3.5" />
              <span>清空</span>
            </button>
          </div>
        </div>

        <div
          className="max-h-[420px] min-h-[200px] overflow-auto rounded-xl border p-3.5 font-mono text-xs leading-relaxed"
          style={{
            background: "var(--mpb-term-bg)",
            borderColor: "var(--mpb-term-border)",
            color: "var(--mpb-term-fg)",
          }}
        >
          {logs.length === 0 ? (
            <div className="opacity-65">暂无当前级别的运行日志</div>
          ) : (
            logs.map((entry, idx) => {
              const color =
                entry.level === "ERROR"
                  ? "#f87171"
                  : entry.level === "WARN"
                    ? "#fbbf24"
                    : "#6ee7b7";
              return (
                <div key={`${entry.timestamp}-${idx}`} className="py-0.5 break-all">
                  <span className="opacity-55">[{formatTimestamp(entry.timestamp)}]</span>{" "}
                  <span style={{ color }} className="font-bold">
                    [{entry.level}]
                  </span>{" "}
                  <span>{entry.message}</span>
                </div>
              );
            })
          )}
        </div>
      </section>

      <DownloadCoreDialog
        open={downloadDialogOpen}
        version={versionLabel}
        savedMirrorUrl={savedMirrorUrl}
        running={Boolean(dl?.running)}
        onClose={() => setDownloadDialogOpen(false)}
        onConfirm={onDownloadCore}
      />

      <ImportCoreDialog
        open={importDialogOpen}
        onClose={() => setImportDialogOpen(false)}
        onConfirm={onImportCore}
      />
    </div>
  );
}
