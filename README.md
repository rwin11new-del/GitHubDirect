# GitHubDirect ⚡

**无需 VPN、无需安装 —— 单个 exe 让 GitHub 在国内网络直连。**

工具实时探测当前网络下真正可用的 GitHub IP（国内 DoH 干净解析 + TCP/TLS 并行测速），
把最快的结果写入系统 hosts，并完整验证后才算成功。不依赖任何写死的"可用 IP 列表"，
IP 变了重跑一次即可。

> **下载最新版：** [GitHubDirect.exe（v1.0.0）](https://github.com/rwin11new-del/GitHubDirect/releases/latest/download/GitHubDirect.exe)（约 9 MB，单文件，双击即用）

> 实测（2026-12-14，家用宽带，GitHub 被 DNS 污染 + SNI 阻断的环境）：
> 16 个 GitHub 相关域名中 **14~15 个加速成功**，网页、git clone、Release 下载、
> 头像、API 全部可用，全程 12~16 秒。

## 特性

- 🚀 **单文件 exe**（约 9 MB），纯 Python 标准库构建，无任何运行时依赖
- 📡 **实时探测选优**：直连阿里 DoH（固定 IP + 正确 SNI，绕开 DNS 污染），
  多轮查询捕捉轮换答案；12 线程并行 TCP+TLS 真实握手测速，只留当前可用的
- 🌐 **覆盖 16 个域名**：github.com、静态资源、api、gist、codeload/nodeload、
  raw、Release 附件（objects）、头像（avatars0-3）、camo 图片、github.io、pkg
- 🔁 **跨域借 IP 兜底**：某域名解析被污染时，自动尝试其他域名的可用 IP
- 🛡️ **安全写入 hosts**：只管理自己的标记块（`# >>> GitHubDirect BEGIN/END`），
  其余内容逐字节保留；写入前自动备份到 `%APPDATA%\GitHubDirect\`（保留 10 份）
- ✅ **验证闭环**：刷新 DNS 后以完整证书校验实访 `https://github.com`，确认生效才报成功
- ↩️ **一键还原**：随时移除本工具写入的全部配置

## 快速开始

1. 下载 [GitHubDirect.exe](https://github.com/rwin11new-del/GitHubDirect/releases/latest/download/GitHubDirect.exe)
2. 双击运行，UAC 弹窗点 **"是"**（仅写 hosts 需要管理员权限；诊断模式不需要）
3. 菜单选择：

| 选项 | 功能 |
|---|---|
| **[1] 一键加速** | 测速选优 → 写 hosts → 刷新 DNS → 验证 → 打开浏览器 |
| [2] 连通性诊断 | 仅测速，不改任何系统配置，无需管理员 |
| [3] 还原 hosts | 一键移除本工具写入的全部配置 |
| [4] 退出 | — |

加速后若浏览器仍打不开：`Ctrl+F5` 强制刷新或重启浏览器（浏览器内部有 DNS/连接缓存）。

## 命令行参数

```bat
GitHubDirect.exe                :: 菜单模式（双击默认）
GitHubDirect.exe --apply        :: 一键加速后退出（不弹菜单）
GitHubDirect.exe --selftest     :: 仅诊断，不改 hosts，无需管理员
GitHubDirect.exe --restore      :: 还原 hosts
GitHubDirect.exe --no-open      :: 加速后不自动打开浏览器
```

## 工作原理

1. **绕开 DNS 污染**：用固定 IP 直连国内 DoH 解析器（AliDNS，兜底 360/腾讯 DNSPod）
   查询各域名的干净 A 记录 —— 解析器连接本身也做 SNI/TLS 校验，防止被中间人；
2. **真实测速**：对每个候选 IP 做 TCP 连接 + TLS(带 SNI) 握手探测（不是 ping），
   并行执行，取延迟最低且当前可用的；
3. **标记块写入 hosts**：幂等替换自己的块，自动备份原文件；
4. **验证**：`ipconfig /flushdns` 后完整证书校验访问 github.com，确认 200。

## 已知限制

- **raw.githubusercontent.com / gist.github.com**：这两个域名被运营商在 TLS(SNI)
  层阻断（连接直接重置），与 DNS 无关，hosts 方式无法解决。查看 raw 内容可改用
  github.com 网页视图或 jsDelivr 镜像（`https://cdn.jsdelivr.net/gh/用户/仓库@分支/路径`）。
  阻断是间歇性的，工具每次运行都会重试，通了会自动写上。
- **SmartScreen 提示**：exe 未做数字签名，首次运行可能提示"Windows 已保护你的电脑"，
  点"更多信息 → 仍要运行"即可；个别杀软可能误报 PyInstaller 打包程序，可添加信任
  或从源码自行构建。
- **时效性**：GitHub 的 IP 与封堵策略会变化，访问变慢时重跑一次 [1] 即可（约 15 秒）。

## 从源码构建

需要 Python 3.9+：

```bat
pip install pyinstaller pillow
build.bat        :: 产物在 dist\GitHubDirect.exe
```

| 文件 | 说明 |
|---|---|
| `github_direct.py` | 主程序（纯标准库） |
| `make_icon.py` | 生成图标 |
| `version_info.txt` | exe 版本信息 |
| `build.bat` | 一键构建 |

## 与同类工具的关系

与 GitHub520、dev-sidecar 等不冲突：本工具只管理自己的 hosts 标记块，
不碰其他内容，各工具各管各的块。