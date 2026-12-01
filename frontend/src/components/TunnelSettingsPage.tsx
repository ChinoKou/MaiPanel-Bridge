import { AlertTriangle, Check, HelpCircle, RotateCcw, Save } from "lucide-react";
import { useState } from "react";

import type {
  BridgeSettings,
  CompressAlgo,
  DefaultProtocol,
  EncryptionAlgo,
  TunnelFlags,
} from "@/types/bridge";

interface TunnelSettingsPageProps {
  settings: BridgeSettings | null;
  running: boolean;
  saving: boolean;
  restarting: boolean;
  onSaveSettings: (next: BridgeSettings, restartAfter: boolean) => void;
}

const DEFAULT_PAGE_BASE = {
  overlay_ipv4: "10.168.126.1",
  proxy_port: 18443,
  sni_host: "bridge.maipanel.internal",
  upstream_url: "",
  session_ttl_hours: 168,
} as const;

const DEFAULT_FLAGS: TunnelFlags = {
  default_protocol: "tcp",
  mtu: 1380,
  latency_first: false,
  enable_ipv6: true,
  multi_thread: true,
  enable_kcp_proxy: false,
  enable_quic_proxy: false,
  enable_udp_fec: false,
  enable_udp_fec_kcp: false,
  enable_udp_fec_quic: false,
  data_compress_algo: "None",
  encryption_algorithm: "aes-gcm",
  disable_p2p: false,
  disable_udp_hole_punching: false,
  disable_tcp_hole_punching: false,
  disable_sym_hole_punching: false,
};

interface FieldHelpTipProps {
  label: string;
  help: string;
}

function FieldHelpTip({ label, help }: FieldHelpTipProps) {
  return (
    <span className="group relative inline-flex items-center">
      <button
        type="button"
        aria-label={`${label}说明`}
        className="inline-flex h-4.5 w-4.5 cursor-help items-center justify-center rounded-full opacity-55 transition hover:opacity-100 focus:opacity-100 focus:outline-none"
        style={{ color: "var(--mpb-muted)" }}
      >
        <HelpCircle className="h-3.5 w-3.5" />
      </button>
      <span
        role="tooltip"
        className="pointer-events-none invisible absolute bottom-full left-1/2 z-30 mb-2 w-60 -translate-x-1/2 rounded-lg border px-2.5 py-2 text-[11.5px] leading-relaxed font-normal opacity-0 shadow-md transition-opacity group-focus-within:visible group-focus-within:opacity-100 group-hover:visible group-hover:opacity-100"
        style={{
          background: "var(--mpb-card)",
          borderColor: "var(--mpb-border)",
          color: "var(--mpb-fg)",
        }}
      >
        {help}
      </span>
    </span>
  );
}

interface FlagCheckboxItemProps {
  label: string;
  help: string;
  checked: boolean;
  onChange: (checked: boolean) => void;
}

function FlagCheckboxItem({ label, help, checked, onChange }: FlagCheckboxItemProps) {
  return (
    <div className="flex items-center gap-1.5">
      <label className="inline-flex cursor-pointer items-center gap-2 text-[13px] select-none">
        <input
          type="checkbox"
          checked={checked}
          onChange={(ev) => onChange(ev.target.checked)}
          className="sr-only"
        />
        <span
          className="grid h-4.5 w-4.5 shrink-0 place-items-center rounded-[5px] border transition"
          style={
            checked
              ? {
                  background: "var(--mpb-primary)",
                  borderColor: "var(--mpb-primary)",
                  color: "var(--mpb-primary-fg)",
                }
              : {
                  background: "var(--mpb-card)",
                  borderColor: "var(--mpb-border-strong)",
                  color: "transparent",
                }
          }
        >
          <Check className="h-3 w-3 stroke-[3]" />
        </span>
        <span>{label}</span>
      </label>

      <FieldHelpTip label={label} help={help} />
    </div>
  );
}

export function TunnelSettingsPage({
  settings,
  running,
  saving,
  restarting,
  onSaveSettings,
}: TunnelSettingsPageProps) {
  const [draft, setDraft] = useState<BridgeSettings | null>(null);

  if (!settings) {
    return (
      <div className="p-8 text-center text-sm" style={{ color: "var(--mpb-muted)" }}>
        正在加载配置…
      </div>
    );
  }

  const current = draft ?? settings;
  const flags = current.tunnel_flags;
  const dirty = draft !== null && JSON.stringify(draft) !== JSON.stringify(settings);
  const anyFec = flags.enable_udp_fec || flags.enable_udp_fec_kcp || flags.enable_udp_fec_quic;
  const mtuInvalid = flags.mtu < (anyFec ? 640 : 576) || flags.mtu > 65535;
  const sessionTtlInvalid = current.session_ttl_hours < 1 || current.session_ttl_hours > 2160;
  const formInvalid = mtuInvalid || sessionTtlInvalid;
  const isDefaultConfig =
    current.overlay_ipv4 === DEFAULT_PAGE_BASE.overlay_ipv4 &&
    current.proxy_port === DEFAULT_PAGE_BASE.proxy_port &&
    current.sni_host === DEFAULT_PAGE_BASE.sni_host &&
    current.upstream_url === DEFAULT_PAGE_BASE.upstream_url &&
    current.session_ttl_hours === DEFAULT_PAGE_BASE.session_ttl_hours &&
    JSON.stringify(flags) === JSON.stringify(DEFAULT_FLAGS);

  const patchSettings = (patch: Partial<BridgeSettings>) => {
    setDraft({ ...current, ...patch });
  };

  const patchFlags = (patch: Partial<TunnelFlags>) => {
    setDraft({ ...current, tunnel_flags: { ...flags, ...patch } });
  };

  const handleResetDefaults = () => {
    setDraft({
      ...current,
      ...DEFAULT_PAGE_BASE,
      tunnel_flags: { ...DEFAULT_FLAGS },
    });
  };

  const handleSave = (restartAfter: boolean) => {
    if (formInvalid) return;
    onSaveSettings(current, restartAfter);
    setDraft(null);
  };

  return (
    <div className="flex flex-col divide-y" style={{ borderColor: "var(--mpb-border)" }}>
      {/* 顶部保存操作条 */}
      <section
        className="flex flex-wrap items-center justify-between gap-3 px-5 py-3.5"
        style={{ borderColor: "var(--mpb-border)" }}
      >
        <div className="min-w-0">
          <div className="text-[14px] font-bold">配置设置</div>
          <div className="mt-0.5 text-xs" style={{ color: "var(--mpb-muted)" }}>
            EasyTier 参数支持自动下发至手机端，连接地址或证书变动后需重新配对。
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            disabled={saving || restarting || isDefaultConfig}
            onClick={handleResetDefaults}
            className="inline-flex h-8.5 cursor-pointer items-center rounded-lg border px-3 text-xs font-semibold transition active:scale-[0.97] disabled:cursor-not-allowed disabled:opacity-45"
            style={{
              background: "var(--mpb-card)",
              borderColor: "var(--mpb-border)",
              color: "var(--mpb-muted)",
            }}
          >
            恢复默认配置
          </button>

          {dirty ? (
            <button
              type="button"
              onClick={() => setDraft(null)}
              className="inline-flex h-8.5 cursor-pointer items-center rounded-lg border px-3 text-xs font-semibold transition active:scale-[0.97]"
              style={{
                background: "var(--mpb-card)",
                borderColor: "var(--mpb-border)",
                color: "var(--mpb-fg)",
              }}
            >
              放弃修改
            </button>
          ) : null}

          <button
            type="button"
            disabled={!dirty || saving || restarting || formInvalid}
            onClick={() => handleSave(false)}
            className="inline-flex h-8.5 cursor-pointer items-center gap-1.5 rounded-lg border px-3.5 text-[13px] font-semibold transition active:scale-[0.97] disabled:cursor-not-allowed disabled:opacity-45"
            style={{
              background: "var(--mpb-primary)",
              borderColor: "var(--mpb-primary)",
              color: "var(--mpb-primary-fg)",
            }}
          >
            <Save className="h-3.5 w-3.5" />
            <span>{saving ? "保存中…" : "保存配置"}</span>
          </button>

          {running ? (
            <button
              type="button"
              disabled={!dirty || saving || restarting || formInvalid}
              onClick={() => handleSave(true)}
              className="inline-flex h-8.5 cursor-pointer items-center gap-1.5 rounded-lg border px-3 text-xs font-semibold transition active:scale-[0.97] disabled:cursor-not-allowed disabled:opacity-45"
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
      </section>

      {/* 常规与网关设置 */}
      <section className="flex flex-col gap-4 p-5" style={{ borderColor: "var(--mpb-border)" }}>
        <div className="flex flex-wrap items-center gap-2.5">
          <h2 className="m-0 text-[15px] font-bold">常规与网关设置</h2>
          <span
            className="inline-flex items-center rounded-full border px-2.5 py-0.5 text-[11.5px] font-medium"
            style={{
              background: "var(--mpb-amber-soft)",
              borderColor: "var(--mpb-amber-border)",
              color: "var(--mpb-amber)",
            }}
          >
            更改虚拟IPv4地址、监听端口或证书主机名将重新签发证书，已绑定设备需重新扫码配对。
          </span>
        </div>

        <div className="grid grid-cols-1 gap-3.5 sm:grid-cols-3">
          <label className="flex flex-col gap-1.5 text-xs">
            <span className="font-semibold">虚拟IPv4地址</span>
            <input
              value={current.overlay_ipv4}
              onChange={(ev) => patchSettings({ overlay_ipv4: ev.target.value })}
              className="h-9 rounded-lg border px-2.5 font-mono text-[12.5px] outline-none"
              style={{
                background: "var(--mpb-card-soft)",
                borderColor: "var(--mpb-border)",
                color: "var(--mpb-fg)",
              }}
            />
          </label>

          <label className="flex flex-col gap-1.5 text-xs">
            <span className="font-semibold">网关监听端口</span>
            <input
              type="number"
              min={1}
              max={65535}
              value={current.proxy_port}
              onChange={(ev) => {
                const parsed = Number.parseInt(ev.target.value, 10);
                patchSettings({ proxy_port: Number.isFinite(parsed) ? parsed : 18443 });
              }}
              className="h-9 rounded-lg border px-2.5 font-mono text-[12.5px] outline-none"
              style={{
                background: "var(--mpb-card-soft)",
                borderColor: "var(--mpb-border)",
                color: "var(--mpb-fg)",
              }}
            />
          </label>

          <label className="flex flex-col gap-1.5 text-xs">
            <span className="font-semibold">TLS 证书主机名</span>
            <input
              value={current.sni_host}
              onChange={(ev) => patchSettings({ sni_host: ev.target.value })}
              className="h-9 rounded-lg border px-2.5 font-mono text-[12.5px] outline-none"
              style={{
                background: "var(--mpb-card-soft)",
                borderColor: "var(--mpb-border)",
                color: "var(--mpb-fg)",
              }}
            />
          </label>
        </div>

        <div className="grid grid-cols-1 gap-3.5 sm:grid-cols-2">
          <div className="flex flex-col gap-1.5 text-xs">
            <div className="flex items-center gap-1">
              <label htmlFor="mpb-upstream-url" className="font-semibold">
                WebUI 上游地址
              </label>
              <FieldHelpTip
                label="WebUI 上游地址"
                help="留空时自动读取本机 MaiBot WebUI；手动填写时仅支持本机地址，保存前会确认服务可连通。"
              />
            </div>
            <input
              id="mpb-upstream-url"
              value={current.upstream_url}
              onChange={(ev) => patchSettings({ upstream_url: ev.target.value })}
              placeholder="留空自动读取，例如 http://127.0.0.1:8001"
              className="h-9 rounded-lg border px-2.5 font-mono text-[12.5px] outline-none"
              style={{
                background: "var(--mpb-card-soft)",
                borderColor: "var(--mpb-border)",
                color: "var(--mpb-fg)",
              }}
            />
          </div>

          <div className="flex flex-col gap-1.5 text-xs">
            <div className="flex items-center gap-1">
              <label htmlFor="mpb-session-ttl-hours" className="font-semibold">
                设备会话有效期（小时，默认 168）
              </label>
              <FieldHelpTip
                label="设备会话有效期"
                help="允许范围 1～2160 小时（默认 168 小时，即 7 天），到期后手机端需重新登录。"
              />
            </div>
            <input
              id="mpb-session-ttl-hours"
              type="number"
              min={1}
              max={2160}
              value={current.session_ttl_hours}
              onChange={(ev) => {
                const parsed = Number.parseInt(ev.target.value, 10);
                patchSettings({ session_ttl_hours: Number.isFinite(parsed) ? parsed : 168 });
              }}
              className="h-9 rounded-lg border px-2.5 font-mono text-[12.5px] outline-none"
              style={{
                background: "var(--mpb-card-soft)",
                borderColor: sessionTtlInvalid ? "var(--mpb-danger)" : "var(--mpb-border)",
                color: "var(--mpb-fg)",
              }}
            />
          </div>
        </div>

        {sessionTtlInvalid ? (
          <div
            className="flex items-center gap-2 rounded-lg border px-3 py-2 text-xs"
            style={{
              background: "var(--mpb-danger-soft)",
              borderColor: "var(--mpb-danger-border)",
              color: "var(--mpb-danger)",
            }}
          >
            <AlertTriangle className="h-4 w-4 shrink-0" />
            <span>设备会话有效期必须介于 1 与 2160 小时之间（默认 168 小时）。</span>
          </div>
        ) : null}
      </section>

      {/* EasyTier 高级设置 */}
      <section className="flex flex-col gap-4 p-5" style={{ borderColor: "var(--mpb-border)" }}>
        <div className="flex flex-wrap items-center gap-2.5">
          <h2 className="m-0 text-[15px] font-bold">EasyTier 高级设置</h2>
          <span
            className="inline-flex items-center rounded-full border px-2.5 py-0.5 text-[11.5px] font-medium"
            style={{
              background: "var(--mpb-card-soft)",
              borderColor: "var(--mpb-border)",
              color: "var(--mpb-muted)",
            }}
          >
            已默认锁定免 TUN（no_tun）运行、私有网络隔离与仅放行网关端口的入站规则。
          </span>
        </div>

        <div className="flex flex-col gap-3">
          <div className="text-xs font-semibold" style={{ color: "var(--mpb-muted)" }}>
            功能开关
          </div>
          <div className="grid grid-cols-1 gap-x-6 gap-y-3 sm:grid-cols-2 lg:grid-cols-3">
            <FlagCheckboxItem
              label="禁用 IPv6"
              help="禁用此节点的 IPv6 功能，仅使用 IPv4 进行网络通信。"
              checked={!flags.enable_ipv6}
              onChange={(disabled) => patchFlags({ enable_ipv6: !disabled })}
            />
            <FlagCheckboxItem
              label="开启延迟优先模式"
              help="忽略中转跳数，选择总延迟最低的路径。"
              checked={flags.latency_first}
              onChange={(checked) => patchFlags({ latency_first: checked })}
            />
            <FlagCheckboxItem
              label="启用多线程"
              help="使用多线程运行时。"
              checked={flags.multi_thread}
              onChange={(checked) => patchFlags({ multi_thread: checked })}
            />
            <FlagCheckboxItem
              label="禁用 P2P"
              help="禁用普通自动 P2P，所有连接改由节点中转。"
              checked={flags.disable_p2p}
              onChange={(checked) => patchFlags({ disable_p2p: checked })}
            />
            <FlagCheckboxItem
              label="禁用 UDP 打洞"
              help="禁用 UDP 打洞功能。"
              checked={flags.disable_udp_hole_punching}
              onChange={(checked) => patchFlags({ disable_udp_hole_punching: checked })}
            />
            <FlagCheckboxItem
              label="禁用 TCP 打洞"
              help="禁用 TCP 打洞功能。"
              checked={flags.disable_tcp_hole_punching}
              onChange={(checked) => patchFlags({ disable_tcp_hole_punching: checked })}
            />
            <FlagCheckboxItem
              label="禁用对称 NAT 打洞"
              help="禁用对称 NAT 的打洞（生日攻击），将对称 NAT 视为锥形 NAT 处理。"
              checked={flags.disable_sym_hole_punching}
              onChange={(checked) => patchFlags({ disable_sym_hole_punching: checked })}
            />
            <FlagCheckboxItem
              label="启用 KCP 代理"
              help="将 TCP 流量转为 KCP 流量，降低传输延迟，提升传输速度。"
              checked={flags.enable_kcp_proxy}
              onChange={(checked) => patchFlags({ enable_kcp_proxy: checked })}
            />
            <FlagCheckboxItem
              label="启用 QUIC 代理"
              help="将 TCP 流量转为 QUIC 流量，降低传输延迟，提升传输速度。"
              checked={flags.enable_quic_proxy}
              onChange={(checked) => patchFlags({ enable_quic_proxy: checked })}
            />
            <FlagCheckboxItem
              label="启用 UDP FEC"
              help="为 UDP 隧道数据包启用前向纠错（enable_udp_fec），开启后 MTU 不能低于 640。"
              checked={flags.enable_udp_fec}
              onChange={(checked) => patchFlags({ enable_udp_fec: checked })}
            />
            <FlagCheckboxItem
              label="启用 KCP FEC"
              help="为 KCP 路径启用 UDP 前向纠错（enable_udp_fec_kcp），开启后 MTU 不能低于 640。"
              checked={flags.enable_udp_fec_kcp}
              onChange={(checked) => patchFlags({ enable_udp_fec_kcp: checked })}
            />
            <FlagCheckboxItem
              label="启用 QUIC FEC"
              help="为 QUIC 路径启用 UDP 前向纠错（enable_udp_fec_quic），开启后 MTU 不能低于 640。"
              checked={flags.enable_udp_fec_quic}
              onChange={(checked) => patchFlags({ enable_udp_fec_quic: checked })}
            />
          </div>
        </div>

        <div
          className="grid grid-cols-1 gap-3.5 border-t pt-4 sm:grid-cols-2 lg:grid-cols-4"
          style={{ borderColor: "var(--mpb-border)" }}
        >
          <label className="flex flex-col gap-1.5 text-xs">
            <span className="font-semibold">默认协议</span>
            <select
              value={flags.default_protocol}
              onChange={(ev) =>
                patchFlags({ default_protocol: ev.target.value as DefaultProtocol })
              }
              className="h-9 rounded-lg border px-2.5 font-mono text-[12.5px] outline-none"
              style={{
                background: "var(--mpb-card-soft)",
                borderColor: "var(--mpb-border)",
                color: "var(--mpb-fg)",
              }}
            >
              <option value="tcp">tcp（默认）</option>
              <option value="udp">udp</option>
              <option value="wg">wg</option>
              <option value="ws">ws</option>
              <option value="wss">wss</option>
            </select>
          </label>

          <label className="flex flex-col gap-1.5 text-xs">
            <span className="font-semibold">数据压缩</span>
            <select
              value={flags.data_compress_algo}
              onChange={(ev) => patchFlags({ data_compress_algo: ev.target.value as CompressAlgo })}
              className="h-9 rounded-lg border px-2.5 font-mono text-[12.5px] outline-none"
              style={{
                background: "var(--mpb-card-soft)",
                borderColor: "var(--mpb-border)",
                color: "var(--mpb-fg)",
              }}
            >
              <option value="None">None（不压缩）</option>
              <option value="Zstd">Zstd</option>
              <option value="Lzo">Lzo</option>
            </select>
          </label>

          <label className="flex flex-col gap-1.5 text-xs">
            <span className="font-semibold">加密算法</span>
            <select
              value={flags.encryption_algorithm}
              onChange={(ev) =>
                patchFlags({ encryption_algorithm: ev.target.value as EncryptionAlgo })
              }
              className="h-9 rounded-lg border px-2.5 font-mono text-[12.5px] outline-none"
              style={{
                background: "var(--mpb-card-soft)",
                borderColor: "var(--mpb-border)",
                color: "var(--mpb-fg)",
              }}
            >
              <option value="aes-gcm">aes-gcm（默认）</option>
              <option value="aes-256-gcm">aes-256-gcm</option>
              <option value="chacha20">chacha20</option>
            </select>
          </label>

          <label className="flex flex-col gap-1.5 text-xs">
            <span className="font-semibold">MTU（默认 1380）</span>
            <input
              type="number"
              min={anyFec ? 640 : 576}
              max={65535}
              value={flags.mtu}
              onChange={(ev) => {
                const parsed = Number.parseInt(ev.target.value, 10);
                patchFlags({ mtu: Number.isFinite(parsed) ? parsed : 1380 });
              }}
              className="h-9 rounded-lg border px-2.5 font-mono text-[12.5px] outline-none"
              style={{
                background: "var(--mpb-card-soft)",
                borderColor: mtuInvalid ? "var(--mpb-danger)" : "var(--mpb-border)",
                color: "var(--mpb-fg)",
              }}
            />
          </label>
        </div>

        {mtuInvalid ? (
          <div
            className="flex items-center gap-2 rounded-lg border px-3 py-2 text-xs"
            style={{
              background: "var(--mpb-danger-soft)",
              borderColor: "var(--mpb-danger-border)",
              color: "var(--mpb-danger)",
            }}
          >
            <AlertTriangle className="h-4 w-4 shrink-0" />
            <span>
              {anyFec
                ? "启用 UDP FEC 前向纠错时，MTU 必须介于 640 与 65535 之间。"
                : "MTU 必须介于 576 与 65535 之间。"}
            </span>
          </div>
        ) : null}
      </section>
    </div>
  );
}
