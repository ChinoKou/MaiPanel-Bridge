# AGENTS.md

本文件中的每一条规则都是强制性的。违反任何一条规则都会遭受毁灭性打击：临时的、一次性的、命令行上的违反同样是违反；没被当场发现也算违反；出于好意、为了进度、为了帮忙的违反也是违反。

消息中每次提到 AGENTS.md，必须重新完整阅读一遍本文件，不允许以之前已经读过为理由省略。

本文件收录 frontend 子项目的工程规范，与仓库根目录 AGENTS.md 的全局规则（语言规则、代码与文档约定、Git 约定、行为规则）同时有效。本文件中的相对路径均以本文件所在目录为准。

## 1. 项目概况与目录

frontend 是 MaiPanel Bridge 的 WebUI 控制面板前端子项目（React 19 + TypeScript + Tailwind CSS 4 + Motion + Lucide Icons）。本地构建输出为符合 MaiBot CustomPage 注入规范的单文件无壳 HTML 片段 `dist/index.html`；仓库交付给 MaiBot 宿主的最终产物位于 `../assets/webui.html`（由仓库根目录 `../webui.json` 声明挂载，并仅由 GitHub Actions 自动构建更新）。

界面由顶部导航栏与五个业务页面组成：概览页（本机状态行、服务启停控制、四阶段扫码配对弹窗入口与实时隧道拓扑卡片）、节点管理页（初始节点选择、自定义节点弹窗添加、公共节点列表筛选、上游监测延迟展示与后台定时同步设置）、配置设置页（常规与网关参数配置、EasyTier 高级传输参数调优与默认配置恢复）、已授权设备页（已绑定设备管理、单台授权切换、重命名与批量删除）、核心与日志页（EasyTier v2.7.1 核心状态、下载与本地导入弹窗、日志级别筛选与脱敏日志查看）。

- `index.html` — Vite 构建模板入口
- `vite.config.ts` — Vite 构建配置，集成 `@tailwindcss/vite`、`vite-plugin-singlefile` 与 `emitMaiBotPluginHtml` 构建插件（自动剥离 `<!doctype>`、`<html>`、`<head>`、`<body>` 外壳，仅输出 `<style>`、`<div id="root"></div>` 与内联 `<script type="module">` 片段）
- `src/main.tsx` — React 根节点挂载入口
- `src/App.tsx` — 顶层状态轮询、页面导航切换、扫码配对弹窗与顶部提示横幅装配
- `src/types/bridge.ts` — 与后端 `@API` 响应一一对应的 TypeScript 数据类型定义
- `src/lib/maibot-bridge.ts` — MaiBot 宿主 `window.maibot` 串行 RPC 调用封装与结构化错误解包
- `src/lib/format.ts` — 运行时长、时间戳与连接状态文本格式化纯函数
- `src/styles/app.css` — Tailwind CSS 4 样式入口、设计变量与宿主亮暗色主题适配样式
- `src/components/` — 页面与视图组件：`TopBar.tsx`、`BrandMark.tsx`、`ToastBanner.tsx`、`OverviewPage.tsx`、`TunnelTopologyCard.tsx`、`PairingDialog.tsx`、`NodesPage.tsx`、`TunnelSettingsPage.tsx`、`DevicesPage.tsx`、`CoreAndLogsPage.tsx`
- 导入规范：内部模块导入支持 `@/` 别名（指向 `src/`）或同级相对导入
- 不入库：`node_modules/`、`dist/`

## 2. 宿主挂载与架构边界

1. 构建产物 `dist/index.html` 与仓库 `../assets/webui.html` 必须符合 MaiBot WebUI CustomPage 内容安全策略（CSP）：文件体积小于 2 MiB，包含 `<div id="root"></div>`、内联 `<style` 与 `<script type="module"`，严禁包含 `<!doctype`、`<html`、`<head`、`<body`、`<link ` 或外部 `<script src=` 标签。
2. `../assets/webui.html` 仅允许由 GitHub Actions 在构建通过后自动更新提交，禁止本地手动修改提交。
3. 所有与插件后端的通信统一经 `src/lib/maibot-bridge.ts` 的 `bridgeApi`（底层经 `callQuery` / `callAction` 访问宿主注入的 `window.maibot`），视图组件不得直接访问 `window.maibot`。
4. 后端返回 `{ ok: false, error: "..." }` 结构化错误载荷时，`unwrapBridgeResult` 统一抛出 `Error(error)` 并由调用方通过 `ToastBanner` 展示，不得静默吞掉错误。
5. `src/components/BrandMark.tsx` 的品牌图形必须与仓库根目录 `../assets/icon.svg` 保持一致的几何路径与主题色（`#F68E2C` 与 `#83C83E`）。

## 3. 工具链（bun）

- 全部依赖的安装、增删、升级一律经 `bun install` / `bun add` / `bun remove` / `bun update`，`package.json` 与 `bun.lock` 由 Bun 维护，禁止手工编辑依赖项、禁止绕开包管理器放置依赖。本节命令在本目录内执行。
- 质量门，四项全部通过才算完成：

  ```bash
  bun run format:check   # prettier --check src index.html vite.config.ts
  bun run lint           # oxlint --deny-warnings
  bun run typecheck      # tsc -b
  bun run build          # tsc -b && vite build
  ```

  格式问题用 `bun run format` 修复。禁止放宽 oxlint 或 tsconfig 配置换取通过。

## 4. 类型安全与逃逸口

1. TypeScript 为核心语言：全部源码为 `.ts` / `.tsx`，禁止新增 `.js` 源文件；`strict: true`。
2. 新增代码禁止 `any`、非空断言（`!`）与未参数化容器类型（裸 `Array`、裸对象字面量类型）。
3. 类型问题修改设计解决，逃逸口仅允许 `// oxlint-disable-next-line <规则>: 中文理由` 形式的最小行内登记，禁止文件级关闭规则。

## 5. 代码规范

1. 注释使用中文，术语与 identifier 保留英文；不要过度注释。
2. 禁止 try-catch 包裹 import；一个库如果需要，必须直接 import。
3. 样式统一使用 Tailwind CSS 4 工具类与 `src/styles/app.css` 中定义的 CSS 变量，适配宿主浅色与深色外观。
