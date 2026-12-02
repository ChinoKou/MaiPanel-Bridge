# 开发与构建指南

本文档面向插件开发者，介绍仓库结构、子项目规范、本地质量门命令与 CI 自动构建流程。

## 1. 仓库结构

| 路径 | 职责说明 |
| --- | --- |
| `_manifest.json` | MaiBot 插件清单（版本、宿主与 SDK 兼容范围、Python 依赖与图标） |
| `webui.json` | MaiBot WebUI CustomPage 声明与 18 个路由定义（3 个 query + 15 个 action） |
| `plugin.py` | MaiBot 宿主插件入口，转发至 `plugin.main.create_plugin` |
| `config.toml` | 宿主运行时插件基础开关与配置版本号 |
| `assets/icon.svg` | 插件品牌图标 |
| `assets/webui.html` | 供 MaiBot CustomPage 注入的单文件无壳 HTML 片段（仅由 GitHub Actions 自动构建更新） |
| `docs/` | 架构与安全文档、开发构建指南及 README 矢量资源（`docs/assets/`） |
| `plugin/main.py` | 插件主类 `MaiPanelBridgePlugin`、`ConfigWidget` 与 18 个 `@API` 处理器 |
| `plugin/core/` | 配置模型、`TypedDict` 数据结构、脱敏日志环 `RedactedLogRing` 与节点 URI 纯函数 |
| `plugin/codec/` | Base45 编解码、`MPB1:` 配对码封包、5 字节 `TunnelFlags` 与纯 Python 二维码渲染 |
| `plugin/storage/` | SQLAlchemy SQLite WAL 持久化与基于 `PRAGMA user_version` 的表结构迁移 |
| `plugin/security/` | TLS 证书、四阶段配对状态机、ECDSA 验签、限流器与 AES-256-GCM 会话封装 |
| `plugin/tunnel/` | EasyTier 二进制管理、TOML/ACL 生成、进程守护、CLI 遥测解析与节点目录轮询 |
| `plugin/gateway/` | 本机上游推导、身份核验与基于 aiohttp 的本地回环 TLS/WSS 鉴权转发网关 |
| `plugin/tests/` | pytest 回归测试与工程架构守卫测试 |
| `frontend/src/` | WebUI 控制面板源码（Bun + Vite 8 + React 19 + TypeScript + Tailwind CSS 4 + Motion） |

## 2. 后端子项目（`plugin/`）

- 运行环境：Python 3.12+，由 `uv` 管理虚拟环境与依赖。
- 生产代码内部统一使用相对导入，遵守 `plugin/AGENTS.md` 中的分层依赖边界（由 `plugin/tests/test_code_conventions.py` 做 AST 守卫）。

同步环境并执行质量门检查：

```bash
cd plugin
uv sync
uv run ruff check .
uv run ruff format --check .
uv run ty check
uv run pytest -q
```

格式修正命令：`uv run ruff format .`。

## 3. 前端子项目（`frontend/`）

- 运行环境：Bun + Vite 8 + React 19 + TypeScript + Tailwind CSS 4。
- 构建配置集成 `@tailwindcss/vite`、`vite-plugin-singlefile` 与 `emitMaiBotPluginHtml`，输出满足 MaiBot CustomPage CSP 的无壳单文件片段 `frontend/dist/index.html`（体积小于 2 MiB，仅含 `<style>`、`<div id="root"></div>` 与内联 `<script type="module">`）。

安装依赖并执行质量门检查：

```bash
cd frontend
bun install
bun run format:check
bun run lint
bun run typecheck
bun run build
```

格式修正命令：`bun run format`。

## 4. CI 与 WebUI 产物同步

工作流定义位于 `.github/workflows/ci.yml`：

1. `frontend` 作业运行格式化检查、oxlint、TypeScript 类型检查与生产构建，上传 `frontend/dist/index.html`。
2. `plugin` 作业下载前端产物同步至 `assets/webui.html` 后，运行 Ruff 检查与格式校验、`ty check` 以及 `pytest`。
3. 推送触发时，`update-webui-artifact` 作业在前两项质量门全部通过后，将最新构建产物自动提交到仓库的 `assets/webui.html`。本地开发无需手工修改或提交 `assets/webui.html`。
