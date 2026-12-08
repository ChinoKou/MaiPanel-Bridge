import { AlertTriangle, XCircle } from "lucide-react";
import { AnimatePresence, motion } from "motion/react";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import { CoreAndLogsPage } from "@/components/CoreAndLogsPage";
import { DevicesPage } from "@/components/DevicesPage";
import { NodesPage } from "@/components/NodesPage";
import { OverviewPage } from "@/components/OverviewPage";
import { PairingDialog, type PairingVisualPhase } from "@/components/PairingDialog";
import { ToastBanner, type ToastState } from "@/components/ToastBanner";
import { TopBar } from "@/components/TopBar";
import { TunnelSettingsPage } from "@/components/TunnelSettingsPage";
import { copyToClipboard, extractErrorMessage, normalizePeerUri } from "@/lib/format";
import { bridgeApi, isRunningInMaiBotHost, waitForMaiBotReady } from "@/lib/maibot-bridge";
import type {
  BridgeOverview,
  BridgeSettings,
  LogEntry,
  LogLevelFilter,
  NodesListResponse,
  PairedDeviceEvent,
  PairingPayload,
  RouteKey,
} from "@/types/bridge";

function setsEqual(a: Set<string>, b: Set<string>): boolean {
  if (a.size !== b.size) return false;
  for (const item of a) {
    if (!b.has(item)) return false;
  }
  return true;
}

function arraysEqual(a: string[], b: string[]): boolean {
  if (a.length !== b.length) return false;
  for (let i = 0; i < a.length; i += 1) {
    if (a[i] !== b[i]) return false;
  }
  return true;
}

export function App() {
  const [hostAvailable] = useState(() => isRunningInMaiBotHost());
  const [route, setRoute] = useState<RouteKey>("overview");

  const [overview, setOverview] = useState<BridgeOverview | null>(null);
  const [nodesResponse, setNodesResponse] = useState<NodesListResponse | null>(null);
  const [logs, setLogs] = useState<LogEntry[]>([]);

  const [onlyOnline, setOnlyOnline] = useState(true);
  const [logLevel, setLogLevel] = useState<LogLevelFilter>("ALL");

  const [savedSelectedPeers, setSavedSelectedPeers] = useState<Set<string>>(() => new Set());
  const [selectedPeers, setSelectedPeers] = useState<Set<string>>(() => new Set());
  const [savedCustomPeers, setSavedCustomPeers] = useState<string[]>([]);
  const [customPeers, setCustomPeers] = useState<string[]>([]);

  const [pairingDialogOpen, setPairingDialogOpen] = useState(false);
  const [activePairing, setActivePairing] = useState<PairingPayload | null>(null);
  const [pairingVisualPhase, setPairingVisualPhase] = useState<PairingVisualPhase>("idle");
  const [pendingDevice, setPendingDevice] = useState({
    deviceId: "",
    deviceModel: "",
    keyShort: "",
  });
  const [pairedSuccessEvent, setPairedSuccessEvent] = useState<PairedDeviceEvent | null>(null);
  const [freshlyPairedDeviceId, setFreshlyPairedDeviceId] = useState("");

  const [busyAction, setBusyAction] = useState<string | null>(null);
  const [refreshing, setRefreshing] = useState(false);
  const [toast, setToast] = useState<ToastState | null>(null);

  const dirtyRef = useRef(false);
  const activePairingRef = useRef<PairingPayload | null>(null);
  const pairingVisualPhaseRef = useRef<PairingVisualPhase>("idle");
  const lastHandledPairingIdRef = useRef("");
  const onlyOnlineRef = useRef(true);
  const logLevelRef = useRef<LogLevelFilter>("ALL");
  const toastTimerRef = useRef<number | null>(null);
  const toastSeqRef = useRef(0);

  const peersDirty = useMemo(
    () =>
      !setsEqual(selectedPeers, savedSelectedPeers) || !arraysEqual(customPeers, savedCustomPeers),
    [selectedPeers, savedSelectedPeers, customPeers, savedCustomPeers],
  );

  useEffect(() => {
    dirtyRef.current = peersDirty;
  }, [peersDirty]);

  useEffect(() => {
    activePairingRef.current = activePairing;
  }, [activePairing]);

  useEffect(() => {
    pairingVisualPhaseRef.current = pairingVisualPhase;
  }, [pairingVisualPhase]);

  useEffect(() => {
    onlyOnlineRef.current = onlyOnline;
  }, [onlyOnline]);

  useEffect(() => {
    logLevelRef.current = logLevel;
  }, [logLevel]);

  useEffect(
    () => () => {
      if (toastTimerRef.current !== null) {
        window.clearTimeout(toastTimerRef.current);
      }
    },
    [],
  );

  const showToast = useCallback((message: string, tone: "ok" | "err" = "ok") => {
    if (!message) return;
    toastSeqRef.current += 1;
    setToast({ id: toastSeqRef.current, message, tone });
    if (toastTimerRef.current !== null) window.clearTimeout(toastTimerRef.current);
    toastTimerRef.current = window.setTimeout(() => setToast(null), 3600);
  }, []);

  const syncOverview = useCallback(
    async (silent = false): Promise<BridgeOverview | null> => {
      if (!hostAvailable) return null;
      try {
        const data = await bridgeApi.overview();
        setOverview(data);

        const nextSavedSelected = new Set(data.selected_peers);
        const nextSavedCustom = [...data.custom_peers];
        setSavedSelectedPeers(nextSavedSelected);
        setSavedCustomPeers(nextSavedCustom);
        if (!dirtyRef.current) {
          setSelectedPeers(new Set(data.selected_peers));
          setCustomPeers([...data.custom_peers]);
        }

        const currentPairing = activePairingRef.current;
        const evt = data.last_paired_event;
        if (
          evt &&
          currentPairing &&
          evt.pairing_id === currentPairing.pairing_id &&
          evt.pairing_id !== lastHandledPairingIdRef.current
        ) {
          lastHandledPairingIdRef.current = evt.pairing_id;
          setActivePairing(null);
          setPairedSuccessEvent(evt);
          setFreshlyPairedDeviceId(evt.device_id);
          setPairingVisualPhase("paired");
          showToast(`设备「${evt.device_name}」已完成登录验证并授权`, "ok");
        } else if (data.pairing) {
          setActivePairing(data.pairing);
          if (data.pairing.stage === "awaiting_login") {
            setPendingDevice({
              deviceId: data.pairing.pending_device_id,
              deviceModel: data.pairing.pending_device_model,
              keyShort: data.pairing.pending_key_short,
            });
            setPairingVisualPhase("awaiting_login");
          } else if (pairingVisualPhaseRef.current !== "paired") {
            setPairingVisualPhase("waiting");
          }
        } else if (currentPairing && pairingVisualPhaseRef.current === "awaiting_login") {
          // 客户端主动取消配对或会话超时
          setActivePairing(null);
          setPairingDialogOpen(false);
          setPairingVisualPhase("idle");
          showToast("当前配对流程已结束或已取消", "err");
        }
        return data;
      } catch (error) {
        if (!silent) showToast(extractErrorMessage(error), "err");
        return null;
      }
    },
    [hostAvailable, showToast],
  );

  const syncNodes = useCallback(
    async (params: { onlyOnline?: boolean } = {}): Promise<NodesListResponse | null> => {
      if (!hostAvailable) return null;
      const effectiveOnline = params.onlyOnline ?? onlyOnlineRef.current;
      try {
        const data = await bridgeApi.nodes({ only_online: effectiveOnline });
        setNodesResponse(data);
        if (!dirtyRef.current) {
          setSavedSelectedPeers(new Set(data.selected_peers));
          setSelectedPeers(new Set(data.selected_peers));
          setSavedCustomPeers([...data.custom_peers]);
          setCustomPeers([...data.custom_peers]);
        }
        return data;
      } catch (error) {
        showToast(extractErrorMessage(error), "err");
        return null;
      }
    },
    [hostAvailable, showToast],
  );

  const syncLogs = useCallback(
    async (levelOverride?: LogLevelFilter): Promise<void> => {
      if (!hostAvailable) return;
      try {
        const resp = await bridgeApi.logs(levelOverride ?? logLevelRef.current);
        setLogs(resp.entries);
      } catch (error) {
        showToast(extractErrorMessage(error), "err");
      }
    },
    [hostAvailable, showToast],
  );

  useEffect(() => {
    if (!hostAvailable) return;
    let cancelled = false;
    void (async () => {
      await waitForMaiBotReady();
      if (cancelled) return;
      await syncOverview();
    })();
    return () => {
      cancelled = true;
    };
  }, [hostAvailable, syncOverview]);

  // 配对进行中高频轮询，捕获阶段 1 握手与阶段 2 登录入库事件
  useEffect(() => {
    if (!hostAvailable || !activePairing) return;
    let inFlight = false;
    const timer = window.setInterval(async () => {
      if (inFlight) return;
      if (Date.now() / 1000 >= activePairing.expires_at + 2) return;
      inFlight = true;
      try {
        await syncOverview(true);
      } finally {
        inFlight = false;
      }
    }, 1200);
    return () => window.clearInterval(timer);
  }, [hostAvailable, activePairing, syncOverview]);

  const isBridgeRunning = overview?.state === "running";
  useEffect(() => {
    if (!hostAvailable || !isBridgeRunning || route !== "overview" || activePairing) return;
    let inFlight = false;
    const timer = window.setInterval(async () => {
      if (inFlight) return;
      inFlight = true;
      try {
        await syncOverview(true);
      } finally {
        inFlight = false;
      }
    }, 2000);
    return () => window.clearInterval(timer);
  }, [hostAvailable, isBridgeRunning, route, activePairing, syncOverview]);

  const isDownloading = Boolean(overview?.binary.download.running);
  useEffect(() => {
    if (!hostAvailable || !isDownloading) return;
    let inFlight = false;
    const timer = window.setInterval(async () => {
      if (inFlight) return;
      inFlight = true;
      try {
        await syncOverview(true);
      } finally {
        inFlight = false;
      }
    }, 1500);
    return () => window.clearInterval(timer);
  }, [hostAvailable, isDownloading, syncOverview]);

  const handleNavigate = (nextRoute: RouteKey) => {
    setRoute(nextRoute);
    if (nextRoute === "overview" || nextRoute === "devices" || nextRoute === "tunnel") {
      void syncOverview(true);
    }
    if (nextRoute === "nodes") {
      void syncNodes();
    }
    if (nextRoute === "core") {
      void syncOverview(true);
      void syncLogs();
    }
  };

  const handleRefreshAll = async () => {
    setRefreshing(true);
    try {
      await syncOverview();
      if (route === "nodes") {
        await syncNodes();
      }
      if (route === "core") {
        await syncLogs();
      }
      showToast("状态已刷新", "ok");
    } finally {
      window.setTimeout(() => setRefreshing(false), 260);
    }
  };

  const handleStart = async () => {
    setBusyAction("start");
    try {
      await bridgeApi.start();
      await syncOverview();
      showToast("远程隧道桥已启动", "ok");
    } catch (error) {
      showToast(extractErrorMessage(error), "err");
    } finally {
      setBusyAction(null);
    }
  };

  const handleStop = async () => {
    setBusyAction("stop");
    try {
      await bridgeApi.stop();
      setPairingDialogOpen(false);
      setActivePairing(null);
      setPairedSuccessEvent(null);
      setPairingVisualPhase("idle");
      await syncOverview();
      showToast("远程隧道桥已停止", "ok");
    } catch (error) {
      showToast(extractErrorMessage(error), "err");
    } finally {
      setBusyAction(null);
    }
  };

  const handleGeneratePairing = async () => {
    setBusyAction("pair");
    try {
      const pairing = await bridgeApi.generatePairing();
      setPairedSuccessEvent(null);
      setPendingDevice({ deviceId: "", deviceModel: "", keyShort: "" });
      setActivePairing(pairing);
      setPairingVisualPhase("waiting");
    } catch (error) {
      showToast(extractErrorMessage(error), "err");
    } finally {
      setBusyAction(null);
    }
  };

  const handleOpenPairingDialog = () => {
    setPairingDialogOpen(true);
    const hasValidActive =
      activePairing !== null && activePairing.expires_at > Date.now() / 1000 + 3;
    if (
      overview?.state === "running" &&
      !hasValidActive &&
      pairingVisualPhase !== "awaiting_login" &&
      busyAction !== "pair"
    ) {
      void handleGeneratePairing();
    }
  };

  const handleCancelPairing = async () => {
    setBusyAction("cancel_pair");
    try {
      await bridgeApi.cancelPairing();
      setActivePairing(null);
      setPairedSuccessEvent(null);
      setPendingDevice({ deviceId: "", deviceModel: "", keyShort: "" });
      setPairingVisualPhase("idle");
      setPairingDialogOpen(false);
      await syncOverview(true);
      showToast("已终止当前配对流程", "ok");
    } catch (error) {
      showToast(extractErrorMessage(error), "err");
    } finally {
      setBusyAction(null);
    }
  };

  const handleFinishPaired = () => {
    setPairingDialogOpen(false);
    setPairedSuccessEvent(null);
    setPairingVisualPhase("idle");
  };

  const handleCopyOverlay = async (addr: string) => {
    if (!addr || addr === "-") return;
    const ok = await copyToClipboard(addr);
    if (ok) showToast(`已复制虚拟局域网 WebUI 地址：${addr}`, "ok");
  };

  const handleTogglePeer = (address: string) => {
    const normalized = normalizePeerUri(address);
    if (!normalized) return;
    setSelectedPeers((prev) => {
      const next = new Set(prev);
      if (next.has(normalized)) next.delete(normalized);
      else next.add(normalized);
      return next;
    });
  };

  const handleSetPeersBatch = (addresses: string[], selected: boolean) => {
    setSelectedPeers((prev) => {
      const next = new Set(prev);
      if (!selected) {
        for (const addr of addresses) {
          next.delete(normalizePeerUri(addr));
        }
        return next;
      }
      const maxSelected = Math.max(0, 16 - customPeers.length);
      for (const addr of addresses) {
        const normalized = normalizePeerUri(addr);
        if (!normalized || next.has(normalized)) continue;
        if (next.size >= maxSelected) break;
        next.add(normalized);
      }
      return next;
    });
  };

  const handleAddCustomPeers = (peers: string[]) => {
    setCustomPeers((prev) => {
      const next = [...prev];
      for (const peer of peers) {
        const normalized = normalizePeerUri(peer);
        if (normalized && !next.includes(normalized)) next.push(normalized);
      }
      return next;
    });
  };

  const handleRemovePeer = (address: string) => {
    const normalized = normalizePeerUri(address);
    setSelectedPeers((prev) => {
      if (!prev.has(normalized)) return prev;
      const next = new Set(prev);
      next.delete(normalized);
      return next;
    });
    setCustomPeers((prev) => prev.filter((item) => normalizePeerUri(item) !== normalized));
  };

  const handleClearAllPeers = () => {
    setSelectedPeers(new Set());
    setCustomPeers([]);
  };

  const handleSavePeers = async (restartAfter: boolean) => {
    setBusyAction(restartAfter ? "restart" : "save_peers");
    try {
      const saved = await bridgeApi.savePeers(Array.from(selectedPeers), customPeers);
      setSavedSelectedPeers(new Set(saved.selected_peers));
      setSelectedPeers(new Set(saved.selected_peers));
      setSavedCustomPeers([...saved.custom_peers]);
      setCustomPeers([...saved.custom_peers]);
      dirtyRef.current = false;
      if (restartAfter && overview?.state === "running") {
        await bridgeApi.restart();
        showToast("已保存节点配置并重启远程隧道桥生效", "ok");
      } else {
        showToast(
          saved.effective_peers.length === 0
            ? "已清空生效节点配置"
            : overview?.state === "running"
              ? "已保存节点配置，重启远程隧道桥后生效"
              : "已保存节点配置",
          "ok",
        );
      }
      await syncOverview(true);
      await syncNodes();
    } catch (error) {
      showToast(extractErrorMessage(error), "err");
    } finally {
      setBusyAction(null);
    }
  };

  const handleRefreshDirectory = async () => {
    setBusyAction("refresh_dir");
    try {
      const data = await bridgeApi.refreshNodes();
      setNodesResponse(data);
      await syncOverview(true);
      showToast(
        data.fetch_error ? "目录同步未成功，已保留当前目录数据" : "已同步最新公共节点列表",
        data.fetch_error ? "err" : "ok",
      );
    } catch (error) {
      showToast(extractErrorMessage(error), "err");
    } finally {
      setBusyAction(null);
    }
  };

  const handleSavePollConfig = async (enabled: boolean, intervalMinutes: number) => {
    setBusyAction("save_poll");
    try {
      await bridgeApi.saveSettings({
        nodes_poll_enabled: enabled,
        nodes_poll_interval_minutes: intervalMinutes,
      });
      await syncNodes();
      await syncOverview(true);
      showToast(
        enabled
          ? `已启用后台轮询（每 ${intervalMinutes} 分钟同步一次）`
          : "已关闭公共节点后台自动轮询",
        "ok",
      );
    } catch (error) {
      showToast(extractErrorMessage(error), "err");
    } finally {
      setBusyAction(null);
    }
  };

  const handleSaveSettings = async (next: BridgeSettings, restartAfter: boolean) => {
    setBusyAction(restartAfter ? "restart" : "save_settings");
    try {
      const { service_enabled: _ignored, ...payload } = next;
      void _ignored;
      const res = await bridgeApi.saveSettings(payload);
      if (restartAfter && overview?.state === "running") {
        await bridgeApi.restart();
        showToast("已保存配置并重启远程隧道桥生效", "ok");
      } else {
        showToast(res.restart_required ? "已保存配置，重启远程隧道桥后生效" : "已保存配置", "ok");
      }
      await syncOverview(true);
    } catch (error) {
      showToast(extractErrorMessage(error), "err");
    } finally {
      setBusyAction(null);
    }
  };

  const handleSetDeviceAuthorized = async (deviceId: string, authorized: boolean) => {
    try {
      await bridgeApi.setDeviceAuthorized(deviceId, authorized);
      showToast(
        authorized ? "已开启该设备的隧道授权" : "已关闭该设备的隧道授权并断开在线连接",
        "ok",
      );
      await syncOverview(true);
    } catch (error) {
      showToast(extractErrorMessage(error), "err");
    }
  };

  const handleResetDeviceSession = async (deviceId: string) => {
    try {
      const res = await bridgeApi.resetDeviceSession(deviceId);
      showToast(
        res.disconnected > 0
          ? `已重置会话（v${res.session_version}）并断开 ${res.disconnected} 条在线连接`
          : `已重置会话（v${res.session_version}），旧凭证已失效`,
        "ok",
      );
      await syncOverview(true);
    } catch (error) {
      showToast(extractErrorMessage(error), "err");
    }
  };

  const handleRenameDevice = async (deviceId: string, deviceName: string) => {
    try {
      await bridgeApi.renameDevice(deviceId, deviceName);
      showToast("已更新设备名称", "ok");
      await syncOverview(true);
    } catch (error) {
      showToast(extractErrorMessage(error), "err");
    }
  };

  const handleRemoveDevices = async (deviceIds: string[]) => {
    if (deviceIds.length === 0) return;
    try {
      const res = await bridgeApi.removeDevices(deviceIds);
      showToast(`已删除 ${res.removed} 台设备记录`, "ok");
      await syncOverview(true);
    } catch (error) {
      showToast(extractErrorMessage(error), "err");
    }
  };

  const handleDownloadCore = async (mirrorUrl: string) => {
    try {
      if (overview && mirrorUrl !== overview.settings.custom_mirror_url) {
        await bridgeApi.saveSettings({ custom_mirror_url: mirrorUrl });
      }
      await bridgeApi.downloadCore(mirrorUrl);
      await syncOverview(true);
      showToast("已启动后台下载与完整性校验任务", "ok");
    } catch (error) {
      showToast(extractErrorMessage(error), "err");
    }
  };

  const handleImportCore = async (localPath: string) => {
    if (!localPath) {
      showToast("请输入宿主机本地官方 .zip 压缩包路径", "err");
      return;
    }
    try {
      await bridgeApi.importCore(localPath);
      showToast("本地核心、CLI 与运行库导入成功", "ok");
      await syncOverview(true);
    } catch (error) {
      showToast(extractErrorMessage(error), "err");
    }
  };

  const handleClearLogs = async () => {
    try {
      await bridgeApi.clearLogs();
      await syncLogs();
      showToast("日志已清空", "ok");
    } catch (error) {
      showToast(extractErrorMessage(error), "err");
    }
  };

  return (
    <>
      <ToastBanner toast={toast} />

      <main className="mx-auto flex max-w-[1160px] flex-col gap-4">
        {!hostAvailable ? (
          <div
            className="rounded-xl border px-4 py-3 text-[13px]"
            style={{
              background: "var(--mpb-amber-soft)",
              borderColor: "var(--mpb-amber-border)",
            }}
          >
            当前处于独立预览模式，未检测到 MaiBot 宿主桥接上下文；请在 MaiBot WebUI
            插件侧边栏中打开以启用实时控制。
          </div>
        ) : null}

        {overview?.upstream.warning ? (
          <div
            className="flex items-start gap-2.5 border px-4 py-3 text-[13px]"
            style={{
              borderRadius: "var(--mpb-radius)",
              borderColor: "var(--mpb-amber-border)",
              background: "var(--mpb-amber-soft)",
            }}
          >
            <AlertTriangle
              className="mt-0.5 h-4 w-4 shrink-0"
              style={{ color: "var(--mpb-amber)" }}
            />
            <span>{overview.upstream.warning}</span>
          </div>
        ) : null}

        {overview?.last_error ? (
          <div
            className="flex items-start gap-2.5 border px-4 py-3 text-[13px]"
            style={{
              borderRadius: "var(--mpb-radius)",
              borderColor: "var(--mpb-danger-border)",
              background: "var(--mpb-danger-soft)",
              color: "var(--mpb-danger)",
            }}
          >
            <XCircle className="mt-0.5 h-4 w-4 shrink-0" />
            <span>{overview.last_error}</span>
          </div>
        ) : null}

        <section className="mpb-card-surface overflow-hidden border">
          <TopBar
            route={route}
            overview={overview}
            busyAction={busyAction}
            refreshing={refreshing}
            onNavigate={handleNavigate}
            onStart={handleStart}
            onStop={handleStop}
            onOpenPairing={handleOpenPairingDialog}
            onRefresh={handleRefreshAll}
          />

          <div className="border-t" style={{ borderColor: "var(--mpb-border)" }}>
            <AnimatePresence mode="wait">
              <motion.div
                key={`tab-${route}`}
                initial={{ opacity: 0, y: 4 }}
                animate={{ opacity: 1, y: 0 }}
                exit={{ opacity: 0, y: -4 }}
                transition={{ duration: 0.16, ease: [0.22, 1, 0.36, 1] }}
              >
                {route === "overview" ? (
                  <OverviewPage
                    overview={overview}
                    onCopyOverlay={handleCopyOverlay}
                    onNavigate={handleNavigate}
                  />
                ) : route === "nodes" ? (
                  <NodesPage
                    running={overview?.state === "running"}
                    nodes={nodesResponse?.nodes ?? []}
                    fetchedAt={
                      nodesResponse?.fetched_at ?? overview?.directory_summary.fetched_at ?? 0
                    }
                    fetchError={
                      nodesResponse?.fetch_error ?? overview?.directory_summary.fetch_error ?? ""
                    }
                    poll={nodesResponse?.poll ?? overview?.directory_summary.poll ?? null}
                    onlyOnline={onlyOnline}
                    selectedPeers={selectedPeers}
                    customPeers={customPeers}
                    relayWarning={Boolean(nodesResponse?.relay_warning ?? overview?.relay_warning)}
                    dirty={peersDirty}
                    saving={busyAction === "save_peers"}
                    restarting={busyAction === "restart"}
                    refreshingDir={busyAction === "refresh_dir"}
                    savingPoll={busyAction === "save_poll"}
                    onToggleOnlyOnline={(value) => {
                      setOnlyOnline(value);
                      void syncNodes({ onlyOnline: value });
                    }}
                    onTogglePeer={handleTogglePeer}
                    onSetPeersBatch={handleSetPeersBatch}
                    onAddCustomPeers={handleAddCustomPeers}
                    onRemovePeer={handleRemovePeer}
                    onClearAllPeers={handleClearAllPeers}
                    onRefreshDirectory={handleRefreshDirectory}
                    onSavePeers={handleSavePeers}
                    onSavePollConfig={handleSavePollConfig}
                    onToast={showToast}
                  />
                ) : route === "tunnel" ? (
                  <TunnelSettingsPage
                    settings={overview?.settings ?? null}
                    running={overview?.state === "running"}
                    saving={busyAction === "save_settings"}
                    restarting={busyAction === "restart"}
                    onSaveSettings={handleSaveSettings}
                  />
                ) : route === "devices" ? (
                  <DevicesPage
                    devices={overview?.devices ?? []}
                    freshlyPairedDeviceId={freshlyPairedDeviceId}
                    onSetAuthorized={handleSetDeviceAuthorized}
                    onResetSession={handleResetDeviceSession}
                    onRename={handleRenameDevice}
                    onRemoveDevices={handleRemoveDevices}
                  />
                ) : (
                  <CoreAndLogsPage
                    binary={overview?.binary ?? null}
                    savedMirrorUrl={overview?.settings.custom_mirror_url ?? ""}
                    logs={logs}
                    logLevel={logLevel}
                    onChangeLogLevel={(level) => {
                      setLogLevel(level);
                      void syncLogs(level);
                    }}
                    onDownloadCore={handleDownloadCore}
                    onImportCore={handleImportCore}
                    onRefreshLogs={() => void syncLogs()}
                    onClearLogs={handleClearLogs}
                  />
                )}
              </motion.div>
            </AnimatePresence>
          </div>
        </section>
      </main>

      <PairingDialog
        open={pairingDialogOpen}
        running={overview?.state === "running"}
        certFingerprintShort={overview?.cert_fingerprint_short ?? ""}
        activePairing={activePairing}
        visualPhase={pairingVisualPhase}
        pendingDevice={pendingDevice}
        pairedSuccessEvent={pairedSuccessEvent}
        generating={busyAction === "pair"}
        cancelling={busyAction === "cancel_pair"}
        onRegenerate={handleGeneratePairing}
        onCancelPairing={handleCancelPairing}
        onFinishPaired={handleFinishPaired}
        onToast={showToast}
      />
    </>
  );
}
