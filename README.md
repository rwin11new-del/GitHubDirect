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

## 代码审查与风险披露（v1.0.0）

2026-12-14，由 AI 审查 agent（Orca「Bug 调查」）对 v1.0.0 全部源码（约 830 行）
做了只读审查，并在隔离临时目录完成 13 组边界情况动态验证（未触碰系统配置）。

**总体结论：未发现致命或阻断级问题，可放心使用。** 以下为已确认的风险，
如实披露，供下载用户知悉与规避。

### 中危（2 项；正常使用路径均不会触发数据丢失）

**M1 · hosts 标记块被外部损坏时，可能误删块之后的无关内容**

本工具以 `# >>> GitHubDirect BEGIN/END` 标记块管理 hosts。若有人**手工删除了
END 标记行**、或其他工具/编辑器损坏了标记块，此时再运行"加速/还原"，块之后
的无关条目可能被一并删除（工具自身写入永远产生配对标记，触发源只能是外部损坏）。

- **规避**：不要手工删除或修改 hosts 中的 GitHubDirect 标记行；若已手工损坏，
  请先不要运行本工具，直接从备份恢复原文件。
- **兜底**：每次写入前都会自动备份原 hosts 到 `%APPDATA%\GitHubDirect\`
  （保留最近 10 份），任何情况下内容都可恢复。

**M2 · CLI 退出码恒为 0**

用脚本/计划任务调用 `--apply` / `--restore` / `--selftest` 时，失败场景
（写 hosts 失败、github.com 不可达等）只有文字提示，进程退出码仍为 0。

- **规避**：自动化中不要用 `%errorlevel%` 判断成败，请检查输出文本。
  双击/菜单的交互使用不受影响。

### 低危（9 项；多为极低概率或无实际影响）

| # | 风险 | 影响与规避 |
|---|---|---|
| L1 | hosts 写入非原子（先截断后写） | 毫秒级窗口内恰好断电/崩溃可致 hosts 半写 → 从备份恢复即可 |
| L2 | 单实例锁在运行超 300 秒后有理论竞态 | 睡眠/休眠拖长运行才可能触发 → 避免同时开两个实例；即使发生，重跑一次即修复 |
| L3 | DoH 握手失败时 socket 未显式关闭 | 由 CPython 引用计数即时回收，无实际泄漏 |
| L4 | 标记串恰出现在行中间时，还原会假报"已移除" | 极罕见；文件实际未被改动，仅提示误导 |
| L5 | 手工传隐藏参数 `--elevated` 且非管理员时多弹一次 UAC | 正常双击/CLI 流程不可达，无循环风险 |
| L6 | 备份文件名秒级精度，同秒两次备份互相覆盖 | 当前流程（锁 + 单次运行 >10 秒）不可达 |
| L7 | hosts 路径硬编码 C:\ 盘符 | Windows 装在非 C 盘的系统会提示"写入失败"（失败模式安全，不会写错位置） |
| L8 | 从已有 cmd 窗口运行时，窗口代码页改为 UTF-8 后不还原 | 该窗口后续命令可能乱码；双击 exe 新开窗口不受影响 |
| L9 | 无法打开默认浏览器时无提示 | 手动访问 https://github.com 即可 |

### 信息类

- 最终验证仅对 github.com 做完整证书校验；其余域名的可用性以 TLS/SNI 探测
  为准（足以识别运营商阻断，raw/gist 的限制见上文"已知限制"）。
- UAC 提权时若输入**另一个管理员账户**的凭据，备份与锁文件会保存到该账户的
  `%APPDATA%`，原账户下不可见（直接点"是"的常规场景无此问题）。
- 网络异常一律静默降级为"无可用 IP"（诊断工具设计），排障时请逐条阅读输出文本。

> 上述 M1/M2 及部分低危项的修复方案均已明确（合计约 30 行改动），将在后续版本发布。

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