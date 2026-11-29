import { AnimatePresence, motion } from "motion/react";

export interface ToastState {
  id: number;
  message: string;
  tone: "ok" | "err";
}

interface ToastBannerProps {
  toast: ToastState | null;
}

export function ToastBanner({ toast }: ToastBannerProps) {
  return (
    <AnimatePresence>
      {toast ? (
        <motion.div
          key={toast.id}
          initial={{ opacity: 0, y: -14, scale: 0.96 }}
          animate={{ opacity: 1, y: 0, scale: 1 }}
          exit={{ opacity: 0, y: -10, scale: 0.96 }}
          transition={{ type: "spring", stiffness: 420, damping: 28 }}
          role="status"
          aria-live="polite"
          className="fixed top-4 right-5 z-50 flex max-w-[min(440px,calc(100vw-40px))] items-center gap-2.5 rounded-xl border px-4 py-2.5 text-[13px] font-medium shadow-[0_14px_32px_-12px_rgba(0,0,0,0.28)]"
          style={{
            background: "var(--mpb-card)",
            color: toast.tone === "err" ? "var(--mpb-danger)" : "var(--mpb-fg)",
            borderColor:
              toast.tone === "err" ? "var(--mpb-danger-border)" : "var(--mpb-primary-border)",
          }}
        >
          <span
            className="h-2 w-2 shrink-0 rounded-full"
            style={{
              background: toast.tone === "err" ? "var(--mpb-danger)" : "var(--mpb-primary)",
            }}
          />
          <span>{toast.message}</span>
        </motion.div>
      ) : null}
    </AnimatePresence>
  );
}
