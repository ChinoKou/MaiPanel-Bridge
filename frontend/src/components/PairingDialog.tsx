import { Check, Copy, KeyRound, Loader2, RefreshCw, Server, Smartphone } from "lucide-react";
import { AnimatePresence, motion } from "motion/react";
import { useEffect, useState } from "react";

import { copyToClipboard } from "@/lib/format";
import type { PairedDeviceEvent, PairingPayload } from "@/types/bridge";

export type PairingVisualPhase = "idle" | "waiting" | "awaiting_login" | "paired";

interface PairingDialogProps {
  open: boolean;
  running: boolean;
  certFingerprintShort: string;
  activePairing: PairingPayload | null;
  visualPhase: PairingVisualPhase;
  pendingDevice: { deviceId: string; deviceModel: string; keyShort: string };
  pairedSuccessEvent: PairedDeviceEvent | null;
  generating: boolean;
  cancelling: boolean;
  onRegenerate: () => void;
  onCancelPairing: () => void;
  onFinishPaired: () => void;
  onToast: (message: string, tone?: "ok" | "err") => void;
}

const RING_CIRCUMFERENCE = 2 * Math.PI * 16;

function WaitingQrView({ activePairing }: { activePairing: PairingPayload }) {
  const [nowSec, setNowSec] = useState(() => Date.now() / 1000);

  useEffect(() => {
    const timer = window.setInterval(() => {
      setNowSec(Date.now() / 1000);
    }, 500);
    return () => window.clearInterval(timer);
  }, []);

  const ttl = activePairing.ttl_seconds || 120;
  const remainingSec = Math.max(0, Math.ceil(activePairing.expires_at - nowSec));
  const isExpired = remainingSec <= 0;
  const ringRatio = Math.max(0, Math.min(1, remainingSec / ttl));
  const ringOffset = RING_CIRCUMFERENCE * (1 - ringRatio);

  return (
    <div className="flex flex-col gap-4">
      <div className="flex items-center justify-between gap-3">
        <div className="min-w-0">
          <div className="text-[15px] font-bold">{isExpired ? "配对码已过期" : "等待扫码配对"}</div>
          <div className="mt-0.5 text-xs" style={{ color: "var(--mpb-muted)" }}>
            在 MaiPanel 隧道桥接页扫码或粘贴配对码
          </div>
        </div>

        <div className="relative flex h-10 w-10 shrink-0 items-center justify-center">
          <svg className="h-10 w-10 -rotate-90" viewBox="0 0 40 40" aria-hidden="true">
            <circle
              cx="20"
              cy="20"
              r="16"
              fill="none"
              stroke="var(--mpb-border)"
              strokeWidth="3.2"
            />
            <circle
              cx="20"
              cy="20"
              r="16"
              fill="none"
              stroke={remainingSec <= 30 ? "var(--mpb-amber)" : "var(--mpb-primary)"}
              strokeWidth="3.2"
              strokeLinecap="round"
              strokeDasharray={RING_CIRCUMFERENCE.toFixed(2)}
              strokeDashoffset={ringOffset.toFixed(2)}
              style={{ transition: "stroke-dashoffset 0.5s linear, stroke 0.25s ease" }}
            />
          </svg>
          <span
            className="absolute text-[10.5px] font-bold tabular-nums"
            style={{
              color: remainingSec <= 30 && !isExpired ? "var(--mpb-amber)" : "var(--mpb-fg)",
            }}
          >
            {remainingSec}s
          </span>
        </div>
      </div>

      <div className="relative mx-auto h-[228px] w-[228px] overflow-hidden rounded-xl border border-black/15 bg-white p-3 shadow-sm">
        <span
          className="pointer-events-none absolute top-1.5 left-1.5 h-4 w-4 border-t-[2.5px] border-l-[2.5px]"
          style={{ borderColor: "var(--mpb-primary)" }}
        />
        <span
          className="pointer-events-none absolute top-1.5 right-1.5 h-4 w-4 border-t-[2.5px] border-r-[2.5px]"
          style={{ borderColor: "var(--mpb-primary)" }}
        />
        <span
          className="pointer-events-none absolute bottom-1.5 left-1.5 h-4 w-4 border-b-[2.5px] border-l-[2.5px]"
          style={{ borderColor: "var(--mpb-primary)" }}
        />
        <span
          className="pointer-events-none absolute right-1.5 bottom-1.5 h-4 w-4 border-r-[2.5px] border-b-[2.5px]"
          style={{ borderColor: "var(--mpb-primary)" }}
        />

        <div
          className={`h-full w-full transition ${isExpired ? "opacity-30 blur-[3px] grayscale" : ""}`}
          dangerouslySetInnerHTML={{ __html: activePairing.qr_svg }}
        />

        {!isExpired ? (
          <div
            className="mpb-qr-laser pointer-events-none absolute top-2 right-2.5 left-2.5 h-8 rounded"
            aria-hidden="true"
          />
        ) : (
          <div className="absolute inset-0 flex items-center justify-center bg-white/85 text-xs font-semibold text-[#1c221d]">
            <span>配对码已过期</span>
          </div>
        )}
      </div>

      <input
        type="text"
        readOnly
        aria-label="配对码"
        value={activePairing.pairing_code}
        onClick={(ev) => ev.currentTarget.select()}
        className="h-8.5 w-full border px-2.5 font-mono text-[11px] outline-none"
        style={{
          borderRadius: "var(--mpb-radius)",
          background: "var(--mpb-card-soft)",
          borderColor: "var(--mpb-border)",
          color: "var(--mpb-fg)",
        }}
      />
    </div>
  );
}

function AwaitingLoginStage({
  certFingerprintShort,
  deviceModel,
  deviceKeyShort,
  expiresAt,
}: {
  certFingerprintShort: string;
  deviceModel: string;
  deviceKeyShort: string;
  expiresAt: number;
}) {
  const [nowSec, setNowSec] = useState(() => Date.now() / 1000);

  useEffect(() => {
    const timer = window.setInterval(() => setNowSec(Date.now() / 1000), 1000);
    return () => window.clearInterval(timer);
  }, []);

  const remainingSec = Math.max(0, Math.ceil(expiresAt - nowSec));
  const mins = Math.floor(remainingSec / 60);
  const secs = remainingSec % 60;
  const countdownText = mins > 0 ? `${mins}:${String(secs).padStart(2, "0")}` : `${secs} 秒`;

  return (
    <div className="flex flex-col gap-4">
      <div className="flex items-center justify-between gap-3">
        <div className="min-w-0">
          <div className="text-[15px] font-bold">正在等待设备登录</div>
          <div className="mt-0.5 text-xs" style={{ color: "var(--mpb-muted)" }}>
            隧道与设备公钥已核验，等待访问令牌验证
          </div>
        </div>
        {expiresAt > 0 ? (
          <span
            className="shrink-0 rounded-md border px-2 py-0.5 font-mono text-[11px] font-semibold tabular-nums"
            style={{
              background: "var(--mpb-card-soft)",
              borderColor: "var(--mpb-border)",
              color: remainingSec <= 30 ? "var(--mpb-amber)" : "var(--mpb-muted)",
            }}
          >
            {countdownText}
          </span>
        ) : null}
      </div>

      {/* 合并一体化状态卡片：上方展示两端互联，下方展示核验步骤 */}
      <div
        className="w-full overflow-hidden border"
        style={{
          borderRadius: "var(--mpb-radius)",
          background: "var(--mpb-card-soft)",
          borderColor: "var(--mpb-border)",
        }}
      >
        <div className="flex items-center gap-2 px-4 py-4">
          <motion.div
            initial={{ x: -8, opacity: 0.7 }}
            animate={{ x: 0, opacity: 1 }}
            className="flex min-w-0 flex-1 flex-col items-center gap-1.5 text-center"
          >
            <div
              className="grid h-9 w-9 shrink-0 place-items-center rounded-full"
              style={{ background: "var(--mpb-primary-soft)", color: "var(--mpb-primary)" }}
            >
              <Server className="h-4 w-4" />
            </div>
            <div className="w-full truncate text-xs font-bold">MaiBot 宿主机</div>
            <div
              className="w-full truncate font-mono text-[10px]"
              style={{ color: "var(--mpb-muted)" }}
              title={certFingerprintShort || undefined}
            >
              {certFingerprintShort || "安全通道已就绪"}
            </div>
          </motion.div>

          <div className="flex w-16 shrink-0 flex-col items-center gap-1.5">
            <motion.div
              animate={{ scale: [1, 1.08, 1] }}
              transition={{ duration: 1.5, repeat: Number.POSITIVE_INFINITY }}
              className="grid h-8 w-8 place-items-center rounded-full"
              style={{ background: "var(--mpb-primary)", color: "var(--mpb-primary-fg)" }}
            >
              <KeyRound className="h-3.5 w-3.5" />
            </motion.div>
            <div
              className="relative h-1.5 w-full overflow-hidden rounded-full"
              style={{ background: "var(--mpb-surface)" }}
            >
              <div
                className="mpb-packet-fwd absolute top-0 left-0 h-full w-1/3 rounded-full"
                style={{ background: "var(--mpb-primary)" }}
              />
            </div>
            <div
              className="relative h-1.5 w-full overflow-hidden rounded-full"
              style={{ background: "var(--mpb-surface)" }}
            >
              <div
                className="mpb-packet-rev absolute top-0 left-0 h-full w-1/3 rounded-full"
                style={{ background: "var(--mpb-ok)" }}
              />
            </div>
          </div>

          <motion.div
            initial={{ x: 8, opacity: 0.7 }}
            animate={{ x: 0, opacity: 1 }}
            className="flex min-w-0 flex-1 flex-col items-center gap-1.5 text-center"
          >
            <div
              className="grid h-9 w-9 shrink-0 place-items-center rounded-full"
              style={{ background: "var(--mpb-ok-soft)", color: "var(--mpb-ok)" }}
            >
              <Smartphone className="h-4 w-4" />
            </div>
            <div className="w-full truncate text-xs font-bold" title={deviceModel || "MaiPanel"}>
              {deviceModel || "MaiPanel"}
            </div>
            <div
              className="w-full truncate font-mono text-[10px]"
              style={{ color: "var(--mpb-muted)" }}
              title={deviceKeyShort || undefined}
            >
              {deviceKeyShort || "密钥已核验"}
            </div>
          </motion.div>
        </div>

        <div
          className="flex flex-col gap-2.5 border-t px-4 py-3 text-[12.5px]"
          style={{ borderColor: "var(--mpb-border)" }}
        >
          <motion.div
            initial={{ opacity: 0, y: 4 }}
            animate={{ opacity: 1, y: 0 }}
            className="flex items-center gap-2.5"
          >
            <span
              className="grid h-5 w-5 shrink-0 place-items-center rounded-full"
              style={{ background: "var(--mpb-ok)", color: "#ffffff" }}
            >
              <Check className="h-3 w-3 stroke-[3]" />
            </span>
            <span className="font-medium">已建立安全隧道并核验设备密钥</span>
          </motion.div>

          <motion.div
            initial={{ opacity: 0, y: 4 }}
            animate={{ opacity: 1, y: 0 }}
            transition={{ delay: 0.12 }}
            className="flex items-center gap-2.5"
          >
            <span
              className="grid h-5 w-5 shrink-0 place-items-center rounded-full"
              style={{ background: "var(--mpb-primary-soft)", color: "var(--mpb-primary)" }}
            >
              <Loader2 className="h-3.5 w-3.5 animate-spin" />
            </span>
            <span className="font-semibold" style={{ color: "var(--mpb-primary)" }}>
              等待在 MaiPanel 输入访问令牌完成登录…
            </span>
          </motion.div>
        </div>
      </div>
    </div>
  );
}

export function PairingDialog({
  open,
  running,
  certFingerprintShort,
  activePairing,
  visualPhase,
  pendingDevice,
  pairedSuccessEvent,
  generating,
  cancelling,
  onRegenerate,
  onCancelPairing,
  onFinishPaired,
  onToast,
}: PairingDialogProps) {
  const [copiedPairingId, setCopiedPairingId] = useState<string | null>(null);
  const copied = open && activePairing !== null && copiedPairingId === activePairing.pairing_id;

  useEffect(() => {
    if (!open) return;
    const prevMinHeight = document.body.style.minHeight;
    document.body.style.minHeight = "max(var(--maibot-viewport-height, 640px), 520px)";
    return () => {
      document.body.style.minHeight = prevMinHeight;
    };
  }, [open]);

  const handleCopy = async () => {
    if (!activePairing) return;
    const pairingId = activePairing.pairing_id;
    const ok = await copyToClipboard(activePairing.pairing_code);
    if (ok) {
      setCopiedPairingId(pairingId);
      onToast("已复制配对码到剪贴板", "ok");
      window.setTimeout(() => {
        setCopiedPairingId((prev) => (prev === pairingId ? null : prev));
      }, 1800);
    } else {
      onToast("请点击输入框手动复制配对码", "err");
    }
  };

  return (
    <AnimatePresence>
      {open ? (
        <motion.div
          key="mpb-pairing-backdrop"
          initial={{ opacity: 0 }}
          animate={{ opacity: 1 }}
          exit={{ opacity: 0 }}
          transition={{ duration: 0.16 }}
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
              aria-label="设备配对"
              initial={{ opacity: 0, scale: 0.96, y: 10 }}
              animate={{ opacity: 1, scale: 1, y: 0 }}
              exit={{ opacity: 0, scale: 0.96, y: 8 }}
              transition={{ duration: 0.2, ease: [0.22, 1, 0.36, 1] }}
              onClick={(ev) => ev.stopPropagation()}
              className="mpb-card-surface flex max-h-[calc(var(--maibot-viewport-height,100vh)-32px)] w-full max-w-[400px] flex-col overflow-hidden border"
            >
              <div className="flex flex-col gap-4 overflow-x-hidden overflow-y-auto p-5">
                <AnimatePresence mode="wait">
                  {generating && visualPhase !== "awaiting_login" && visualPhase !== "paired" ? (
                    <motion.div
                      key="pair-loading"
                      initial={{ opacity: 0 }}
                      animate={{ opacity: 1 }}
                      exit={{ opacity: 0 }}
                      className="flex min-h-[204px] flex-col items-center justify-center gap-2.5 text-xs"
                      style={{ color: "var(--mpb-muted)" }}
                    >
                      <Loader2
                        className="h-6 w-6 animate-spin"
                        style={{ color: "var(--mpb-primary)" }}
                      />
                      <span>正在生成一次性配对二维码…</span>
                    </motion.div>
                  ) : visualPhase === "waiting" && activePairing ? (
                    <motion.div
                      key={`pair-wait-${activePairing.pairing_id}`}
                      initial={{ opacity: 0, y: 6 }}
                      animate={{ opacity: 1, y: 0 }}
                      exit={{ opacity: 0, y: -6 }}
                      transition={{ duration: 0.18 }}
                    >
                      <WaitingQrView key={activePairing.pairing_id} activePairing={activePairing} />
                    </motion.div>
                  ) : visualPhase === "awaiting_login" ? (
                    <motion.div
                      key="pair-awaiting-login"
                      initial={{ opacity: 0, scale: 0.98 }}
                      animate={{ opacity: 1, scale: 1 }}
                      exit={{ opacity: 0, scale: 0.98 }}
                      transition={{ duration: 0.22 }}
                    >
                      <AwaitingLoginStage
                        certFingerprintShort={certFingerprintShort}
                        deviceModel={pendingDevice.deviceModel}
                        deviceKeyShort={pendingDevice.keyShort}
                        expiresAt={activePairing?.expires_at ?? 0}
                      />
                    </motion.div>
                  ) : visualPhase === "paired" && pairedSuccessEvent ? (
                    <motion.div
                      key="pair-done"
                      initial={{ opacity: 0, scale: 0.96 }}
                      animate={{ opacity: 1, scale: 1 }}
                      exit={{ opacity: 0 }}
                      transition={{ duration: 0.22 }}
                      className="flex flex-col items-center gap-4 py-4 text-center"
                    >
                      <motion.div
                        initial={{ scale: 0.4, rotate: -16 }}
                        animate={{ scale: 1, rotate: 0 }}
                        transition={{ type: "spring", stiffness: 400, damping: 18 }}
                        className="grid h-16 w-16 place-items-center rounded-full"
                        style={{ background: "var(--mpb-ok)" }}
                      >
                        <svg viewBox="0 0 36 36" className="h-9 w-9">
                          <motion.path
                            d="M8.5 18.5 L15 25 L27.5 11.5"
                            fill="none"
                            stroke="#ffffff"
                            strokeWidth="3.2"
                            strokeLinecap="round"
                            strokeLinejoin="round"
                            initial={{ pathLength: 0 }}
                            animate={{ pathLength: 1 }}
                            transition={{ duration: 0.42, delay: 0.1, ease: "easeOut" }}
                          />
                        </svg>
                      </motion.div>
                      <div>
                        <div className="text-[16px] font-bold" style={{ color: "var(--mpb-ok)" }}>
                          配对完成
                        </div>
                        <div className="mt-1.5 text-xs" style={{ color: "var(--mpb-muted)" }}>
                          设备「{pairedSuccessEvent.device_name}」已验证并加入已授权设备列表
                        </div>
                      </div>
                    </motion.div>
                  ) : (
                    <motion.div
                      key="pair-empty"
                      initial={{ opacity: 0 }}
                      animate={{ opacity: 1 }}
                      className="flex min-h-[160px] flex-col items-center justify-center gap-3 text-center text-xs"
                      style={{ color: "var(--mpb-muted)" }}
                    >
                      <span>{running ? "尚未生成配对码" : "请先启动远程隧道桥"}</span>
                    </motion.div>
                  )}
                </AnimatePresence>

                {/* 底部操作区（无顶栏、无分割线、无右上角关闭叉） */}
                {visualPhase === "paired" ? (
                  <div className="flex items-center justify-end">
                    <button
                      type="button"
                      onClick={onFinishPaired}
                      className="inline-flex h-8.5 cursor-pointer items-center rounded-lg px-5 text-[13px] font-semibold transition active:scale-[0.97]"
                      style={{
                        background: "var(--mpb-primary)",
                        color: "var(--mpb-primary-fg)",
                      }}
                    >
                      完成
                    </button>
                  </div>
                ) : running && visualPhase === "waiting" && activePairing && !generating ? (
                  <div className="grid grid-cols-3 gap-2">
                    <button
                      type="button"
                      onClick={handleCopy}
                      className="inline-flex h-8.5 cursor-pointer items-center justify-center gap-1.5 rounded-lg px-2.5 text-[12.5px] font-semibold transition active:scale-[0.97]"
                      style={{
                        background: "var(--mpb-primary)",
                        color: "var(--mpb-primary-fg)",
                      }}
                    >
                      {copied ? (
                        <Check className="h-3.5 w-3.5 shrink-0" />
                      ) : (
                        <Copy className="h-3.5 w-3.5 shrink-0" />
                      )}
                      <span>{copied ? "已复制" : "复制配对码"}</span>
                    </button>

                    <button
                      type="button"
                      disabled={generating || cancelling}
                      onClick={onRegenerate}
                      className="inline-flex h-8.5 cursor-pointer items-center justify-center gap-1.5 rounded-lg border px-2.5 text-[12.5px] font-semibold transition active:scale-[0.97] disabled:opacity-50"
                      style={{
                        background: "var(--mpb-card)",
                        borderColor: "var(--mpb-border)",
                        color: "var(--mpb-fg)",
                      }}
                    >
                      <RefreshCw
                        className={`h-3.5 w-3.5 shrink-0 ${generating ? "animate-spin" : ""}`}
                      />
                      <span>重新生成</span>
                    </button>

                    <button
                      type="button"
                      disabled={cancelling}
                      onClick={onCancelPairing}
                      className="inline-flex h-8.5 cursor-pointer items-center justify-center gap-1.5 rounded-lg border px-2.5 text-[12.5px] font-semibold transition active:scale-[0.97] disabled:opacity-50"
                      style={{
                        background: "var(--mpb-danger-soft)",
                        borderColor: "var(--mpb-danger-border)",
                        color: "var(--mpb-danger)",
                      }}
                    >
                      {cancelling ? (
                        <Loader2 className="h-3.5 w-3.5 shrink-0 animate-spin" />
                      ) : null}
                      <span>终止配对</span>
                    </button>
                  </div>
                ) : (
                  <div className="flex items-center justify-end gap-2">
                    <button
                      type="button"
                      disabled={cancelling}
                      onClick={onCancelPairing}
                      className="inline-flex h-8.5 cursor-pointer items-center gap-1.5 rounded-lg border px-3.5 text-[12.5px] font-semibold transition active:scale-[0.97] disabled:opacity-50"
                      style={{
                        background: "var(--mpb-danger-soft)",
                        borderColor: "var(--mpb-danger-border)",
                        color: "var(--mpb-danger)",
                      }}
                    >
                      {cancelling ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : null}
                      <span>终止配对</span>
                    </button>
                  </div>
                )}
              </div>
            </motion.div>
          </div>
        </motion.div>
      ) : null}
    </AnimatePresence>
  );
}
