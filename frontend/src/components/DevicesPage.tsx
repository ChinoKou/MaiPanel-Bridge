import { Check, KeyRound, ListChecks, Minus, Pencil, Smartphone, Trash2, X } from "lucide-react";
import { motion } from "motion/react";
import { useMemo, useState } from "react";

import { formatRelativeTime, formatTimestamp } from "@/lib/format";
import type { DeviceSummary } from "@/types/bridge";

interface DevicesPageProps {
  devices: DeviceSummary[];
  freshlyPairedDeviceId: string;
  onSetAuthorized: (deviceId: string, authorized: boolean) => void;
  onResetSession: (deviceId: string) => void;
  onRename: (deviceId: string, deviceName: string) => void;
  onRemoveDevices: (deviceIds: string[]) => void;
}

export function DevicesPage({
  devices,
  freshlyPairedDeviceId,
  onSetAuthorized,
  onResetSession,
  onRename,
  onRemoveDevices,
}: DevicesPageProps) {
  const [selectionMode, setSelectionMode] = useState(false);
  const [selectedIds, setSelectedIds] = useState<Set<string>>(() => new Set());
  const [editingId, setEditingId] = useState<string | null>(null);
  const [editingName, setEditingName] = useState("");

  const isSelectionMode = selectionMode && devices.length > 0;
  const activeCount = devices.filter((item) => !item.revoked).length;
  const existingIdSet = useMemo(() => new Set(devices.map((item) => item.device_id)), [devices]);
  const validSelectedIds = useMemo(
    () => Array.from(selectedIds).filter((id) => existingIdSet.has(id)),
    [selectedIds, existingIdSet],
  );
  const allSelected = devices.length > 0 && validSelectedIds.length === devices.length;
  const someSelected = validSelectedIds.length > 0 && !allSelected;

  const enterSelectionMode = () => {
    setSelectionMode(true);
    setSelectedIds(new Set());
  };

  const exitSelectionMode = () => {
    setSelectionMode(false);
    setSelectedIds(new Set());
  };

  const toggleSelect = (deviceId: string) => {
    setSelectedIds((prev) => {
      const next = new Set(prev);
      if (next.has(deviceId)) next.delete(deviceId);
      else next.add(deviceId);
      return next;
    });
  };

  const toggleSelectAll = () => {
    if (allSelected) {
      setSelectedIds(new Set());
    } else {
      setSelectedIds(new Set(devices.map((item) => item.device_id)));
    }
  };

  const startEditing = (dev: DeviceSummary) => {
    setEditingId(dev.device_id);
    setEditingName(dev.device_name);
  };

  const commitRename = (deviceId: string) => {
    const trimmed = editingName.trim();
    if (trimmed) {
      onRename(deviceId, trimmed);
    }
    setEditingId(null);
  };

  const handleBatchDelete = () => {
    if (validSelectedIds.length === 0) return;
    onRemoveDevices(validSelectedIds);
    setSelectedIds(new Set());
    setSelectionMode(false);
  };

  return (
    <section className="flex flex-col gap-4 p-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="m-0 text-[15px] font-bold">
            已授权 MaiPanel 设备（已授权 {activeCount} / 总计 {devices.length}）
          </h2>
          <p className="mt-1 mb-0 text-xs" style={{ color: "var(--mpb-muted)" }}>
            设备名称由插件端统一管理；关闭授权、重置会话或删除设备会立即使旧会话凭证失效并断开在线连接。
          </p>
        </div>

        {devices.length > 0 ? (
          <div className="flex items-center gap-2.5">
            {isSelectionMode ? (
              <>
                <button
                  type="button"
                  onClick={toggleSelectAll}
                  className="inline-flex h-8 cursor-pointer items-center gap-2 rounded-lg border px-2.5 text-xs font-semibold transition"
                  style={{
                    background: "var(--mpb-card-soft)",
                    borderColor: "var(--mpb-border)",
                    color: "var(--mpb-fg)",
                  }}
                >
                  <span
                    className="grid h-4 w-4 place-items-center rounded border-[1.6px]"
                    style={{
                      borderColor:
                        allSelected || someSelected
                          ? "var(--mpb-primary)"
                          : "var(--mpb-border-strong)",
                      background:
                        allSelected || someSelected ? "var(--mpb-primary)" : "var(--mpb-card)",
                      color: "#ffffff",
                    }}
                  >
                    {allSelected ? (
                      <Check className="h-2.5 w-2.5 stroke-[3]" />
                    ) : someSelected ? (
                      <Minus className="h-2.5 w-2.5 stroke-[3]" />
                    ) : null}
                  </span>
                  <span>{allSelected ? "取消全选" : "全选"}</span>
                </button>

                <button
                  type="button"
                  disabled={validSelectedIds.length === 0}
                  onClick={handleBatchDelete}
                  className="inline-flex h-8 cursor-pointer items-center gap-1.5 rounded-lg border px-3 text-xs font-semibold transition active:scale-[0.97] disabled:cursor-not-allowed disabled:opacity-45"
                  style={{
                    background: "var(--mpb-danger-soft)",
                    borderColor: "var(--mpb-danger-border)",
                    color: "var(--mpb-danger)",
                  }}
                >
                  <Trash2 className="h-3.5 w-3.5" />
                  <span>
                    {validSelectedIds.length > 0
                      ? `批量删除（${validSelectedIds.length}）`
                      : "批量删除"}
                  </span>
                </button>

                <button
                  type="button"
                  onClick={exitSelectionMode}
                  className="inline-flex h-8 cursor-pointer items-center gap-1 rounded-lg border px-2.5 text-xs font-semibold transition active:scale-[0.97]"
                  style={{
                    background: "var(--mpb-card)",
                    borderColor: "var(--mpb-border)",
                    color: "var(--mpb-muted)",
                  }}
                >
                  <X className="h-3.5 w-3.5" />
                  <span>取消</span>
                </button>
              </>
            ) : (
              <button
                type="button"
                onClick={enterSelectionMode}
                className="inline-flex h-8 cursor-pointer items-center gap-1.5 rounded-lg border px-3 text-xs font-semibold transition active:scale-[0.97]"
                style={{
                  background: "var(--mpb-card-soft)",
                  borderColor: "var(--mpb-border)",
                  color: "var(--mpb-fg)",
                }}
              >
                <ListChecks className="h-3.5 w-3.5" />
                <span>多选</span>
              </button>
            )}
          </div>
        ) : null}
      </div>

      {devices.length === 0 ? (
        <div
          className="rounded-xl border border-dashed px-4 py-10 text-center text-[13px]"
          style={{
            background: "var(--mpb-card-soft)",
            borderColor: "var(--mpb-border)",
            color: "var(--mpb-muted)",
          }}
        >
          尚无已授权的 MaiPanel 设备。返回「概览」启动远程隧道桥并扫码完成登录后，设备将出现在此处。
        </div>
      ) : (
        <div
          className="flex flex-col divide-y rounded-xl border"
          style={{ borderColor: "var(--mpb-border)", background: "var(--mpb-card)" }}
        >
          {devices.map((dev) => {
            const isFresh = dev.device_id === freshlyPairedDeviceId;
            const authorized = !dev.revoked;
            const checked = isSelectionMode && selectedIds.has(dev.device_id);
            const isEditing = editingId === dev.device_id;

            return (
              <motion.div
                key={dev.device_id}
                layout
                initial={isFresh ? { opacity: 0, y: -8 } : false}
                animate={{ opacity: 1, y: 0 }}
                transition={{ duration: 0.2 }}
                className="flex flex-wrap items-center justify-between gap-3 px-4 py-3.5 transition"
                style={{
                  borderColor: "var(--mpb-border)",
                  background: checked
                    ? "var(--mpb-primary-soft)"
                    : isFresh
                      ? "color-mix(in srgb, var(--mpb-ok) 6%, transparent)"
                      : "transparent",
                }}
              >
                <div className="flex min-w-0 flex-1 items-center gap-3">
                  {isSelectionMode ? (
                    <button
                      type="button"
                      onClick={() => toggleSelect(dev.device_id)}
                      aria-label={`选择设备 ${dev.device_name}`}
                      className="grid h-4.5 w-4.5 shrink-0 cursor-pointer place-items-center rounded border-[1.8px] transition"
                      style={{
                        borderColor: checked ? "var(--mpb-primary)" : "var(--mpb-border-strong)",
                        background: checked ? "var(--mpb-primary)" : "var(--mpb-card)",
                        color: "#ffffff",
                      }}
                    >
                      {checked ? <Check className="h-3 w-3 stroke-[2.8]" /> : null}
                    </button>
                  ) : null}

                  <div
                    className="grid h-9.5 w-9.5 shrink-0 place-items-center rounded-xl border"
                    style={
                      authorized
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
                    <Smartphone className="h-4.5 w-4.5" />
                  </div>

                  <div className="min-w-0 flex-1">
                    <div className="flex flex-wrap items-center gap-2">
                      {isEditing ? (
                        <div className="flex items-center gap-1.5">
                          <input
                            autoFocus
                            maxLength={64}
                            value={editingName}
                            onChange={(ev) => setEditingName(ev.target.value)}
                            onKeyDown={(ev) => {
                              if (ev.key === "Enter") commitRename(dev.device_id);
                              if (ev.key === "Escape") setEditingId(null);
                            }}
                            className="h-7.5 w-48 rounded-md border px-2 text-[13px] font-semibold outline-none"
                            style={{
                              background: "var(--mpb-card)",
                              borderColor: "var(--mpb-primary)",
                              color: "var(--mpb-fg)",
                            }}
                          />
                          <button
                            type="button"
                            onClick={() => commitRename(dev.device_id)}
                            aria-label="保存设备名称"
                            className="grid h-7 w-7 cursor-pointer place-items-center rounded-md"
                            style={{
                              background: "var(--mpb-primary)",
                              color: "var(--mpb-primary-fg)",
                            }}
                          >
                            <Check className="h-3.5 w-3.5" />
                          </button>
                          <button
                            type="button"
                            onClick={() => setEditingId(null)}
                            aria-label="取消编辑"
                            className="grid h-7 w-7 cursor-pointer place-items-center rounded-md border"
                            style={{
                              background: "var(--mpb-card)",
                              borderColor: "var(--mpb-border)",
                              color: "var(--mpb-muted)",
                            }}
                          >
                            <X className="h-3.5 w-3.5" />
                          </button>
                        </div>
                      ) : (
                        <>
                          <span className="truncate text-[14px] font-bold">{dev.device_name}</span>
                          <button
                            type="button"
                            onClick={() => startEditing(dev)}
                            title="重命名设备"
                            aria-label={`重命名设备 ${dev.device_name}`}
                            className="inline-flex h-6 w-6 cursor-pointer items-center justify-center rounded-md opacity-55 transition hover:opacity-100"
                            style={{ color: "var(--mpb-muted)" }}
                          >
                            <Pencil className="h-3 w-3" />
                          </button>
                        </>
                      )}

                      {isFresh ? (
                        <span
                          className="rounded-full px-2 py-0.5 text-[10.5px] font-bold"
                          style={{
                            background: "var(--mpb-ok)",
                            color: "#ffffff",
                          }}
                        >
                          刚刚绑定
                        </span>
                      ) : null}
                    </div>

                    <div
                      className="mt-1 flex flex-wrap gap-x-4 gap-y-0.5 font-mono text-[11.5px]"
                      style={{ color: "var(--mpb-muted)" }}
                    >
                      <span>ID：{dev.device_id}</span>
                      <span>公钥指纹：{dev.public_key_short}</span>
                      <span>会话版本：v{dev.session_version}</span>
                    </div>
                    <div
                      className="mt-0.5 flex flex-wrap gap-x-4 gap-y-0.5 text-[11.5px]"
                      style={{ color: "var(--mpb-muted)" }}
                    >
                      <span>配对时间：{formatTimestamp(dev.created_at)}</span>
                      <span>
                        最近活跃：{formatRelativeTime(dev.last_seen_at)}（
                        {formatTimestamp(dev.last_seen_at)}）
                      </span>
                    </div>
                  </div>
                </div>

                <div className="flex shrink-0 items-center gap-3">
                  <label className="inline-flex cursor-pointer items-center gap-2 text-xs font-semibold select-none">
                    <input
                      type="checkbox"
                      checked={authorized}
                      onChange={(ev) => onSetAuthorized(dev.device_id, ev.target.checked)}
                      className="sr-only"
                    />
                    <span style={{ color: authorized ? "var(--mpb-ok)" : "var(--mpb-muted)" }}>
                      {authorized ? "已授权" : "未授权"}
                    </span>
                    <span
                      className="relative h-5 w-9 rounded-full transition-colors"
                      style={{
                        background: authorized ? "var(--mpb-ok)" : "var(--mpb-border-strong)",
                      }}
                    >
                      <span
                        className="absolute top-0.5 left-0.5 h-4 w-4 rounded-full bg-white shadow transition-transform"
                        style={{ transform: authorized ? "translateX(16px)" : "translateX(0)" }}
                      />
                    </span>
                  </label>

                  <button
                    type="button"
                    onClick={() => onResetSession(dev.device_id)}
                    title="使当前会话失效并断开在线连接，手机端需重新输入访问令牌"
                    aria-label={`重置设备 ${dev.device_name} 的会话`}
                    className="inline-flex h-8 cursor-pointer items-center gap-1.5 rounded-lg border px-2.5 text-xs font-semibold transition active:scale-95"
                    style={{
                      background: "var(--mpb-card)",
                      borderColor: "var(--mpb-border)",
                      color: "var(--mpb-fg)",
                    }}
                  >
                    <KeyRound className="h-3.5 w-3.5" />
                    <span>重置会话</span>
                  </button>
                </div>
              </motion.div>
            );
          })}
        </div>
      )}
    </section>
  );
}
