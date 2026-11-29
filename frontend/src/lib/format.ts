import type { TunnelFlags } from "@/types/bridge";

export function normalizePeerUri(raw: string): string {
  const trimmed = raw.trim();
  if (!trimmed) return "";
  const sepIdx = trimmed.indexOf("://");
  if (sepIdx <= 0) return trimmed.replace(/\/+$/, "");
  const scheme = trimmed.slice(0, sepIdx).toLowerCase();
  const rest = trimmed.slice(sepIdx + 3).replace(/\/+$/, "");
  return `${scheme}://${rest}`;
}

export function splitPeerProtocol(address: string): { proto: string; host: string } {
  const normalized = normalizePeerUri(address);
  const idx = normalized.indexOf("://");
  if (idx <= 0) {
    return { proto: "unknown", host: normalized };
  }
  return {
    proto: normalized.slice(0, idx).toLowerCase(),
    host: normalized.slice(idx + 3),
  };
}

export function stripPeerProtocol(address: string): string {
  return splitPeerProtocol(address).host;
}

export function formatShortVersion(version: string): string {
  const cleaned = version.trim().replace(/^v/i, "");
  if (!cleaned) return "";
  const core = cleaned.split("-", 1)[0] || cleaned;
  return `v${core}`;
}

export function formatRouteBadge(routeType: "local" | "p2p" | "relay", cost: string): string {
  if (routeType === "p2p") return "P2P 直连";
  const match = /^relay\((\d+)\)$/i.exec(cost.trim());
  if (match) return `中转 · ${match[1]} 跳`;
  return "节点中转";
}

export function hasNonZeroTraffic(rx: string, tx: string): boolean {
  const isEmpty = (val: string) => {
    const t = val.trim().toLowerCase();
    return !t || t === "-" || t === "0 b" || t === "0b" || t === "0";
  };
  return !isEmpty(rx) || !isEmpty(tx);
}

export function formatTimestamp(ts: number): string {
  if (!ts) return "-";
  return new Date(ts * 1000).toLocaleString("zh-CN", { hour12: false });
}

export function formatRelativeTime(ts: number): string {
  if (!ts) return "从未同步";
  const diffSec = Math.max(0, Math.floor(Date.now() / 1000 - ts));
  if (diffSec < 10) return "刚刚";
  if (diffSec < 60) return `${diffSec} 秒前`;
  const diffMin = Math.floor(diffSec / 60);
  if (diffMin < 60) return `${diffMin} 分钟前`;
  const diffHour = Math.floor(diffMin / 60);
  if (diffHour < 24) return `${diffHour} 小时前`;
  return `${Math.floor(diffHour / 24)} 天前`;
}

export function formatUptime(seconds: number): string {
  if (!seconds || seconds <= 0) return "0 秒";
  const total = Math.floor(seconds);
  const days = Math.floor(total / 86400);
  const hours = Math.floor((total % 86400) / 3600);
  const mins = Math.floor((total % 3600) / 60);
  const secs = total % 60;
  if (days > 0) return `${days} 天 ${hours} 小时`;
  if (hours > 0) return `${hours} 小时 ${mins} 分`;
  if (mins > 0) return `${mins} 分 ${secs} 秒`;
  return `${secs} 秒`;
}

export function formatBytes(bytes: number): string {
  if (!bytes || bytes <= 0) return "0 B";
  const units = ["B", "KB", "MB", "GB"];
  let value = bytes;
  let idx = 0;
  while (value >= 1024 && idx < units.length - 1) {
    value /= 1024;
    idx += 1;
  }
  return `${value.toFixed(idx === 0 ? 0 : 1)} ${units[idx]}`;
}

export function extractErrorMessage(error: unknown): string {
  if (error instanceof Error) {
    return error.message.replace(/^Error:\s*/i, "");
  }
  return String(error ?? "操作失败").replace(/^Error:\s*/i, "");
}

export async function copyToClipboard(text: string): Promise<boolean> {
  if (!text) return false;
  try {
    if (navigator.clipboard?.writeText) {
      await navigator.clipboard.writeText(text);
      return true;
    }
  } catch {
    // 沙箱 iframe 下 clipboard-write 被禁用时回退到临时选区复制。
  }
  const ta = document.createElement("textarea");
  ta.value = text;
  ta.style.position = "fixed";
  ta.style.opacity = "0";
  document.body.appendChild(ta);
  ta.focus();
  ta.select();
  let ok = false;
  try {
    ok = document.execCommand("copy");
  } catch {
    ok = false;
  }
  document.body.removeChild(ta);
  return ok;
}

export function summarizeTunnelFlags(flags: TunnelFlags | undefined): string[] {
  if (!flags) return [];
  const tags: string[] = [];
  if (!flags.enable_ipv6) tags.push("禁用 IPv6");
  if (flags.latency_first) tags.push("延迟优先");
  if (!flags.multi_thread) tags.push("单线程");
  if (flags.enable_kcp_proxy) tags.push("KCP 代理");
  if (flags.enable_quic_proxy) tags.push("QUIC 代理");
  if (flags.enable_udp_fec) tags.push("UDP FEC");
  if (flags.enable_udp_fec_kcp) tags.push("KCP FEC");
  if (flags.enable_udp_fec_quic) tags.push("QUIC FEC");
  if (flags.data_compress_algo !== "None") tags.push(`${flags.data_compress_algo} 压缩`);
  if (flags.disable_p2p) tags.push("禁用 P2P");
  if (flags.default_protocol !== "tcp") tags.push(`默认 ${flags.default_protocol.toUpperCase()}`);
  if (flags.mtu !== 1380) tags.push(`MTU ${flags.mtu}`);
  if (flags.encryption_algorithm !== "aes-gcm") tags.push(flags.encryption_algorithm);
  return tags;
}

export function formatNatTypeLabel(natType: string): string {
  const map: Record<string, string> = {
    OpenInternet: "公网直通",
    NoPAT: "无 NAT 转换",
    FullCone: "全锥型 NAT",
    Restricted: "受限锥型 NAT",
    PortRestricted: "端口受限 NAT",
    Symmetric: "对称型 NAT",
    SymUdpFirewall: "对称防火墙",
    SymmetricEasyInc: "对称型（递增）",
    SymmetricEasyDec: "对称型（递减）",
    Unknown: "NAT 探测中",
  };
  return map[natType] ?? natType;
}
