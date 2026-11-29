# AGENTS.md

本文件中的每一条规则都是强制性的。违反任何一条规则都会遭受毁灭性打击：临时的、一次性的、命令行上的违反同样是违反；没被当场发现也算违反；出于好意、为了进度、为了帮忙的违反也是违反。

消息中每次提到 AGENTS.md，必须重新完整阅读一遍本文件，不允许以之前已经读过为理由省略。

本文件收录 plugin 子项目的工程规范，与仓库根目录 AGENTS.md 的全局规则（语言规则、代码与文档约定、Git 约定、行为规则）同时有效。本文件中的相对路径均以本文件所在目录为准。

## 1. 项目概况与目录

plugin 是 MaiPanel Bridge 的 Python 插件后端子项目，Python 3.12+（基线版本见 `.python-version`）。启用后在宿主机运行受控的 `easytier-core` 对等隧道子进程与本地自签名 HTTPS/WSS 反向代理网关，通过 `easytier-cli` 采集实时拓扑遥测，维护国内公共节点后台轮询与 SQLite 持久化缓存，并提供四阶段一次性扫码配对与设备 ECDSA 验签权限管理。

- `main.py` — 插件入口主类 `MaiPanelBridgePlugin`（声明 `ConfigWidget` 与 17 个 `@API` 路由处理器）与工厂函数 `create_plugin`；仓库根目录 `../plugin.py` 从此处导入 `create_plugin`
- `core/` — 基础配置与通用组件：`config.py`（`MaiPanelBridgeConfig`、`BridgeSettings`、`TunnelFlags` 及默认常量）、`schemas.py`（全部 `TypedDict` 数据结构与 `Literal` 类型别名）、`logging.py`（敏感凭证脱敏与固定容量内存日志环 `RedactedLogRing`）、`peer_uri.py`（节点 URI 归一化、去重与协议提取纯函数）
- `codec/` — 无状态编解码与二维码渲染：`base45.py`（Base45 编解码）、`pairing_code.py`（`TunnelFlags` 5 字节紧凑二进制编解码与 `MPB1:` 配对码封包）、`qr.py`（纯 Python 二维码矩阵编码与 SVG / PNG DataURL 渲染器）
- `storage/` — SQLite WAL 关系型持久化：`models.py`（持久化记录 `dataclass`）、`schema.py`（PRAGMA 初始化、建表 DDL 脚本与表结构平滑迁移）、`store.py`（`BridgeStateStore` 异步锁与六张关系表读写）
- `security/` — TLS 证书、配对状态机与入站请求验签：`tls.py`（自签名 X.509 ECDSA P-256 证书生成、SAN 绑定与 SHA-256 指纹计算）、`pairing.py`（`ActivePairingSession` 与 `PairingSessionManager` 四阶段一次性扫码配对状态机）、`verifier.py`（`RequestSignatureVerifier` 入站请求 ECDSA 验签、时间戳时间差校验与 Nonce 防重放 LRU 滑窗）、`store.py`（`BridgeCryptoStore` 统一安全门面与已授权设备内存缓存）
- `tunnel/` — EasyTier 隧道引擎与公共节点目录：`binary_manager.py`（EasyTier v2.7.1 核心程序与 CLI 多镜像异步下载、SHA-256 校验、Zip 提取与本地导入）、`toml_builder.py`（宿主机 `easytier_host.toml` 与入站默认拒绝 ACL 规则生成器）、`telemetry.py`（`easytier-cli` JSON 输出模型与拓扑遥测解析器 `parse_cli_telemetry`）、`process_guard.py`（Windows JobObject `_WindowsJobGuard`、Linux `pdeathsig` 与本地回环端口分配）、`runner.py`（`EasyTierTunnelProcess` 子进程启停生命周期与遥测并发采集）、`node_parser.py`（内建国内种子节点、上游 Uptime API 响应模型、国内节点筛选与中转优先排序纯函数）、`node_directory.py`（`EasyTierNodeDirectory` 后台定时轮询调度器、重试降级与 SQLite 缓存同步）
- `gateway/` — 上游探测与 HTTPS/WSS 反代网关：`upstream.py`（宿主机 MaiBot WebUI 上游地址动态推导与回环白名单检测 `resolve_webui_upstream`）、`proxy_server.py`（`BridgeProxyServer`，承载 `/_bridge/v1/*` 配对与配置下发端点及 HTTP/WebSocket 流式反代）
- `tests/` — pytest 回归与架构守卫测试
- 导入规范：生产代码（`main.py` 及六个子包）内部一律使用相对导入，禁止使用顶层 `src`、`plugin` 或子包名绝对导入；`tests/` 经 `pythonpath = [".."]` 以 `from plugin.xxx import yyy` 导入
- 不入库：`.venv/`、`__pycache__/`、`.pytest_cache/`、`.ruff_cache/`

## 2. 分层与架构边界

依赖方向自上而下，`tests/test_code_conventions.py` 扫描源码 AST 校验语法与导入边界。

| 来源 | 允许引用 |
| --- | --- |
| `main.py` | `gateway/`、`tunnel/`、`security/`、`storage/`、`codec/`、`core/` |
| `gateway/` | `security/`、`core/`、`gateway/` |
| `tunnel/` | `storage/`、`core/`、`tunnel/` |
| `security/` | `storage/`、`codec/`、`core/`、`security/` |
| `storage/` | `core/`、`storage/` |
| `codec/` | `core/`、`codec/` |
| `core/` | 只允许 `core/` |

1. `core/` 只放基础配置模型、全局 `TypedDict` 数据结构、脱敏日志环与 URI 纯函数，自身不导入任何上层业务子包。
2. `codec/` 只放无状态编解码与二维码渲染纯函数；`TunnelFlags` 的 5 字节紧凑二进制编解码与 `MPB1:` 配对码封包统一由 `codec/pairing_code.py` 提供。
3. 单一配置持久化：仓库根目录 `config.toml` 仅保留 `[plugin]` 基础启用开关与版本号；全部业务配置、隧道身份、已授权设备、节点选择与公共节点目录统一由 `storage/` 以 SQLite WAL 关系型独立列持久化，禁止在数据库表中使用整列 JSON 字符串保存结构化数据。
4. 网关层所有入站请求与两阶段配对握手必须经 `security/` 的 `BridgeCryptoStore` 完成 ECDSA P-256 签名核验与 Nonce 防重放检查。
5. `tunnel/toml_builder.py` 生成的宿主机配置强制启用 `no_tun = true`、`enable_encryption = true`、`private_mode = true` 以及仅放行反代网关端口的入站默认拒绝 ACL 规则。

## 3. 工具链（uv）

- 统一经 uv 管理环境与依赖，本节命令在本目录内执行：`uv sync` 同步环境，`uv run <命令>` 在项目环境中执行，不直接调用宿主 Python。
- 依赖增删一律 `uv add` / `uv remove`；`pyproject.toml` 与 `uv.lock` 由 uv CLI 维护，未经用户明确指示禁止手工编辑。
- `pyproject.toml` 的 `[tool.uv]` 索引配置为 aliyun 镜像优先、pypi 默认，不要删除或改动。
- 质量门，四项全部通过才算完成：

  ```bash
  uv run ruff check .
  uv run ruff format --check .
  uv run ty check
  uv run pytest -q
  ```

  ty 不带路径参数，检查范围由 `pyproject.toml` 的 `[tool.ty.src]` 定义。格式问题用 `uv run ruff format .` 修复。禁止删除测试、注释断言或放宽配置来让检查通过。

## 4. 类型安全与逃逸口

类型检查器（ty）是发现设计问题的仪器。质量门四项变绿不能单独作为完工证据。

1. 全面采用 Python 3.12 原生类型语法（`type X = ...`、泛型函数 `def f[T](...)`、`X | Y` 联合类型），严禁在任何文件中使用 `from __future__ import annotations`。
2. ty 报错时只有两种合法反应：**修改设计**，或在**有真实类型证据的最小边界**使用逃逸口并登记理由。
3. 以下表面做法一律属于缺陷，与逻辑错误同等对待：
   - 为过质量门把同一份事实复制到多个定义点，或抄第二份声明、第二份实现；
   - 用 `cast()`、`type: ignore[错误码]`、更宽的注解（`Any`、`object`、未参数化容器、可选化、宽 `Exception`）换取检查通过；
   - 在调用点逐个枚举修正本应在上游收窄类型的设计问题；
   - 用可空默认值把本可精确报错的失败面改写成静默不工作。
4. 禁止传播性 `Any`：新增与修改的代码中，公开函数、Pydantic 字段、dataclass 字段不得使用 `Any`、未参数化容器（裸 `list`、`dict`）、宽 `Callable`。
5. 逃逸口只能以行内 `# type: ignore[具体错误码]` 形式出现，并附一行中文理由；禁止文件级或全局关闭诊断。
6. ty 默认规则等级即标准档，调整只能经 `pyproject.toml` 的 `[tool.ty.rules]` 按规则设置，禁止为通过检查调低等级。

## 5. 代码规范

1. 注释使用中文，术语与 identifier 保留英文；不要过度注释。
2. 禁止使用 try-except 进行 import。一个库如果需要，必须直接 import。
3. 运行日志统一经 `RedactedLogRing` 记录，严禁在日志中输出明文 `network_secret`、`maibot_session`、`webui_token` 或 `X-MaiPanel-*` 签名请求头。
