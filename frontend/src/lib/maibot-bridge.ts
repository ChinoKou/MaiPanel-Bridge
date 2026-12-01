import type {
  BinaryStatus,
  BridgeOverview,
  BridgeSettings,
  DeviceSummary,
  LogLevelFilter,
  LogsResponse,
  NodesListResponse,
  PairingPayload,
  PeersSavedResponse,
  SettingsSavedResponse,
  TunnelFlags,
} from "@/types/bridge";

interface MaiBotBridgeGlobal {
  ready: Promise<unknown>;
  query: <T = unknown>(name: string, args?: Record<string, unknown>) => Promise<T>;
  action: <T = unknown>(name: string, args?: Record<string, unknown>) => Promise<T>;
}

declare global {
  interface Window {
    maibot?: MaiBotBridgeGlobal;
  }
}

/** 串行请求队列：严格遵守 MaiBot 宿主单页低并发限制，避免并发竞争报错。 */
let serialChain: Promise<unknown> = Promise.resolve();

function enqueue<T>(task: () => Promise<T>): Promise<T> {
  const next = serialChain.then(task, task);
  serialChain = next.then(
    () => undefined,
    () => undefined,
  );
  return next;
}

export function isRunningInMaiBotHost(): boolean {
  return typeof window !== "undefined" && typeof window.maibot !== "undefined";
}

export async function waitForMaiBotReady(): Promise<void> {
  if (!window.maibot) return;
  await window.maibot.ready;
}

function unwrapBridgeResult<T>(payload: T): T {
  if (
    payload !== null &&
    typeof payload === "object" &&
    "ok" in payload &&
    (payload as { ok?: unknown }).ok === false
  ) {
    const rawError = (payload as { error?: unknown }).error;
    const message =
      typeof rawError === "string" && rawError.trim().length > 0 ? rawError.trim() : "操作未能完成";
    throw new Error(message);
  }
  return payload;
}

function callQuery<T>(name: string, args: Record<string, unknown> = {}): Promise<T> {
  return enqueue(async () => {
    if (!window.maibot) {
      throw new Error("未检测到 MaiBot 宿主环境，请在 MaiBot WebUI 插件侧边栏中打开");
    }
    await window.maibot.ready;
    return unwrapBridgeResult(await window.maibot.query<T>(name, args));
  });
}

function callAction<T>(name: string, args: Record<string, unknown> = {}): Promise<T> {
  return enqueue(async () => {
    if (!window.maibot) {
      throw new Error("未检测到 MaiBot 宿主环境，请在 MaiBot WebUI 插件侧边栏中打开");
    }
    await window.maibot.ready;
    return unwrapBridgeResult(await window.maibot.action<T>(name, args));
  });
}

export type PartialBridgeSettings = Partial<
  Omit<BridgeSettings, "tunnel_flags" | "service_enabled">
> & {
  tunnel_flags?: Partial<TunnelFlags>;
};

export const bridgeApi = {
  overview: () => callQuery<BridgeOverview>("overview"),
  nodes: (params: { only_online: boolean }) => callQuery<NodesListResponse>("nodes", params),
  logs: (level: LogLevelFilter) => callQuery<LogsResponse>("logs", { level }),
  start: () => callAction<{ state: string }>("start"),
  stop: () => callAction<{ state: string }>("stop"),
  restart: () => callAction<{ state: string }>("restart"),
  generatePairing: () => callAction<PairingPayload>("generate_pairing"),
  cancelPairing: () => callAction<{ cancelled: boolean }>("cancel_pairing"),
  refreshNodes: () => callAction<NodesListResponse>("refresh_nodes"),
  savePeers: (selectedPeers: string[], customPeers: string[]) =>
    callAction<PeersSavedResponse>("save_peers", {
      selected_peers: selectedPeers,
      custom_peers: customPeers,
    }),
  saveSettings: (settings: PartialBridgeSettings) =>
    callAction<SettingsSavedResponse>("save_settings", settings as Record<string, unknown>),
  setDeviceAuthorized: (deviceId: string, authorized: boolean) =>
    callAction<{ device_id: string; authorized: boolean }>("set_device_authorized", {
      device_id: deviceId,
      authorized,
    }),
  resetDeviceSession: (deviceId: string) =>
    callAction<{ device_id: string; session_version: number; disconnected: number }>(
      "reset_device_session",
      { device_id: deviceId },
    ),
  renameDevice: (deviceId: string, deviceName: string) =>
    callAction<DeviceSummary>("rename_device", {
      device_id: deviceId,
      device_name: deviceName,
    }),
  removeDevices: (deviceIds: string[]) =>
    callAction<{ removed: number }>("remove_devices", { device_ids: deviceIds }),
  downloadCore: (customMirrorUrl: string) =>
    callAction<BinaryStatus>("download_core", { custom_mirror_url: customMirrorUrl }),
  importCore: (localPath: string) =>
    callAction<BinaryStatus>("import_core", { local_path: localPath }),
  clearLogs: () => callAction<{ cleared: boolean }>("clear_logs"),
};
