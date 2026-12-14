#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
GitHubDirect — GitHub 直连加速工具
===================================
无需 VPN，让 github.com 及常用 GitHub 域名在国内网络直连。

原理（全自动，每次运行实时探测）：
  1. 通过国内 DNS-over-HTTPS（阿里 AliDNS / 360 / 腾讯 DNSPod）获取 GitHub
     相关域名的干净 A 记录 —— 直接连解析器 IP，绕开本地 DNS 污染；
  2. 对所有候选 IP 做 TCP + TLS(带 SNI) 真实连通性测速，只保留当前可用的；
  3. 把每个域名当前最快的可用 IP 写入系统 hosts（标记块管理，自动备份，
     可随时一键还原，不影响 hosts 里的其他内容）；
  4. 刷新 DNS 缓存 → 完整证书校验访问 github.com 验证 → 打开浏览器。

用法：
  双击运行 → 菜单操作（写 hosts 时自动请求管理员权限）
  --apply      一键加速（无菜单）
  --selftest   仅诊断测速（不改 hosts，无需管理员）
  --restore    还原 hosts（移除加速配置）
  --no-open    加速后不自动打开浏览器
  --version    显示版本

仅依赖 Python 标准库。构建单文件 exe 见 build.bat（PyInstaller）。
"""

import argparse
import concurrent.futures
import ctypes
import http.client
import ipaddress
import json
import os
import socket
import ssl
import subprocess
import sys
import time
import urllib.error
import urllib.request
import webbrowser

VERSION = "1.0.0"
TOOL_NAME = "GitHub 直连加速工具"
IS_WIN = sys.platform == "win32"

HOSTS_PATH = r"C:\Windows\System32\drivers\etc\hosts"
MARK_BEGIN = "# >>> GitHubDirect BEGIN"
MARK_END = "# <<< GitHubDirect END"
APP_DIR = os.path.join(os.environ.get("APPDATA", os.path.expanduser("~")),
                       "GitHubDirect")
LOCK_PATH = os.path.join(APP_DIR, "GitHubDirect.lock")

TCP_TIMEOUT = 2.0      # 秒：TCP 连接超时
TLS_TIMEOUT = 3.0      # 秒：TLS 握手超时
DOH_TIMEOUT = 5.0      # 秒：DoH 查询超时
VERIFY_TIMEOUT = 12.0  # 秒：最终验证请求超时
MAX_CANDIDATES = 8     # 每个域名参与测速的最大候选 IP 数
PROBE_WORKERS = 12     # 并行测速线程数

# 需要加速的 GitHub 相关域名（覆盖网页、git clone、Release 下载、图床等）
DOMAINS = [
    "github.com",
    "github.githubassets.com",         # 页面静态资源（CSS/JS/图标），必须可用
    "api.github.com",                  # API
    "gist.github.com",                 # Gist
    "codeload.github.com",             # 源码 zip 下载
    "nodeload.github.com",             # 同上（旧域名）
    "raw.githubusercontent.com",       # raw 文件（常被运营商 SNI 阻断，尽力而为）
    "objects.githubusercontent.com",   # Release 附件下载
    "avatars.githubusercontent.com",   # 头像
    "avatars0.githubusercontent.com",  # 头像（旧编号域名）
    "avatars1.githubusercontent.com",
    "avatars2.githubusercontent.com",
    "avatars3.githubusercontent.com",
    "camo.githubusercontent.com",      # issue/README 里的图片代理
    "github.io",                       # GitHub Pages
    "pkg.github.com",                  # GitHub Packages
]

# DoH 解析器：(固定IP, SNI主机名, URL路径模板, 额外Accept头)
# 全部使用固定 IP 直连，避免解析器域名本身被本地 DNS 污染。
RESOLVERS = [
    ("223.5.5.5",    "dns.alidns.com", "/resolve?name={d}&type=1", None),
    ("223.6.6.6",    "dns.alidns.com", "/resolve?name={d}&type=1", None),
    ("111.7.73.60",  "doh.360.cn",     "/r?name={d}&type=1",       None),
    ("39.156.84.71", "doh.360.cn",     "/r?name={d}&type=1",       None),
    ("119.29.29.29", "doh.pub",        "/dns-query?name={d}&type=A",
     "application/dns-json"),
]

# Fastly 公共池（github.io / *.githubusercontent.com / assets 共用）
_FASTLY = ["185.199.%d.%d" % (o, t)
           for o in (108, 109, 110, 111) for t in (133, 153, 215)]
_FASTLY_DOMAINS = {
    "github.githubassets.com", "raw.githubusercontent.com",
    "objects.githubusercontent.com", "avatars.githubusercontent.com",
    "avatars0.githubusercontent.com", "avatars1.githubusercontent.com",
    "avatars2.githubusercontent.com", "avatars3.githubusercontent.com",
    "camo.githubusercontent.com", "github.io",
}

# 内置兜底 IP 快照（2026-12-14 实测；DoH 全部失效时启用，仍会测速筛选）
SNAPSHOT = {
    "github.com": [
        "20.247.166.64", "20.6.7.17", "57.155.223.240",
        "20.205.243.166", "20.205.243.168", "20.27.177.113",
        "140.82.112.4", "140.82.113.4", "140.82.114.4",
        "140.82.116.4", "140.82.118.4", "140.82.120.4",
    ],
    "api.github.com": ["20.205.243.168", "20.205.243.166"],
    "codeload.github.com": ["20.6.7.16", "20.247.166.64"],
    "nodeload.github.com": ["20.6.7.16", "20.247.166.64"],
    "pkg.github.com": ["20.247.166.64"],
    "gist.github.com": [],
}
for _d in _FASTLY_DOMAINS:
    SNAPSHOT.setdefault(_d, list(_FASTLY))

# 已知无法用 hosts 解决的域名，输出说明
KNOWN_NOTES = {
    "raw.githubusercontent.com":
        "该域名目前被运营商在 TLS(SNI) 层阻断，hosts 方式对它无效；\n"
        "       查看 raw 文件内容可改用 github.com 网页，或 jsDelivr 等加速镜像。",
}


# --------------------------------------------------------------------------
# 控制台 / 编码
# --------------------------------------------------------------------------
def setup_console():
    if not IS_WIN:
        return
    try:
        k32 = ctypes.windll.kernel32
        k32.SetConsoleOutputCP(65001)
        k32.SetConsoleCP(65001)
        k32.SetConsoleTitleW("%s v%s" % (TOOL_NAME, VERSION))
        h = k32.GetStdHandle(-11)
        mode = ctypes.c_uint32(0)
        if k32.GetConsoleMode(h, ctypes.byref(mode)):
            k32.SetConsoleMode(h, mode.value | 0x0004)  # 启用 VT 处理
    except Exception:
        pass
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stdin.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass


def banner_text():
    line = "=" * 58
    return ("\n" + line +
            "\n   %s v%s\n"
            "   DoH 干净解析 · 并行测速 · hosts 加速 · 一键还原\n"
            % (TOOL_NAME, VERSION) + line)


def pause():
    try:
        input("\n  按回车继续...")
    except (EOFError, KeyboardInterrupt):
        print()


# --------------------------------------------------------------------------
# 管理员权限
# --------------------------------------------------------------------------
def is_admin():
    if not IS_WIN:
        return False
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def passthrough_args(args):
    """提权子进程需要继承的参数"""
    extra = []
    if args.no_open:
        extra.append("--no-open")
    if args.hosts != HOSTS_PATH:
        extra += ["--hosts", args.hosts]
    return extra


def relaunch_elevated(action_args, args):
    """用 runas 重新启动自己执行指定动作。返回 'launched'|'cancelled'|'error'"""
    try:
        if getattr(sys, "frozen", False):
            exe = sys.executable
            base = []
        else:
            exe = sys.executable
            base = [os.path.abspath(__file__)]
        params = subprocess.list2cmdline(
            base + action_args + ["--elevated"] + passthrough_args(args))
        rc = ctypes.windll.shell32.ShellExecuteW(None, "runas", exe, params,
                                                 None, 1)
        return "launched" if rc > 32 else "cancelled"
    except Exception:
        return "error"


# --------------------------------------------------------------------------
# DoH 客户端（固定 IP 直连 + 正确 SNI，绕开本地 DNS 污染）
# --------------------------------------------------------------------------
def doh_query(pinned_ip, sni_host, path_tmpl, domain, accept=None,
              timeout=DOH_TIMEOUT):
    """返回 A 记录 IP 列表；None 表示解析器本身不可达。"""
    conn = None
    raw = None
    try:
        ctx = ssl.create_default_context()
        raw = socket.create_connection((pinned_ip, 443), timeout=timeout)
        conn = http.client.HTTPSConnection(sni_host, timeout=timeout,
                                           context=ctx)
        conn.sock = ctx.wrap_socket(raw, server_hostname=sni_host)
        headers = {"User-Agent": "GitHubDirect/%s" % VERSION,
                   "Accept": accept or "*/*"}
        conn.request("GET", path_tmpl.format(d=domain), headers=headers)
        resp = conn.getresponse()
        body = resp.read()
        if resp.status != 200:
            return None
        data = json.loads(body.decode("utf-8", "replace"))
    except Exception:
        return None
    finally:
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass
        elif raw is not None:
            try:
                raw.close()
            except Exception:
                pass

    ips = []
    for a in data.get("Answer") or []:
        if a.get("type") in (1, "1") and isinstance(a.get("data"), str):
            try:
                ipaddress.IPv4Address(a["data"])
                ips.append(a["data"])
            except ValueError:
                pass
    return ips


def fetch_candidates(say):
    """多轮 DoH 查询 + 内置兜底快照 → {domain: [候选IP, ...]}"""
    say("[1/4] 正在通过国内 DoH 获取 GitHub 域名的干净解析…")

    # 1) 解析器健康检查（并行），顺带收集 github.com 的结果
    health = {}
    with concurrent.futures.ThreadPoolExecutor(
            max_workers=len(RESOLVERS)) as ex:
        fmap = {ex.submit(doh_query, r[0], r[1], r[2], "github.com", r[3]): r
                for r in RESOLVERS}
        for fu in concurrent.futures.as_completed(fmap):
            health[fmap[fu]] = fu.result()

    live = [r for r in RESOLVERS if health.get(r) is not None]
    dead = [r for r in RESOLVERS if health.get(r) is None]
    if live:
        say("      可用 DoH: " + ", ".join("%s(%s)" % (r[1], r[0]) for r in live))
    if dead:
        say("      不可用 DoH: " + ", ".join("%s(%s)" % (r[1], r[0]) for r in dead))

    pool = {d: [] for d in DOMAINS}
    seen = {d: set() for d in DOMAINS}

    def add(dom, ip):
        if dom in pool and ip and ip not in seen[dom] and len(pool[dom]) < 12:
            seen[dom].add(ip)
            pool[dom].append(ip)

    # 2) 在可用解析器上查全部域名；查两轮以捕捉轮换/变化的答案
    for _round in (1, 2):
        if not live:
            break
        with concurrent.futures.ThreadPoolExecutor(max_workers=12) as ex:
            futs = {}
            for r in live:
                for d in DOMAINS:
                    futs[ex.submit(doh_query, r[0], r[1], r[2], d, r[3])] = d
            for fu in concurrent.futures.as_completed(futs):
                ips = fu.result()
                if ips:
                    for ip in ips:
                        add(futs[fu], ip)

    # 3) 健康检查阶段顺带拿到的 github.com 结果
    for r in live:
        for ip in (health.get(r) or []):
            add("github.com", ip)

    # 4) 内置兜底快照
    for d in DOMAINS:
        for ip in SNAPSHOT.get(d, []):
            add(d, ip)

    # 截断到测速上限（DoH 新结果优先）
    for d in DOMAINS:
        pool[d] = pool[d][:MAX_CANDIDATES]

    total = sum(len(v) for v in pool.values())
    say("      共收集 %d 个候选 IP（%d 个域名）" % (total, len(DOMAINS)))
    return pool


# --------------------------------------------------------------------------
# 测速（TCP + TLS/SNI 真实探测，而非简单 ping）
# --------------------------------------------------------------------------
_INSECURE_CTX = None


def _insecure_ctx():
    global _INSECURE_CTX
    if _INSECURE_CTX is None:
        c = ssl.create_default_context()
        c.check_hostname = False
        c.verify_mode = ssl.CERT_NONE
        _INSECURE_CTX = c
    return _INSECURE_CTX


def probe(ip, sni):
    """TCP+TLS(带SNI) 探测。成功返回 (ip, 延迟ms)，失败返回 None。"""
    t0 = time.monotonic()
    s = None
    try:
        s = socket.create_connection((ip, 443), timeout=TCP_TIMEOUT)
        s.settimeout(TLS_TIMEOUT)
        ss = _insecure_ctx().wrap_socket(s, server_hostname=sni)
        ms = (time.monotonic() - t0) * 1000
        ss.close()
        return (ip, ms)
    except Exception:
        return None
    finally:
        if s is not None:
            try:
                s.close()
            except Exception:
                pass


def speed_test(pool, say):
    """并行测速。返回 {domain: [(延迟ms, ip), ...] 按延迟升序}"""
    say("[2/4] 正在并行测速（TCP + TLS/SNI 真实探测）…")
    ok = {}
    tasks = [(d, ip) for d in DOMAINS for ip in pool[d]]
    if not tasks:
        return ok
    tty = sys.stdout.isatty()
    total_n = len(tasks)
    done = 0
    with concurrent.futures.ThreadPoolExecutor(max_workers=PROBE_WORKERS) as ex:
        futs = {ex.submit(probe, ip, d): (d, ip) for d, ip in tasks}
        for fu in concurrent.futures.as_completed(futs):
            d, ip = futs[fu]
            r = fu.result()
            if r is not None:
                rip, ms = r
                ok.setdefault(d, []).append((round(ms), rip))
            done += 1
            if tty and (done % 20 == 0 or done == total_n):
                sys.stdout.write("\r      测速中… %d/%d" % (done, total_n))
                sys.stdout.flush()
    if tty:
        sys.stdout.write("\n")
        sys.stdout.flush()
    for d in ok:
        ok[d].sort(key=lambda x: x[0])
    return ok


def cross_fix(ok, say):
    """对无可用结果的域名，借用 github.com / assets 的可用 IP 重试
    （GitHub 前端为同集群虚拟主机，一个可用 IP 常可服务多个域名）。"""
    gh_best = ok["github.com"][0][1] if ok.get("github.com") else None
    assets_best = (ok["github.githubassets.com"][0][1]
                   if ok.get("github.githubassets.com") else None)
    extra = {}
    for d in DOMAINS:
        if ok.get(d) or d == "github.com":
            continue
        cands = []
        if gh_best:
            cands.append(gh_best)
        if assets_best and d in _FASTLY_DOMAINS:
            cands.append(assets_best)
        if cands:
            extra[d] = cands
    if not extra:
        return ok
    say("      对无结果域名做跨域借用 IP 重试…")
    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as ex:
        futs = {}
        for d, ips in extra.items():
            for ip in ips:
                futs[ex.submit(probe, ip, d)] = (d, ip)
        for fu in concurrent.futures.as_completed(futs):
            d, ip = futs[fu]
            r = fu.result()
            if r is not None:
                rip, ms = r
                ok.setdefault(d, []).append((ms, rip))
                ok[d].sort(key=lambda x: x[0])
    return ok


def select_best(ok):
    """{domain: (ip, 延迟ms)}，只包含 TLS 探测通过的域名"""
    sel = {}
    for d in DOMAINS:
        if ok.get(d):
            ms, ip = ok[d][0]
            sel[d] = (ip, ms)
    return sel


def print_results(sel):
    print("      已选出 %d/%d 个域名的可用 IP：" % (len(sel), len(DOMAINS)))
    for d in DOMAINS:
        if d in sel:
            ip, ms = sel[d]
            print("        %-32s ✅  %-16s %5d ms" % (d, ip, ms))
        else:
            print("        %-32s ❌  无可用 IP" % d)
    failed = [d for d in DOMAINS if d not in sel]
    if failed:
        print("")
        print("      说明：")
        for d in failed:
            note = KNOWN_NOTES.get(d)
            if note:
                print("        · %s: %s" % (d, note))
            else:
                print("        · %s: 所有候选 IP 均不可达（可能被间歇性阻断，"
                      "可稍后重跑或换网络）" % d)


# --------------------------------------------------------------------------
# hosts 文件操作（字节级标记块管理，不改动其他内容）
# --------------------------------------------------------------------------
def read_hosts_bytes(path):
    try:
        with open(path, "rb") as f:
            return f.read()
    except FileNotFoundError:
        return b""


def strip_block(data):
    """移除旧的 GitHubDirect 标记块（含标记行本身），其余字节原样保留"""
    begin = MARK_BEGIN.encode("ascii")
    end = MARK_END.encode("ascii")
    out = []
    skipping = False
    for ln in data.split(b"\n"):
        core = ln.rstrip(b"\r")
        if core.startswith(begin):
            skipping = True
            continue
        if skipping:
            if core.startswith(end):
                skipping = False
            continue
        out.append(ln)
    return b"\n".join(out)


def backup_hosts(data):
    """备份原 hosts 到 %APPDATA%\\GitHubDirect，仅保留最近 10 份"""
    os.makedirs(APP_DIR, exist_ok=True)
    ts = time.strftime("%Y%m%d_%H%M%S")
    path = os.path.join(APP_DIR, "hosts.backup." + ts)
    with open(path, "wb") as f:
        f.write(data)
    try:
        olds = sorted(
            (os.path.join(APP_DIR, n) for n in os.listdir(APP_DIR)
             if n.startswith("hosts.backup.")),
            key=os.path.getmtime, reverse=True)
        for old in olds[10:]:
            os.remove(old)
    except OSError:
        pass
    return path


def _write_file(path, data):
    try:
        with open(path, "wb") as f:
            f.write(data)
    except PermissionError:
        os.chmod(path, 0o666)
        with open(path, "wb") as f:
            f.write(data)


def write_hosts_block(entries, hosts_path):
    """写入标记块。entries: [(domain, ip), ...]。返回备份路径或 None。"""
    data = read_hosts_bytes(hosts_path)
    if data[:2] in (b"\xff\xfe", b"\xfe\xff"):
        raise RuntimeError("hosts 文件为 UTF-16 编码，请先用记事本将其另存为 "
                           "ANSI/UTF-8 编码后再使用本工具")
    backup = backup_hosts(data) if hosts_path == HOSTS_PATH else None

    lines = ["%s %s" % (MARK_BEGIN, time.strftime("%Y-%m-%d %H:%M:%S"))]
    for dom, ip in entries:
        lines.append("%s %s" % (ip, dom))
    lines.append(MARK_END)
    block = ("\r\n".join(lines) + "\r\n").encode("ascii")

    new = strip_block(data)
    if new and not new.endswith(b"\n"):
        new += b"\r\n"
    new += block
    _write_file(hosts_path, new)
    return backup


def restore_hosts_block(hosts_path):
    """移除标记块。返回 True 表示确实移除过配置。"""
    data = read_hosts_bytes(hosts_path)
    if MARK_BEGIN.encode("ascii") not in data:
        return False
    if hosts_path == HOSTS_PATH:
        backup_hosts(data)
    _write_file(hosts_path, strip_block(data))
    return True


def flush_dns(say):
    if not IS_WIN:
        return
    try:
        subprocess.run(["ipconfig", "/flushdns"],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                       timeout=15,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW",
                                             0x08000000))
        say("      ✓ DNS 缓存已刷新")
    except Exception:
        say("      ⚠ DNS 缓存刷新失败，可手动执行 ipconfig /flushdns")


def verify_github():
    """经系统解析（hosts 生效）完整证书校验访问 github.com。
    返回 (是否可达, 描述)。"""
    try:
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        req = urllib.request.Request(
            "https://github.com/",
            headers={"User-Agent": "Mozilla/5.0 (GitHubDirect)"})
        t0 = time.monotonic()
        with opener.open(req, timeout=VERIFY_TIMEOUT) as r:
            code = r.status
        ms = (time.monotonic() - t0) * 1000
        return (code is not None and code < 500,
                "HTTP %s，耗时 %d ms" % (code, ms))
    except urllib.error.HTTPError as e:
        return (e.code < 500, "HTTP %s（服务器有响应，链路可达）" % e.code)
    except Exception as e:
        return (False, "%s: %s" % (type(e).__name__, e))


# --------------------------------------------------------------------------
# 单实例锁
# --------------------------------------------------------------------------
def acquire_lock(say):
    try:
        os.makedirs(APP_DIR, exist_ok=True)
        fd = os.open(LOCK_PATH, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        os.write(fd, str(os.getpid()).encode("ascii"))
        os.close(fd)
        return True
    except FileExistsError:
        try:
            if time.time() - os.path.getmtime(LOCK_PATH) > 300:
                os.remove(LOCK_PATH)
                return acquire_lock(say)
        except OSError:
            pass
        say("⚠ 另一个 GitHubDirect 实例正在运行，请稍后再试")
        return False
    except OSError as e:
        say("⚠ 无法创建锁文件（%s），继续执行" % e)
        return True


def release_lock():
    try:
        os.remove(LOCK_PATH)
    except OSError:
        pass


# --------------------------------------------------------------------------
# 主流程
# --------------------------------------------------------------------------
def do_apply(write, open_browser, hosts_path, say=print):
    """完整流程：取解析 → 测速 → (可选)写 hosts → 验证 → 开浏览器"""
    t0 = time.monotonic()

    pool = fetch_candidates(say)
    if not any(pool.values()):
        say("❌ 未能获取任何解析结果，请检查本机网络后重试")
        return 1

    ok = speed_test(pool, say)
    ok = cross_fix(ok, say)
    sel = select_best(ok)
    print_results(sel)

    if "github.com" not in sel:
        say("")
        say("❌ github.com 主站本身不可达 —— 当前网络封堵较重，hosts 方式无法")
        say("   解决。可尝试更换网络（如手机热点）后重跑，或改用其他合规通道。")
        return 1

    if not write:
        say("")
        say("（诊断模式：未修改 hosts。要应用请选择菜单 [1] 或使用 --apply）")
        return 0

    # ---- 写入 hosts ----
    if not acquire_lock(say):
        return 1
    verify_ok = None
    try:
        say("[3/4] 正在写入 hosts…")
        entries = [(d, sel[d][0]) for d in DOMAINS if d in sel]
        try:
            backup = write_hosts_block(entries, hosts_path)
        except (RuntimeError, OSError) as e:
            say("❌ 写入 hosts 失败：%s" % e)
            return 1
        say("      ✓ 已写入 %d 个域名 → %s" % (len(entries), hosts_path))
        if backup:
            say("      ✓ 原文件已备份：%s" % backup)
        flush_dns(say)

        say("[4/4] 正在验证加速效果（完整证书校验）…")
        if hosts_path != HOSTS_PATH:
            say("      （测试模式：跳过真实验证与打开浏览器）")
        else:
            verify_ok, desc = verify_github()
            if verify_ok:
                say("      ✓ https://github.com 访问正常：%s" % desc)
            else:
                say("      ⚠ 验证未通过：%s" % desc)
                say("        hosts 已写入但访问仍异常，可重启浏览器或稍后重跑本工具")
            if open_browser:
                try:
                    webbrowser.open("https://github.com")
                except Exception:
                    pass
    finally:
        release_lock()

    line = "=" * 58
    print("")
    print(line)
    if verify_ok is False:
        print("  ⚠ 配置已写入，但验证未通过（详见上方信息）  耗时 %.1f 秒"
              % (time.monotonic() - t0))
    else:
        print("  ✅ 加速完成！github.com → %s  耗时 %.1f 秒"
              % (sel["github.com"][0], time.monotonic() - t0))
    print("  💡 若页面仍打不开：在浏览器按 Ctrl+F5 强制刷新，或重启浏览器")
    print("  💡 GitHub 的 IP 会随时间变化，访问变慢时重跑本工具即可")
    print("  💡 想撤销加速：菜单选 [3] 还原 hosts（或命令行 --restore）")
    print(line)
    return 0


def do_restore(hosts_path, say=print):
    say("[还原] 正在移除 hosts 中的 GitHubDirect 加速配置…")
    if not acquire_lock(say):
        return 1
    try:
        try:
            existed = restore_hosts_block(hosts_path)
        except (RuntimeError, OSError) as e:
            say("❌ 还原失败：%s" % e)
            return 1
        if not existed:
            say("      hosts 中没有 GitHubDirect 的配置，无需还原")
            return 0
        flush_dns(say)
        say("      ✓ 已移除加速配置并刷新 DNS 缓存")
        say("      GitHub 已恢复走系统默认解析（无加速时可能重新无法访问）")
        return 0
    finally:
        release_lock()


def menu(args):
    while True:
        print(banner_text())
        print("  [1] 一键加速（测速选优 → 写 hosts → 打开 GitHub）")
        print("  [2] 连通性诊断（仅测速，不改 hosts，无需管理员）")
        print("  [3] 还原 hosts（移除加速配置）")
        print("  [4] 退出")
        try:
            choice = input("\n  请选择 [1-4]: ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            return
        test_mode = args.hosts != HOSTS_PATH
        if choice == "1":
            if is_admin() or test_mode:
                do_apply(True, not args.no_open, args.hosts)
                pause()
            elif args.no_elevate:
                print("  ❌ 写 hosts 需要管理员权限（已指定 --no-elevate）")
            else:
                r = relaunch_elevated(["--apply"], args)
                if r == "launched":
                    print("  正在新窗口以管理员权限继续加速…")
                    return
                print("  ❌ 未获得管理员权限，已取消加速")
        elif choice == "2":
            do_apply(False, False, args.hosts)
            pause()
        elif choice == "3":
            if is_admin() or test_mode:
                do_restore(args.hosts)
                pause()
            elif args.no_elevate:
                print("  ❌ 还原 hosts 需要管理员权限（已指定 --no-elevate）")
            else:
                r = relaunch_elevated(["--restore"], args)
                if r == "launched":
                    print("  正在新窗口以管理员权限继续还原…")
                    return
                print("  ❌ 未获得管理员权限")
        elif choice in ("4", ""):
            return
        else:
            print("  无效输入，请输入 1-4")


def parse_args(argv=None):
    p = argparse.ArgumentParser(
        prog="GitHubDirect",
        description="%s v%s —— 无需 VPN 直连 GitHub" % (TOOL_NAME, VERSION))
    p.add_argument("--apply", action="store_true",
                   help="一键加速后退出（不进入菜单）")
    p.add_argument("--selftest", action="store_true",
                   help="仅诊断测速，不修改 hosts（无需管理员）")
    p.add_argument("--restore", action="store_true",
                   help="还原 hosts（移除加速配置）")
    p.add_argument("--no-open", action="store_true",
                   help="加速后不自动打开浏览器")
    p.add_argument("--no-elevate", action="store_true",
                   help="不自动请求管理员权限")
    p.add_argument("--elevated", action="store_true", help=argparse.SUPPRESS)
    p.add_argument("--hosts", default=HOSTS_PATH, help=argparse.SUPPRESS)
    p.add_argument("--version", action="version",
                   version="%s v%s" % (TOOL_NAME, VERSION))
    return p.parse_args(argv)


def main(argv=None):
    args = parse_args(argv)
    setup_console()
    test_mode = args.hosts != HOSTS_PATH

    if args.selftest:
        print(banner_text())
        do_apply(False, False, args.hosts)
        pause()
        return 0

    if not IS_WIN:
        print("本工具仅支持 Windows 系统")
        return 1

    if args.restore:
        if is_admin() or test_mode:
            do_restore(args.hosts)
            pause()
            return 0
        if args.no_elevate or args.elevated:
            print("❌ 还原 hosts 需要管理员权限")
            return 1
        r = relaunch_elevated(["--restore"], args)
        if r == "launched":
            print("  正在新窗口以管理员权限继续…")
            return 0
        print("❌ 未获得管理员权限")
        return 1

    if args.apply:
        if is_admin() or test_mode:
            print(banner_text())
            do_apply(True, not args.no_open, args.hosts)
            pause()
            return 0
        if args.no_elevate or args.elevated:
            print("❌ 写 hosts 需要管理员权限")
            return 1
        r = relaunch_elevated(["--apply"], args)
        if r == "launched":
            print("  正在新窗口以管理员权限继续…")
            return 0
        print("❌ 未获得管理员权限")
        return 1

    menu(args)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        print("\n已中断")
        sys.exit(130)