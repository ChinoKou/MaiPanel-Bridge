<div align="center">

<img src="assets/icon.svg" width="96" height="96" alt="MaiPanel 远程隧道桥" />

<h1>MaiPanel 远程隧道桥</h1>

<p><strong>免公网端口暴露，让 <a href="https://github.com/ChinoKou/MaiPanel">MaiPanel</a> 客户端随时随地安全远程连接你的 MaiBot WebUI。</strong></p>

<p><a href="https://github.com/ChinoKou/MaiPanel-Bridge/actions/workflows/ci.yml"><img src="https://img.shields.io/github/actions/workflow/status/ChinoKou/MaiPanel-Bridge/ci.yml?style=flat-square&label=CI" alt="CI" /></a> <img src="https://img.shields.io/badge/MaiBot-1.3.0%20~%201.4.99-F08238?style=flat-square" alt="MaiBot 1.3.0 ~ 1.4.99" /> <img src="https://img.shields.io/badge/EasyTier-v2.7.1-2B8F5D?style=flat-square" alt="EasyTier v2.7.1" /> <a href="https://github.com/ChinoKou/MaiPanel-Bridge/blob/main/LICENSE"><img src="https://img.shields.io/badge/License-GPL--3.0-1F7A5A?style=flat-square" alt="GPL-3.0" /></a></p>

<br />

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/assets/flow-dark.svg" />
  <source media="(prefers-color-scheme: light)" srcset="docs/assets/flow-light.svg" />
  <img src="docs/assets/flow-light.svg" width="100%" alt="MaiBot 宿主机经由 EasyTier P2P 加密隧道与 MaiPanel 客户端扫码配对连接" />
</picture>

</div>

<br />

<h2><img src="docs/assets/sec-overview.svg" width="30" height="30" align="absmiddle" alt="" />&nbsp;&nbsp;这是什么</h2>

<p><strong>MaiPanel 远程隧道桥</strong>是专为 <a href="https://github.com/ChinoKou/MaiPanel">MaiPanel</a> 打造的 MaiBot 插件。它依托 <a href="https://github.com/EasyTier/EasyTier">EasyTier</a> 的去中心化<strong>异地组网</strong>能力，把身处家庭宽带、云服务器与手机蜂窝网络等不同网络环境中的 MaiBot 宿主机和 MaiPanel 客户端，自动拉入同一个私有加密虚拟局域网中互通；免去手动配置异地组网参数、申请公网 IP 或配置路由器端口映射，让你在外也能像身处同一局域网一样直接管理家中的 MaiBot WebUI。</p>

<table>
  <tr>
    <td width="50%" valign="top">
      <p><img src="docs/assets/icon-tunnel.svg" width="32" height="32" align="absmiddle" alt="" />&nbsp;&nbsp;<strong>EasyTier 异地组网，免公网暴露</strong><br /><sub>私有虚拟局域网 · NAT 打洞 P2P 直连 · 免 TUN 驱动</sub></p>
      <p>将不同物理网络下的宿主机与手机组成加密虚拟局域网，无需公网 IP、端口转发或安装虚拟网卡；优先通过 NAT 打洞建立点对点 P2P 直连，受限网络下自动经初始节点接力中转。</p>
    </td>
    <td width="50%" valign="top">
      <p><img src="docs/assets/icon-qr.svg" width="32" height="32" align="absmiddle" alt="" />&nbsp;&nbsp;<strong>扫码即连，轻松配对</strong><br /><sub>120 秒一次性二维码与 <code>MPB1:</code> 配对码</sub></p>
      <p>在 MaiBot WebUI 一键生成配对二维码，在 MaiPanel 手机端扫一扫并输入 WebUI 访问令牌即可完成绑定，免去手工填写网络参数。</p>
    </td>
  </tr>
  <tr>
    <td width="50%" valign="top">
      <p><img src="docs/assets/icon-shield.svg" width="32" height="32" align="absmiddle" alt="" />&nbsp;&nbsp;<strong>设备级安全与即时控制</strong><br /><sub>证书指纹固定 · 逐次验签 · 独立会话</sub></p>
      <p>每台设备拥有独立密钥与加密会话，可随时在插件端单独开关授权、重置会话或批量删除，旧凭证立即失效并断开在线连接。</p>
    </td>
    <td width="50%" valign="top">
      <p><img src="docs/assets/icon-panel.svg" width="32" height="32" align="absmiddle" alt="" />&nbsp;&nbsp;<strong>开箱即用的 WebUI 控制面板</strong><br /><sub>嵌入 MaiBot 侧边栏 · 一站式管理</sub></p>
      <p>内置实时隧道拓扑与在线设备监控、初始节点与自定义节点管理、EasyTier 核心一键校验下载、传输参数自动下发与脱敏日志查看器。</p>
    </td>
  </tr>
</table>

<br />

<h2><img src="docs/assets/sec-install.svg" width="30" height="30" align="absmiddle" alt="" />&nbsp;&nbsp;安装插件</h2>

<p><strong>前置条件：</strong>已部署 <strong>MaiBot <code>1.3.0</code> ~ <code>1.4.99</code></strong>（Python <code>3.12+</code>），并在手机上安装配套的 <a href="https://github.com/ChinoKou/MaiPanel"><strong>MaiPanel</strong></a> Android 客户端。</p>

<table>
  <tr>
    <td width="50%" valign="top">
      <p><strong>方式一：插件市场或 ZIP 安装</strong></p>
      <p>打开 MaiBot WebUI，在左侧边栏进入「扩展集成 → 插件市场」，搜索安装 MaiPanel 远程隧道桥；也可在页面点击「从 ZIP 安装插件」直接上传插件压缩包。</p>
    </td>
    <td width="50%" valign="top">
      <p><strong>方式二：手动放入 plugins 目录</strong></p>
      <p>将本仓库克隆或解压至 MaiBot 根目录的 <code>plugins/maipanel_bridge</code> 文件夹，重启 MaiBot 并在「扩展集成 → 插件扩展」中确认插件已开启。</p>
    </td>
  </tr>
</table>

<br />

<h2><img src="docs/assets/sec-runtime.svg" width="30" height="30" align="absmiddle" alt="" />&nbsp;&nbsp;运行说明</h2>

<p>为了在不开放公网端口的前提下让手机远程管理本机 MaiBot，插件会在你安装核心或启动服务后执行以下本机操作：</p>

<ul>
  <li><strong>下载并运行 EasyTier 程序</strong>：点击「下载安装」或「本地导入」时，插件先在临时目录校验官方压缩包，确认完整后把核心程序保存到插件数据目录并作为后台子进程运行，MaiBot 退出时自动一并结束；全程无需系统网卡驱动或管理员权限。</li>
  <li><strong>开启本机回环转发入口</strong>：启动服务后会在本机回环地址（默认 <code>127.0.0.1:18443</code>）建立加密通道，仅放行已扫码授权设备的请求并转发到本机 MaiBot WebUI（会中转 WebUI 登录会话凭证），不会向公网直接暴露端口。</li>
  <li><strong>外部下载与联网行为</strong>：手动点击「下载安装」时会访问内置加速镜像（<code>ghfast.top</code>、<code>gh-proxy.com</code>）或 GitHub 获取 EasyTier 官方发行包（可改为自定义镜像或离线本地导入）；公共节点目录默认使用内置列表，仅在你手动刷新或勾选开启定时同步后联网更新。</li>
  <li><strong>本机文件读写范围</strong>：配置、已授权设备记录、加密证书与校验后的 EasyTier 核心存放在 <code>data/plugins/chinokou.maipanel-bridge/</code>；下载缓存与运行期隧道配置存放在 <code>temp/plugins/chinokou.maipanel-bridge/</code>；仅在使用「本地导入」时读取你手动填写的 <code>.zip</code> 文件路径。停用或卸载插件后，删除上述两个目录即可完整清理。</li>
</ul>

<p>如需了解配对流程、进程守护方式、官方校验清单与完整防护设计，请参阅 <a href="docs/architecture.md">架构与安全</a>。</p>

<br />

<h2><img src="docs/assets/sec-guide.svg" width="30" height="30" align="absmiddle" alt="" />&nbsp;&nbsp;使用指南</h2>

<table>
  <tr>
    <td width="50%" valign="top">
      <p><strong>第一步 · 在 MaiBot WebUI 启动隧道桥</strong></p>
      <ol>
        <li>在左侧边栏「插件扩展」下点击「MaiPanel 远程隧道桥」进入控制面板。</li>
        <li>切换到「核心与日志」，点击「下载安装」自动拉取并校验 EasyTier 核心（内置多条加速镜像，也可填自定义镜像；离线环境点击「本地导入」导入对应平台的官方 <code>.zip</code> 压缩包）。</li>
        <li>切换到「节点管理」，点击「添加自定义节点」填入自建或分享的初始节点（最多 16 个；插件也内置了社区共享节点供开箱即用快速上手，长期使用建议自建中转节点），点击「保存节点配置」。</li>
        <li>点击顶栏「启动服务」；在「概览」确认本机虚拟 IPv4 与节点显示「已连通」后，点击「扫码配对」生成一次性二维码与 <code>MPB1:</code> 配对码。</li>
      </ol>
    </td>
    <td width="50%" valign="top">
      <p><strong>第二步 · 在 MaiPanel 手机端扫码登录</strong></p>
      <ol>
        <li>打开 MaiPanel，在「连接到 MaiBot」页点击「实例列表」右上角的「新建」，打开「新建连接」弹窗。</li>
        <li>在顶部模式栏切换至「隧道桥接」，点击「扫描配对二维码」扫描电脑上的二维码；或复制插件端配对码后依次点击「粘贴」与「解析配对码」。</li>
        <li>在「确认配对远程实例」核对网关证书指纹与中转节点后，点击「开始配对」，等待建立隧道并完成握手核验。</li>
        <li>隧道连通后填写实例名称（可选）与你的 MaiBot WebUI 访问令牌，点击「保存并登录」即可完成授权并进入面板。</li>
      </ol>
    </td>
  </tr>
</table>

<br />

<h2><img src="docs/assets/sec-panel.svg" width="30" height="30" align="absmiddle" alt="" />&nbsp;&nbsp;控制面板一览</h2>

<table>
  <thead>
    <tr>
      <th width="18%" align="left">标签页</th>
      <th align="left">你能在这里做什么</th>
    </tr>
  </thead>
  <tbody>
    <tr>
      <td><strong>概览</strong></td>
      <td>查看本机运行状态、一键复制虚拟局域网 WebUI 地址、查看运行时长与 NAT 类型，实时监控中转节点连接质量与在线 MaiPanel 设备。</td>
    </tr>
    <tr>
      <td><strong>节点管理</strong></td>
      <td>添加与管理自建或分享的初始节点；查看可用节点的协议、中转能力、连接负载与监测延迟，支持按需刷新与定时同步，方便快速上手。</td>
    </tr>
    <tr>
      <td><strong>配置设置</strong></td>
      <td>调整虚拟 IPv4、本地隧道端口、TLS 证书主机名、WebUI 上游地址与设备会话有效期（默认 168 小时）；调优 EasyTier 协议、压缩、加密、MTU 与打洞/代理开关，传输参数自动下发至手机端。</td>
    </tr>
    <tr>
      <td><strong>已授权设备</strong></td>
      <td>查看已绑定设备的公钥指纹、会话版本、配对与活跃时间；支持原地重命名设备、单台授权开关实时启停、重置会话，以及点击「多选」进入多选态后全选与批量删除。</td>
    </tr>
    <tr>
      <td><strong>核心与日志</strong></td>
      <td>查看宿主机平台与 EasyTier 核心及 CLI 就绪状态，一键多镜像下载或本地导入官方 <code>.zip</code> 包；按 <code>全部</code> / <code>INFO</code> / <code>WARN</code> / <code>ERROR</code> 筛选、刷新或清空脱敏运行日志。</td>
    </tr>
  </tbody>
</table>

<br />

<h2><img src="docs/assets/sec-faq.svg" width="30" height="30" align="absmiddle" alt="" />&nbsp;&nbsp;常见问题</h2>

<details>
  <summary><strong>页面提示 <code>webui.allowed_ips</code> 未放行 <code>127.0.0.1</code> 怎么办？</strong></summary>
  <p>插件通过本机回环地址向 MaiBot WebUI 转发访问请求。请在 MaiBot 的 WebUI 白名单配置 <code>webui.allowed_ips</code> 中添加 <code>127.0.0.1</code> 后重试。</p>
</details>

<details>
  <summary><strong>配对或远程连接时一直转圈或超时怎么办？</strong></summary>
  <p>对称 NAT 或严格防火墙环境下 P2P 打洞可能失败。请前往「节点管理」，确认已配置支持中转的初始节点（建议优先使用自建中转节点，也可临时勾选在线且标记「可中转」的节点），然后点击「保存并重启生效」。</p>
</details>

<details>
  <summary><strong>EasyTier 核心自动下载失败或速度过慢怎么办？</strong></summary>
  <p>点击「下载安装」后可填写自定义加速镜像前缀；也可以前往 <a href="https://github.com/EasyTier/EasyTier/releases">EasyTier Releases</a> 下载与页面「目标包」一致的官方 <code>.zip</code> 压缩包，再点击「本地导入」填入压缩包路径。</p>
</details>

<details>
  <summary><strong>修改虚拟 IPv4、本地隧道端口或 TLS 证书主机名后手机连不上了？</strong></summary>
  <p>改动虚拟 IPv4 或 TLS 证书主机名会重新签发通道证书，改动本地隧道端口会改变连接目标，旧实例的连接信息将不再匹配。请在 MaiPanel 中删除旧的隧道桥实例，回到插件页重新点击「扫码配对」绑定。</p>
</details>

<details>
  <summary><strong>哪些系统与 CPU 架构支持自动下载 EasyTier 核心？</strong></summary>
  <p>内置官方 SHA-256 校验支持 Windows（<code>x86_64</code> / <code>arm64</code> / <code>i686</code>）、Linux（<code>x86_64</code> / <code>aarch64</code> / <code>arm</code> / <code>armhf</code> / <code>armv7</code> / <code>armv7hf</code> / <code>riscv64</code> / <code>loongarch64</code> / <code>mips</code> / <code>mipsel</code> / <code>ppc64le</code>）、macOS（<code>aarch64</code> / <code>x86_64</code>）与 FreeBSD（<code>13.2-x86_64</code>），共 17 个官方预编译包。</p>
</details>

<br />

---

<div align="center">

<p><a href="docs/architecture.md">架构与安全</a> &nbsp;&middot;&nbsp; <a href="docs/development.md">开发指南</a> &nbsp;&middot;&nbsp; <a href="https://github.com/ChinoKou/MaiPanel">MaiPanel 客户端</a> &nbsp;&middot;&nbsp; <a href="https://github.com/EasyTier/EasyTier">EasyTier</a> &nbsp;&middot;&nbsp; <a href="https://github.com/ChinoKou/MaiPanel-Bridge/issues">问题反馈</a></p>

<p><sub>基于 <a href="LICENSE">GPL-3.0</a> 协议开源 &nbsp;&middot;&nbsp; <a href="THIRD_PARTY_NOTICES.md">第三方开源协议与素材声明</a></sub></p>

</div>
