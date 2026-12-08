# 架构与安全设计

本文档记录 `MaiPanel 远程隧道桥`（`chinokou.maipanel-bridge`）的系统架构、配对协议、安全防护机制与配置参数参考。

## 1. 系统通信架构

宿主机侧由插件托管受控的 `easytier-core` 子进程与本地回环 TLS/WSS 鉴权转发网关 `BridgeProxyServer`：

- `easytier-core` 基于 EasyTier 异地组网能力在宿主机与客户端之间组建私有虚拟局域网，强制锁定 `no_tun = true`、`enable_encryption = true`、`private_mode = true`，并配置入站默认拒绝 ACL 链 `bridge_inbound_only`，仅放行网关监听 TCP 端口（默认 `18443`）。
- `BridgeProxyServer` 仅监听宿主机回环 `127.0.0.1:18443`（默认端口），启用 TLS 1.2+ 自签名 X.509 ECDSA P-256 证书，完成逐次请求验签与设备会话解封后，将 HTTP 与 WebSocket 流量转发至本机 MaiBot WebUI。
- 宿主进程生命周期守护：Windows 下绑定 JobObject，Linux 下设置 `pdeathsig`，确保宿主退出时隧道子进程随之终止。

```mermaid
flowchart LR
    subgraph Client["MaiPanel 客户端 (Android)"]
        APP["MaiPanel UI 与 HTTP/WS 客户端"]
        ET_C["EasyTier 隧道内核"]
        APP --> ET_C
    end

    subgraph Mesh["EasyTier 异地组网"]
        PEER["P2P 打洞直连 / 初始中转节点"]
    end

    subgraph Host["MaiBot 宿主机"]
        ET_H["easytier-core (no_tun + 入站 ACL)"]
        GW["BridgeProxyServer (127.0.0.1:18443)"]
        WEBUI["本机 MaiBot WebUI (默认 127.0.0.1:8001)"]
        DB[("maipanel_bridge.sqlite3 (SQLite WAL)")]

        ET_H --> GW
        GW --> WEBUI
        GW --- DB
    end

    ET_C <-->|"加密隧道"| PEER
    PEER <-->|"加密隧道"| ET_H
```

## 2. 配对与网关协议

配对码采用 `MPB1:` 前缀的 Base45 紧凑二进制封包，包含网络标识、网络密钥、网关 TLS 证书 SHA-256 指纹、16 字节一次性 `pair_token`、节点列表（1 ~ 16 个），以及当非默认时附加的自定义虚拟 IPv4、端口、SNI 主机名与 5 字节 `TunnelFlags`。

网关保留五个内部管理端点（其余路径全部经设备验签与会话翻译转发至本机 MaiBot WebUI）：

- `POST /_bridge/v1/pair/begin`：阶段 1 握手与设备公钥归属核验，成功后下发运行时配置并延长登录窗口 300 秒。
- `POST /_bridge/v1/pair/complete`：阶段 2 WebUI 访问令牌核验，成功后将设备写入已授权表并签发 `mpbs1.` 加密会话凭证。
- `POST /_bridge/v1/pair/cancel`：客户端主动终止当前配对流程并作废配对码。
- `GET /_bridge/v1/profile`：经已授权设备签名验证后，向客户端下发宿主机当前节点列表与 `TunnelFlags`。
- `POST /_bridge/v1/telemetry`：经已授权设备签名验证后，接收在线 MaiPanel 客户端上报的本地节点与直连隧道明细（最大请求体 32 KiB，仅暂存于网关内存 45 秒 TTL 缓存，停止服务或撤销设备时立即清除），并在响应体中直接回传宿主机融合后的完整 `topology`，使插件面板与手机端在单次往返内共享两端链路状态。

```mermaid
sequenceDiagram
    autonumber
    actor Admin as 管理员 (MaiBot WebUI)
    participant Plugin as MaiPanel Bridge 插件
    participant App as MaiPanel 客户端
    participant WebUI as 本机 MaiBot WebUI

    Admin->>Plugin: 点击「扫码配对」生成 MPB1 配对码（120s 有效）
    Admin-->>App: 扫码或复制粘贴 MPB1 配对码
    App->>App: 解析证书指纹与节点，生成设备 ECDSA P-256 密钥对并启动隧道
    App->>Plugin: POST /_bridge/v1/pair/begin（pair_token 归属签名）
    Plugin-->>App: 校验通过，下发 server_name / peers / tunnel_flags，延长登录窗口 300s
    Note over Plugin,App: 插件端弹窗切至「正在等待设备登录」，此时设备尚未入库
    App->>Plugin: POST /_bridge/v1/pair/complete（携带 WebUI 访问令牌与归属签名）
    Plugin->>WebUI: 核验 /api/webui/health 身份并校验 /api/webui/auth/verify
    WebUI-->>Plugin: 返回 valid = true
    Plugin->>Plugin: 写入已授权设备表，使用 AES-256-GCM 封装 mpbs1. 会话凭证
    Plugin-->>App: 返回 device_id 与加密 session_token
    Note over Plugin,App: 配对完成，后续请求均使用设备签名 + mpbs1. 会话凭证通信
```

## 3. 安全机制

| 防护层面 | 实现机制 |
| --- | --- |
| 隧道隔离与 ACL | `tunnel/toml_builder.py` 强制生成 `no_tun = true`、`enable_encryption = true`、`private_mode = true` 与入站默认拒绝规则链 `bridge_inbound_only`，仅放行网关监听端口。 |
| 证书固定 | `security/tls.py` 为虚拟 IPv4、`sni_host` 与 `127.0.0.1` 生成自签名 X.509 ECDSA P-256 证书（强制 TLS 1.2+）；证书 SHA-256 指纹写入配对码由客户端固定。 |
| 入站请求验签与防重放 | `security/verifier.py` 核验 `X-MaiPanel-Device-Id`、`X-MaiPanel-Timestamp`、`X-MaiPanel-Nonce`、`X-MaiPanel-Signature`，对请求方法、路径与查询串、时间戳、Nonce 与请求体 SHA-256 验证 ECDSA P-256 签名，限制 ±120 秒时间差与 300 秒 / 4096 条 LRU Nonce 滑窗。 |
| 设备级加密会话 | `security/session_cipher.py` 使用主密钥通过 HKDF-SHA256 按 `(device_id, session_version)` 派生独立密钥，以 AES-256-GCM 将上游 `maibot_session` 封装为 `mpbs1.` 密文。关闭设备授权、递增 `session_version` 或删除设备时旧凭证立即失效，同时断开活跃 WebSocket（关闭码 `4001`）。 |
| 上游边界与限流 | `gateway/upstream.py` 仅允许本机回环上游地址；保存自定义上游与配对完成前探测 `/api/webui/health` 确认服务为 `MaiBot WebUI`，并检测 `webui.allowed_ips` 是否放行 `127.0.0.1`。配对握手限流（60 秒 10 次失败），登录核验限流（300 秒 3 次失败），阶段 2 连续 3 次失败自动作废配对码。 |
| 二进制完整性复核 | `tunnel/binary_manager.py` 内置 17 个平台 EasyTier 官方发行包 SHA-256 校验清单（版本由 `EASYTIER_VERSION` 定义）；下载缓存、整包校验与解压暂存限定在 `runtime_dir/cache/`，核验完整后原子写入 `data_dir/easytier/<version>/` 持久化运行并在数据库记录提取文件摘要，每次启动核心与调用 `easytier-cli` 采集遥测前复核磁盘文件。 |
| 宿主机行为与外联边界 | 仅声明并调用宿主 `config.get` 能力。进程守护通过 `ctypes` 绑定 Windows JobObject 或 Linux `prctl(PR_SET_PDEATHSIG)`，使子进程随宿主退出自动终止。外联请求仅涉及手动下载核心时的加速镜像（`ghfast.top`、`gh-proxy.com`、`github.com` 或自定义镜像）、用户手动刷新或主动开启定时同步后的节点目录接口以及所选隧道节点；本地导入仅读取管理员显式输入的 `.zip` 文件路径并强制核对官方 SHA-256。 |
| 拓扑遥测聚合 | `tunnel/runner.py` 并发调用 `easytier-cli` 的 `node`、`-v peer`、`connector` 与 `peer-center` 四个子命令，由 `tunnel/topology.py` 合并宿主机物理连接明细、全网 PeerCenter 邻接延迟表、OSPF 路由跳链与客户端经 `/_bridge/v1/telemetry` 上报的链路状态，随概览接口输出完整拓扑图。 |
| 日志脱敏 | `core/logging.py` 提供 500 条容量内存日志环 `RedactedLogRing`，禁止明文记录 `network_secret`、`maibot_session`、`webui_token` 与 `X-MaiPanel-*` 签名请求头。 |

## 4. 持久化与默认配置

根目录 `config.toml` 仅保存 `[plugin]` 启用开关与配置版本号。插件读写路径全部来自 MaiBot 宿主注入的 `ctx.paths`：

- **持久化数据目录**（`data/plugins/chinokou.maipanel-bridge/`）：保存统一状态库 `maipanel_bridge.sqlite3`（SQLite WAL 模式，文件权限 `0600`，涵盖全部业务配置、隧道身份、设备记录、节点选择、公共节点缓存与核心完整性清单）、自签名网关证书与私钥（`tls_cert.pem`、`tls_key.pem`），以及校验通过的 EasyTier 运行目录（`easytier/<version>/`）。
- **运行时临时目录**（`temp/plugins/chinokou.maipanel-bridge/`）：仅用于核心下载与解包暂存缓存（每次使用前自动清理历史残留，校验完成后立即移除 `cache/`）以及隧道启动期间动态生成的 `easytier_host.toml`（文件权限 `0600`，停止服务时自动清理）。

| 配置项 | 默认值 | 有效范围与说明 |
| --- | --- | --- |
| `service_enabled` | `false` | 持久化运行开关，启停服务时自动更新，用于在宿主重启后自动恢复运行态 |
| `overlay_ipv4` | `10.168.126.1` | 宿主机虚拟局域网 IPv4 地址；变动将重新签发证书，已绑定设备需重新扫码配对 |
| `proxy_port` | `18443` | `1` ~ `65535`，本机回环监听端口；变动后目标端口改变，已绑定设备需重新扫码配对 |
| `sni_host` | `bridge.maipanel.internal` | TLS 证书主机名；变动将重新签发证书，已绑定设备需重新扫码配对 |
| `upstream_url` | 留空（自动推导） | 默认读取宿主 `http.host` / `http.port`（回退 `http://127.0.0.1:8001`）；手动填写仅限本机回环地址 |
| `custom_mirror_url` | 留空 | 可选自定义 EasyTier 下载镜像前缀或 `.zip` 地址，留空使用内置多镜像 |
| `log_level` | `INFO` | `ALL`、`INFO`、`WARN`、`ERROR` |
| `session_ttl_hours` | `168`（7 天） | `1` ~ `2160` 小时，到期后客户端需重新登录验证 |
| `nodes_poll_enabled` | `false` | 是否开启节点目录后台定时同步（默认关闭，用户手动勾选后启用） |
| `nodes_poll_interval_minutes` | `15` | `5` ~ `1440` 分钟 |
| `nodes_api_url` | `https://ruixuan.online/uptime/easytierv2/api/nodes?page=1&per_page=100` | 节点监测目录上游 API 地址 |
| `tunnel_flags.default_protocol` | `tcp` | `tcp`、`udp`、`wg`、`ws`、`wss` |
| `tunnel_flags.data_compress_algo` | `None` | `None`、`Zstd`、`Lzo` |
| `tunnel_flags.encryption_algorithm` | `aes-gcm` | `aes-gcm`、`aes-256-gcm`、`chacha20` |
| `tunnel_flags.mtu` | `1380` | `576` ~ `65535`（启用任意 UDP/KCP/QUIC FEC 前向纠错时最低为 `640`） |
| 其余 `tunnel_flags` 开关 | `enable_ipv6=true`，`multi_thread=true`，其余 `false` | 延迟优先、禁用 P2P、禁用 UDP/TCP/对称 NAT 打洞、启用 KCP/QUIC 代理与 UDP/KCP/QUIC FEC |

## 5. EasyTier 官方校验支持平台

| 操作系统 | 支持架构 |
| --- | --- |
| Windows | `x86_64`、`arm64`、`i686`（自动提取 `easytier-core.exe`、`easytier-cli.exe` 与同级 `Packet.dll` 等动态库） |
| Linux | `x86_64`、`aarch64`、`arm`、`armhf`、`armv7`、`armv7hf`、`riscv64`、`loongarch64`、`mips`、`mipsel`、`ppc64le` |
| macOS | `aarch64`、`x86_64` |
| FreeBSD | `13.2-x86_64` |
