# -*- coding: utf-8 -*-
"""manager.py — 多 CLI 架构的会话管理器（TUI 面板 + 命令集）。

形态：单文件 Python 脚本（TUI 面板 + 命令集），随模板安装到项目管理目录根。
零决策原则——路径与命令一律由调用方（编排者 / 用户）在参数中给出，本脚本
不解析 modules.json / setting.local.json / 看板等任何业务配置。

用法速览：
    python manager.py                    TUI 状态面板（PowerShell / cmd 控制台）
    python manager.py start [--no-attach]   建会话 + 编排者窗口（--no-attach 仅就绪）
    python manager.py status / attach / view / dev-start / dev-done / wait
    python manager.py dev-stop / stop / watch
    python manager.py --selftest <秒>    面板无头渲染冒烟（不读键，到时自动退）

底层：psmux（tmux 3.4.0 Windows 移植版，须 ≥ 3.4.0）。每个 CLI 一个独立 psmux
会话：主会话（名 = 项目目录名）只放编排者窗口，每个模块 CLI 占会话
<会话>-<模块ID>（窗口名仍 = 模块ID）。会话与终端窗口解耦——关闭 attach 客户端
不影响会话内进程（psmux 语义）；各 CLI 的控制台相互独立，可并排打开。

实证依据（psmux 3.3.7，2026-11-26/27 机制探针，P4 试点复核；滚轮条目于
2026-12-09、多会话条目于 2026-12-10 在 3.4.0 复核）：
- 窗口命令经 PowerShell 解释：唯一可靠形态 = 单字符串无引号参数
  （本脚本统一 "cmd.exe /c <bootstrap.cmd>" + 8.3 短路径规避空格）；
  run-shell / pipe-pane 命令经 psmux 服务器继承的 Git Bash 解释，
  路径用 D:/ 形态。
- new-session 不接受窗口命令（其命令参数走 CreateProcessW 直接引号包装，
  与 new-window 的 PowerShell 解释路径不同，必失败）——先建会话（自带
  默认 shell 初始窗口），再补建目标窗口，最后销毁默认窗口（两步建）。
- 多会话模型（2026-12-10，3.4.0）：每个会话一个服务进程（另有 __warm__
  预热待命进程）；会话的「当前窗口」是会话级状态——同一会话挂多个客户端
  必然同屏（打开第二个 CLI 的控制台即把第一个也切走），且无会话组、不支持
  跨会话 link-window，故每个 CLI 独占一个会话。list-windows -a 跨会话枚举
  （约 37ms/次；无服务时 rc=0 空输出、无副作用）；会话选项按会话隔离
  （mouse / status-* 须逐会话设置），且可挂用户选项（@name，格式串
  #{@name} 可读）——用作会话归属标记，防同名前缀的他项目会话被误认。
  唯一窗口的进程退出后会话与服务进程自行消亡（无残留空会话）；
  kill-session 只杀该会话；kill-server 是整个命名空间（会连带其他项目，
  本脚本不用）；new-session -d 默认 120x30，-x/-y 指定初始尺寸；目标
  解析为精确匹配（-t A 不吃 A-mod）。
- attach 只认会话目标（-t sess:win 不落指定窗口）：主会话多窗口时先
  select-window；psmux 客户端内改用 switch-client 切换当前客户端（键入
  该命令的客户端即被切换，跨服务进程有效；客户端内再 attach 会嵌套）。
- kill-window / kill-session 均收整棵进程树；窗口存活以 list-windows -a
  为唯一事实源。
- capture-pane 缺 -t 参数会静默回退当前会话窗口（P4 实证漏抓）——每条
  psmux 命令必须带 -t。
- alert-silence/activity/bell/pane-died 钩子事件均不触发（pane-died 经
  CLI 自然退出与 kill-window 双路实证；对照直调 run-shell 正常，故是
  事件不发射而非命令形态问题）：静默看护由 watch 轮询 output.log mtime
  实现，崩溃判定由 wait 轮询窗口存活实现——脚本不注册任何钩子。
- 静默看护双判据（P4 实证 + 试点 2h 停滞教训）：① 真静默——output.log
  超阈值无更新，覆盖提问式门禁（AskUserQuestion）等待与 CLI 真挂起；
  ② 原生确认提示在场——Claude Code 的工具权限确认等待期间 spinner 持续
  动画、日志持续更新，①永不触发，故 watch 另以 capture-pane 周期扫描
  窗口屏幕确认提示签名（屏幕实况是地面真相；提示字节在流中是间歇重绘，
  尾部扫描会漏检），持续在屏超过较短的驻留阈值即告警（默认 15s；① 默认
  180s——共用一个阈值时确认框要挂满 180s 面板才翻「等待输入」）。签名 =
  选择框选中项行「❯ 1.」（权限确认/提问选择/目录信任/计划退出等各类对话框
  的共同形态，不随版本措辞变化）或确认文案短句，只看屏幕底部若干行
  （对话框贴着输入框；转录内容里偶然出现的同句不计）。
- cmd.exe 裸名解析被禁：psmux 进程链继承 MSYS 的 NoDefaultCurrentDirectory
  InExePath（安全默认），cwd 内 .cmd/.exe 不再按名解析（实证 9009）——
  bootstrap 先清除该变量，仓内不在 PATH 的本地 CLI 才能裸名启动。
- wait-for 无超时阻塞形态且信号一次性消费：wait 以 1 秒轮询 state
  为准，信号仅作唤醒加速；state 是完成事实的唯一来源。
- send-keys 文本输入可用（ASCII 实证）；AskUserQuestion 为多题打包 +
  统一 Submit，开发者一次门禁确认 2-4 个决策点。
- 滚轮滚动（须 psmux ≥ 3.4.0；2026-12-09 无头客户端实证）：3.3.7 出厂
  mouse on 且无任何 Wheel 键绑定，滚轮被转成方向键注入 pane——经典渲染
  CLI（claude 默认形态）不启用终端鼠标追踪，滚轮落进输入框拨动历史，
  旧版曾以 mouse off 关闭。3.4.0 起 wheel 门控在代码内判定：pane 在主屏
  且应用未启用鼠标协议时滚轮归 psmux——进入 copy-mode 滚动 pane 历史
  （每格 3 行，可回溯上限 history-limit，出厂 2000 行），滚回底部或按 q
  退出；应用在备用屏或自带鼠标协议时滚轮转发给应用。start 显式置
  mouse on（会话选项按会话隔离，主会话与各模块会话逐一设置；同时覆盖
  旧版 manager 遗留的 off）。注意：copy-mode 期间键盘归 copy-mode（输入不进
  CLI 输入框），须先按 q 或滚回底部；此期间 capture-pane 仍读实时屏幕
  （看护判据②不受影响）。键盘路径不变：C-b [ 进入 copy-mode。

Python 形态特有（由早期 bash 单文件版迁移而来）：
- 8.3 短路径经 ctypes GetShortPathNameW 获取（原 cygpath -d）；取不到
  （卷禁 8dot3）或短路径仍含空格时回退原路径（沿用 bash 已知局限）。
- watch 后台自拉起：sys.executable 子进程 CREATE_NO_WINDOW（原 nohup bash）。
- 气泡通知标题/正文经 NT_TITLE/NT_MSG 双环境变量传递（原单变量 BUBBLE_MSG）。
- TUI 面板依赖 msvcrt（真实控制台）：须在 PowerShell / cmd 中运行；mintty
  （Git Bash 默认终端）管道形态不可用——面板模式有 isatty 守卫提示，命令
  子命令不受限（任意终端可跑）。Git Bash 仍需安装（pipe-pane 经 psmux
  服务器继承的 Git Bash 解释）。
- 目录预信任（pretrust_claude_dir）：把编排者 cwd 与各业务仓在
  ~/.claude.json 标记已信任，消除 Claude Code 首跑「文件夹信任」对话框
  阻塞（P4 摩擦点）。
- 面板崩溃兜底：非终态 + 窗口消失时由面板写 failed（与 wait 幂等共存，
  先落终态者生效；dev-stop「先 aborted 后杀窗」保证不被误判）。
- result.md 持久化：dev-done 收到 --result-file 即复制到 .cli-manager/results/
  <派发ID>.md（state RESULT 指向持久化路径），面板 x 清理派发目录时开发摘要
  不丢；复制失败只告警、退回原路径，不阻塞 done。
- 编排者行看护：编排者窗口无 output.log（不挂 pipe-pane、不起 watch 进程），
  面板刷新时顺带抓屏（约 2 秒一次）按判据②识别确认框，连续在屏超驻留阈值
  即显示「等待输入」并气泡一次；面板未运行期间不检测。
- 退出/终止二次确认：开发者 CLI 在 dev-done 后停在交互界面不自行退出，窗口
  会一直留着；q 先弹确认——y 仅退面板（照跑会话数一并显示），x 先按 x 键
  口径清理已结束的 CLI 窗口再退（可清理数一并显示，为 0 不列该选项），编排者
  与运行中窗口任何选项都不动（整体下线走 stop）；d 终止运行中 CLI 须按 y。
"""

import ctypes
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
import unicodedata

if os.name != "nt":
    sys.exit("本脚本仅支持 Windows（命令子命令任意终端；TUI 面板须 PowerShell/cmd）。")

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

# ── 运行时基础 ──────────────────────────────────────────────────────────

MANAGER_ABS = os.path.abspath(__file__).replace("\\", "/")   # D:/ 正斜杠形态
MDIR = os.path.dirname(MANAGER_ABS)


def j(*parts):
    """内部路径拼接：统一 D:/ 正斜杠形态（窗口命令 / pipe-pane / 批处理均
    消费此形态；Windows API 接受正斜杠）。"""
    return "/".join(parts)


# 会话名 = 项目目录名；非 ASCII 时回退（会话/窗口/通道名强制 ASCII）。
# 回退名带项目路径哈希前缀：多个非 ASCII 目录项目并存时不共用固定名互相
# 污染（start 幂等语义要求会话名与项目一一对应）。
_dirname = os.path.basename(MDIR)
if re.fullmatch(r"[A-Za-z0-9_.-]+", _dirname):
    SESSION = _dirname
else:
    SESSION = "cli-manager-" + hashlib.md5(MDIR.encode("utf-8")).hexdigest()[:6]

RUNTIME = j(MDIR, ".cli-manager")
DISPATCH = j(RUNTIME, "dispatch")
RESULTS = j(RUNTIME, "results")      # result.md 持久化位置（按派发ID 命名，清理不删）
PIPESRC = j(RUNTIME, "pipe-receiver.sh")
ORCH_WINDOW = "orchestrator"
TERMINAL_STATUS = ("done", "aborted", "failed")

# 会话归属标记：本脚本建的每个会话都挂此用户选项（值 = 项目目录指纹，
# ASCII）。模块会话名形如 <会话>-<模块ID>，仅凭名字前缀无法与「恰好同名」
# 的其他项目会话区分——带不上本项目标记的 <会话>-… 会话一律不认、不杀
# （标记随会话存亡，无残留）。
OPT_OWNER = "@cli-manager"
OWNER = hashlib.md5(MDIR.encode("utf-8")).hexdigest()[:12]
# list-windows -a 的输出格式：会话|窗口|归属标记值（用户选项须包在 #{} 内才展开）
FMT_TARGETS = "#{session_name}|#{window_name}|#{" + OPT_OWNER + "}"


def _int_env(name, default):
    try:
        return int(os.environ.get(name, "").strip() or default)
    except ValueError:
        return default


WATCH_SILENCE = _int_env("CLI_MANAGER_SILENCE", 180)            # 真静默提醒阈值（秒）
PROMPT_DWELL = _int_env("CLI_MANAGER_PROMPT_DWELL", 15)          # 确认框在屏提醒阈值（秒）

# 原生确认/选择框签名（capture-pane 屏幕扫描）：选中项行「❯ 1.」是权限确认、
# 提问选择、目录信任、计划退出等各类对话框的共同形态，不随 CLI 版本的措辞
# 变化；文案短句作补充。只看屏幕底部 PROMPT_TAIL 行——对话框贴着输入框，
# 转录内容里偶然出现的同句不计。其他 AI CLI 的确认提示未收录签名，此类等待
# 退化为仅真静默判据。
PERM_SIGS = ("Do you want to", "Do you trust", "Would you like")
SELECTOR_RE = re.compile(r"^❯\s*\d+\.")
PROMPT_TAIL = 20


# ── 通用辅助 ────────────────────────────────────────────────────────────

def die(msg):
    print(f"[manager] {msg}", file=sys.stderr)
    sys.exit(1)


def now():
    return int(time.time())


def today():
    return time.strftime("%Y%m%d")


def clock():
    return time.strftime("%H%M%S")


def psmux(*args):
    """跑一条 psmux 命令（面板与命令集的底层通道；无窗口、不阻塞显示）。"""
    try:
        return subprocess.run(
            ["psmux", *args], creationflags=0x08000000, capture_output=True,
            text=True, encoding="utf-8", errors="replace",
        )
    except FileNotFoundError:  # psmux 不在 PATH：等价「目标不存在」，调用方按 rc 自行处置
        return subprocess.CompletedProcess(args, 127, "", "psmux not found")


def winpath_of(p):
    """Windows 路径规范化：统一 D:/ 正斜杠形态。接受 D:\\、D:/、/d/ 三种输入。"""
    m = re.match(r"^/([a-zA-Z])/(.*)$", p)              # MSYS /d/... 形态
    if m:
        p = m.group(1).upper() + ":/" + m.group(2)
    return os.path.abspath(p).replace("\\", "/")


def shortpath_of(path):
    """8.3 短路径：窗口命令是「单字符串无引号」形态，路径含空格会被
    PowerShell 拆参——短路径免疫；取不到短路径（卷禁 8dot3）或短路径仍
    含空格时回退原路径。"""
    p = winpath_of(path)
    try:
        buf = ctypes.create_unicode_buffer(1024)
        n = ctypes.windll.kernel32.GetShortPathNameW(p, buf, 1024)
        if 0 < n < 1024 and " " not in buf.value:
            return buf.value
    except Exception:
        pass
    return p


def bubble(msg, title="CLI Manager"):
    """Windows 气泡通知（无第三方依赖）。标题/正文经环境变量 NT_TITLE/NT_MSG
    传递（Unicode 保真，规避 PowerShell argv 编码问题）。"""
    if os.environ.get("MANAGER_NO_NOTIFY"):
        return
    ps = (
        "Add-Type -AssemblyName System.Windows.Forms;"
        "Add-Type -AssemblyName System.Drawing;"
        "$n=New-Object System.Windows.Forms.NotifyIcon;"
        "$n.Icon=[System.Drawing.SystemIcons]::Information;"
        "$n.Visible=$true;"
        "$n.ShowBalloonTip(5000,$env:NT_TITLE,$env:NT_MSG,'Info');"
        "Start-Sleep -Seconds 6;"
        "$n.Dispose()"
    )
    env = {**os.environ, "NT_TITLE": title, "NT_MSG": msg}
    try:
        subprocess.Popen(
            ["powershell", "-NoProfile", "-Command", ps],
            env=env, creationflags=0x08000000,  # CREATE_NO_WINDOW
        )
    except FileNotFoundError:
        pass


def pretrust_claude_dir(path):
    """把目录在 ~/.claude.json 标记为已信任（正反斜杠两种键名双写）。

    claude 首次进入未信任目录会弹「文件夹信任确认」对话框并一直阻塞——
    窗口会因此停在启动中。派发前预置信任标志即等价于用户点了「信任」。
    tmp + os.replace 原子写；配置读不到时静默跳过（不阻塞主流程）。"""
    cfg_path = os.path.expanduser("~/.claude.json")
    try:
        with open(cfg_path, encoding="utf-8") as f:
            cfg = json.load(f)
    except Exception:
        return False
    projects = cfg.setdefault("projects", {})
    p = winpath_of(path)
    changed = False
    for key in {p, p.replace("/", "\\")}:
        ent = projects.setdefault(key, {})
        for flag in ("hasTrustDialogAccepted", "hasCompletedProjectOnboarding"):
            if not ent.get(flag):
                ent[flag] = True
                changed = True
    if not changed:
        return False
    tmp = cfg_path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)
    os.replace(tmp, cfg_path)
    return True


def write_bootstrap(path, lines):
    """引导批处理（窗口命令统一 "cmd.exe /c <bootstrap.cmd>"）：CRLF；正文
    含非 ASCII（如中文路径）时加 chcp 65001 兜底。中文任务上下文一律走
    prompt.md 文件，批处理正文保持英文短文本。"""
    body = "\n".join(lines)
    out = ["@echo off"]
    if any(ord(c) > 127 for c in body):
        out.append("chcp 65001 >nul")
    out.extend(lines)
    with open(path, "w", encoding="utf-8", newline="") as f:
        f.write("\r\n".join(out) + "\r\n")


def parse_args(argv, spec):
    """按 {'--module': 'module', ...} 解析键值参数；未知参数或缺值报错。"""
    out = {}
    i = 0
    while i < len(argv):
        a = argv[i]
        if a in spec and i + 1 < len(argv):
            out[spec[a]] = argv[i + 1]
            i += 2
        else:
            die(f"未知参数或缺值: {a}")
    return out


def read_new_bytes(path, pos):
    """读取文件自 pos 之后追加的字节（流式 tail；文件截断/轮转时从头重读）。"""
    if not os.path.isfile(path):
        return b"", pos
    size = os.path.getsize(path)
    if size < pos:
        return b"", 0
    if size == pos:
        return b"", pos
    with open(path, "rb") as f:
        f.seek(pos)
        data = f.read()
    return data, pos + len(data)


def dlen(s):
    """显示宽度（东亚全宽/半宽按 2/1 计）——status 表格与面板共用的对齐基础。"""
    return sum(2 if unicodedata.east_asian_width(c) in "FW" else 1 for c in s)


def pad(s, w):
    return s + " " * max(0, w - dlen(s))


def cut(s, w):
    """按显示宽度截断（CJK 不留半字）。"""
    out = []
    for c in s:
        if dlen("".join(out)) + (2 if unicodedata.east_asian_width(c) in "FW" else 1) > w - 1:
            break
        out.append(c)
    return "".join(out) or "?"


# ── 会话与窗口（存活判定唯一事实源 = list-windows -a）────────────────────
#
# 每个 CLI 一个独立会话：主会话 <会话> 只放编排者，模块 CLI 各占会话
# <会话>-<模块ID>（窗口名仍 = 模块ID）。psmux 的「当前窗口」是会话级状态——
# 同一会话挂多个控制台必然同屏，故按会话隔离。升级前派出的模块窗口仍在主
# 会话内（旧结构），各路径按「先模块会话、后主会话」兼容。

def sess_of(module):
    """模块 CLI 的会话名：<会话>-<模块ID>（非 ASCII 字符替换为 -）。"""
    return SESSION + "-" + re.sub(r"[^0-9A-Za-z_.-]", "-", module)


def has_session():
    return psmux("has-session", "-t", SESSION).returncode == 0


def list_targets():
    """本项目的窗口表 {会话名: {窗口名, …}}（会话不存在/无服务返回空表）。
    psmux 3.4.0 每会话一个服务进程，list-windows -a 跨会话枚举；只收主会话
    与带本项目归属标记的 <会话>-… 会话，其他项目的会话不进表。"""
    res = psmux("list-windows", "-a", "-F", FMT_TARGETS)
    out = {}
    if res.returncode != 0:
        return out
    for ln in res.stdout.splitlines():
        parts = ln.rstrip("\r").split("|", 2)
        if len(parts) != 3:
            continue
        sess, win, owner = parts
        if sess == SESSION or (sess.startswith(SESSION + "-") and owner == OWNER):
            out.setdefault(sess, set()).add(win)
    return out


def find_window(targets, win):
    """窗口 win 所在的本项目会话名（模块会话优先，其次主会话内的旧结构
    窗口）；不存在返回空串。"""
    for sess in (sess_of(win), SESSION):
        if win in targets.get(sess, ()):
            return sess
    return ""


def focus_window(sess, win):
    """把会话的当前窗口落到 win。仅主会话内的旧结构窗口需要（attach 不落
    指定窗口）；模块会话单窗口，attach 即达。"""
    if sess == SESSION:
        psmux("select-window", "-t", f"{SESSION}:{win}")


def set_session_ui(sess, status_left):
    """会话级界面选项（会话选项按会话隔离，逐会话设置）：ASCII 状态栏 +
    显式开启鼠标捕获（须 psmux ≥ 3.4.0）——滚轮在 pane 主屏归 psmux，进入
    copy-mode 滚动 pane 历史，不再被转成方向键注入 CLI 输入框；同时覆盖
    旧版 manager 遗留的 off。"""
    psmux("set-option", "-t", sess, "status-left", status_left)
    psmux("set-option", "-t", sess, "status-right", " mgr: status | attach  %H:%M ")
    psmux("set-option", "-t", sess, "status-right-length", "60")
    psmux("set-option", "-t", sess, "mouse", "on")


def session_size():
    """主会话当前窗口尺寸（宽, 高）——模块会话的初始尺寸取此值：无客户端
    接入时 CLI 即按它渲染，接入后随客户端重设。取不到回退 psmux 默认 120x30。"""
    r = psmux("list-windows", "-t", SESSION, "-F", "#{window_width} #{window_height}")
    try:
        w, h = r.stdout.split()[:2]
        return int(w), int(h)
    except (ValueError, IndexError):
        return 120, 30


def prompt_on_screen(text):
    """抓屏文本中是否挂着原生确认/选择框（见 PERM_SIGS / SELECTOR_RE 注释）。"""
    lines = [ln.strip() for ln in text.splitlines()]
    tail = [ln for ln in lines if ln][-PROMPT_TAIL:]
    return (any(SELECTOR_RE.match(ln) for ln in tail)
            or any(sig in ln for ln in tail for sig in PERM_SIGS))


def window_prompt(sess, win):
    """抓屏判断窗口是否挂着原生确认/选择框。窗口不在/捕获失败按无提示
    处理（崩溃判定归 wait 与面板）。"""
    r = psmux("capture-pane", "-t", f"{sess}:{win}", "-p")
    return r.returncode == 0 and prompt_on_screen(r.stdout)


# ── state 读写（key=value；完成事实的唯一来源）──────────────────────────

def state_file(dispatch_id):
    return j(DISPATCH, dispatch_id, "state")


def state_get(dispatch_id, key):
    """读单个键；state 文件缺失或键不存在返回 None。"""
    f = state_file(dispatch_id)
    if not os.path.isfile(f):
        return None
    try:
        with open(f, encoding="utf-8") as fh:
            for line in fh:
                if line.startswith(key + "="):
                    return line[len(key) + 1:].rstrip("\r\n")
    except OSError:
        return None
    return None


def state_set(dispatch_id, **kv):
    """改写键值（存在则替换首个匹配，不存在则追加）；state 文件须已存在。"""
    f = state_file(dispatch_id)
    if not os.path.isfile(f):
        die(f"state 不存在: {dispatch_id}")
    with open(f, encoding="utf-8") as fh:
        lines = fh.read().splitlines()
    for k, v in kv.items():
        for i, ln in enumerate(lines):
            if ln.startswith(k + "="):
                lines[i] = f"{k}={v}"
                break
        else:
            lines.append(f"{k}={v}")
    with open(f, "w", encoding="utf-8", newline="\n") as fh:
        fh.write("\n".join(lines) + "\n")


def read_state_all(dispatch_id):
    """读整个 state 为 dict（面板用）。"""
    st = {}
    f = state_file(dispatch_id)
    if not os.path.isfile(f):
        return st
    try:
        with open(f, encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if "=" in line:
                    k, v = line.split("=", 1)
                    st[k] = v
    except OSError:
        pass
    return st


# ── 命令实现 ────────────────────────────────────────────────────────────

def start_core():
    """start 的幂等核心：确保 psmux 会话 + 编排者窗口 + 状态栏就绪。返回过
    程消息列表（命令行打印与面板 Enter 一键拉起共用）。失败抛 RuntimeError
    （不用 die：面板循环内调用，直接退出会把面板一起带走）。"""
    if not shutil.which("psmux"):
        bubble("未找到 psmux 命令，无法启动 CLI 管理（安装: winget install psmux）")
        raise RuntimeError("未找到 psmux（PATH）。安装: winget install psmux；已安装仍报此错时，重开终端刷新 PATH（安装后旧终端会话不感知）")
    os.makedirs(RUNTIME, exist_ok=True)

    # pipe-pane 接收端：窗口字节流实时追加落盘（静默看护数据源）
    if not os.path.isfile(PIPESRC):
        with open(PIPESRC, "w", encoding="ascii", newline="\n") as f:
            f.write('exec cat >> "$1"\n')

    # orchestrator 引导批处理（两条创建路径共用）+ 目录预信任（消除首跑信任对话框）
    orchboot = j(RUNTIME, "orchestrator-bootstrap.cmd")
    write_bootstrap(orchboot, [
        f'cd /d "{MDIR}"',
        'claude "You are the orchestrator of this project. First Read the file '
        f"'{MDIR}/.claude/agents/orchestrator.md' and follow it strictly. "
        'Then per its recovery flow check for interrupted tasks; if none, greet '
        'the user and wait for requirements. Communicate with the user in Chinese."',
    ])
    pretrust_claude_dir(MDIR)
    orchshort = shortpath_of(orchboot)

    msgs = []
    fresh = False
    if not has_session():
        # new-session 不接受引导命令（实证）——先建会话（自带默认 shell 初始
        # 窗口），再补建编排者窗口，最后销毁默认窗口
        if psmux("new-session", "-d", "-s", SESSION, "-c", MDIR).returncode != 0:
            raise RuntimeError("psmux new-session 失败")
        fresh = True
        msgs.append(f"[manager] 已创建 psmux 会话 {SESSION}")

    # 归属标记（幂等）：主会话按会话名归属，挂标记只为与本脚本的会话模型
    # 一致——本脚本建的会话一律可由 @cli-manager 辨认出处
    psmux("set-option", "-t", SESSION, OPT_OWNER, OWNER)

    # orchestrator 窗口（幂等：已存在不重建——保留进行中的编排会话）
    if ORCH_WINDOW not in list_targets().get(SESSION, ()):
        if psmux("new-window", "-t", SESSION, "-n", ORCH_WINDOW, "-c", MDIR,
                 "-d", "--", f"cmd.exe /c {orchshort}").returncode != 0:
            raise RuntimeError("创建 orchestrator 窗口失败")
        msgs.append("[manager] 已创建编排者窗口（Claude Code，唯一 AI 入口）")

    # 首建路径清理 new-session 自带的默认初始窗口（此刻它必为索引 0；
    # 非首建路径绝不按索引销毁窗口）
    if fresh:
        psmux("kill-window", "-t", f"{SESSION}:0")

    # 状态栏（ASCII，规避编码链路问题）+ 滚轮
    set_session_ui(SESSION, f"[{SESSION}]")

    msgs.append(f"[manager] 会话 {SESSION} 就绪（psmux 托管；关窗/关终端不影响窗口内进程）")
    return msgs


def cmd_start(argv):
    attach = "--no-attach" not in argv
    try:
        msgs = start_core()
    except RuntimeError as e:
        die(str(e))
    for m in msgs:
        print(m)
    if attach:
        psmux("select-window", "-t", f"{SESSION}:{ORCH_WINDOW}")
        # 交互接入：继承本终端（不能用 capture_output / CREATE_NO_WINDOW）
        r = subprocess.run(["psmux", "attach", "-t", SESSION])
        sys.exit(r.returncode)


def cmd_status(argv):
    """全部窗口与派发状态一览。对齐用 pad/cut（CJK 感知显示宽度）——printf
    风格的 %-Ns 对中文任务名会错列（CJK 显示宽 2、计数 1）。"""
    widths = (14, 10, 26, 30, 14, 6)

    def row(*cells):
        return "".join(pad(str(c), w) for c, w in zip(cells, widths))

    wins = list_targets()
    print(row("WINDOW", "MODULE", "TASK", "DISPATCH", "STATUS", "ALIVE") + "SILENCE")
    # 编排者窗口行（无 state 文件：存活看窗口；STATUS 仅在屏幕挂着确认框时提示）
    orch_alive = ORCH_WINDOW in wins.get(SESSION, ())
    print(row(ORCH_WINDOW, "-", "-", "-",
              "waiting-input" if orch_alive and window_prompt(SESSION, ORCH_WINDOW) else "-",
              "yes" if orch_alive else "no") + "-")
    # 各派发行
    if not os.path.isdir(DISPATCH):
        return
    for name in sorted(os.listdir(DISPATCH)):
        d = j(DISPATCH, name)
        if not os.path.isfile(j(d, "state")):
            continue
        st = state_get(name, "STATUS") or "?"
        module = state_get(name, "MODULE") or "?"
        task = state_get(name, "TASK") or "?"
        win = state_get(name, "WINDOW") or "?"
        out = j(d, "output.log")
        silence = f"{now() - int(os.path.getmtime(out))}s" if os.path.isfile(out) else "-"
        print(row(win, module, cut(task, 25), name, st,
                  "yes" if find_window(wins, win) else "no") + silence)


def cmd_attach(argv):
    if not argv:
        die("用法: python manager.py attach <orchestrator|模块ID>")
    target = argv[0]
    sess = find_window(list_targets(), target)
    if not sess:
        die(f"窗口不存在: {target}（python manager.py status 查看；会话未启动先 start）")
    if os.environ.get("TMUX") or os.environ.get("PSMUX"):
        # psmux 客户端内执行：把当前客户端切到目标会话（客户端内再 attach 会
        # 嵌套）；目标在主会话内时先落指定窗口
        focus_window(sess, target)
        psmux("switch-client", "-t", sess)
        print(f"[manager] 已将当前客户端切到会话 {sess}")
        return
    focus_window(sess, target)
    # 交互接入：继承本终端（不能用 capture_output / CREATE_NO_WINDOW）
    r = subprocess.run(["psmux", "attach", "-t", sess])
    sys.exit(r.returncode)


def cmd_dev_start(argv):
    a = parse_args(argv, {
        "--module": "module", "--repo": "repo", "--cmd": "clincmd",
        "--prompt-file": "promptfile", "--task": "task",
    })
    module = a.get("module")
    repo = a.get("repo")
    clincmd = a.get("clincmd")
    promptfile = a.get("promptfile")
    for val, name in ((module, "--module"), (repo, "--repo"),
                      (clincmd, "--cmd"), (promptfile, "--prompt-file")):
        if not val:
            die(f"{name} 必填")
    repo = winpath_of(repo)
    promptfile = winpath_of(promptfile)
    if not shutil.which("psmux"):
        die("未找到 psmux（PATH）")
    if not has_session():
        die("psmux 会话不存在，先: python manager.py start")
    if not os.path.isdir(repo):
        die(f"仓库目录不存在: {repo}")
    if not os.path.isfile(promptfile):
        die(f"提示词文件不存在: {promptfile}")
    # 同模块窗口唯一（并发派发兜底；含升级前派出的主会话内旧结构窗口）
    if find_window(list_targets(), module):
        die(f"模块 {module} 已有开发窗口（单模块单窗口约定）")

    dispatch_id = "dev-{}-{}-{}".format(
        re.sub(r"[^0-9A-Za-z-]", "-", module), today(), clock())
    d = j(DISPATCH, dispatch_id)
    os.makedirs(d, exist_ok=True)
    prompt_md = j(d, "prompt.md")
    shutil.copyfile(promptfile, prompt_md)
    # 编排者写暂存文件时留 <派发ID> 占位（派发ID 由本命令生成），复制后立即
    # 替换为真实值，开发者读到的 prompt.md 即含可执行的 dev-done 命令
    with open(prompt_md, encoding="utf-8") as f:
        text = f.read()
    with open(prompt_md, "w", encoding="utf-8", newline="\n") as f:
        f.write(text.replace("<派发ID>", dispatch_id))

    # 引导批处理：cwd=业务仓 + 派发环境变量 + CLI 启动命令。引导提示短文本
    # （argv 规避转义/长度问题），完整上下文在 prompt.md——任何支持「读文件
    # + 执行任务」的 AI CLI 均可接入。NoDefaultCurrentDirectoryInExePath
    # 清除：见文件头实证备忘——否则仓库目录内、不在 PATH 的 CLI 无法按裸名
    # 启动（cmd 报 9009）。
    pretrust_claude_dir(repo)
    boot = j(d, "bootstrap.cmd")
    write_bootstrap(boot, [
        f'cd /d "{repo}"',
        f"set CLI_MANAGER_DISPATCH={dispatch_id}",
        f"set CLI_MANAGER_DIR={MDIR}",
        'set "NoDefaultCurrentDirectoryInExePath="',
        f'{clincmd} "Read the file \'{prompt_md}\' and follow its instructions '
        f'strictly. Dispatch ID: {dispatch_id}. The instructions are in Chinese; '
        f'work in Chinese."',
    ])

    # 先建窗口后写 state：存活判定以窗口为唯一事实源，state 先行会被判
    # 「窗口未建」假崩溃（端到端实证教训）。
    # 模块 CLI 独占会话 <会话>-<模块ID>，两步建（new-session 不接受引导命令）：
    # 建会话（自带默认 shell 初始窗口）→ 补建模块窗口 → 销毁默认窗口。初始
    # 尺寸取主会话当前窗口。任一步失败即回收本次所建（会话 + 派发目录），
    # 不留半成品。
    msess = sess_of(module)
    w, h = session_size()
    if psmux("new-session", "-d", "-s", msess, "-c", repo,
             "-x", str(w), "-y", str(h)).returncode != 0:
        shutil.rmtree(d, ignore_errors=True)
        die(f"psmux new-session 失败（会话 {msess}；若为残留会话: "
            f"psmux kill-session -t {msess} 后重试）")
    if psmux("set-option", "-t", msess, OPT_OWNER, OWNER).returncode != 0:
        psmux("kill-session", "-t", msess)
        shutil.rmtree(d, ignore_errors=True)
        die(f"psmux set-option 失败（会话 {msess}）")
    if psmux("new-window", "-t", msess, "-n", module, "-c", repo, "-d", "--",
             f"cmd.exe /c {shortpath_of(boot)}").returncode != 0:
        psmux("kill-session", "-t", msess)
        shutil.rmtree(d, ignore_errors=True)
        die("psmux new-window 失败")
    # 清理 new-session 自带的默认初始窗口（会话刚建，它必为索引 0；非新建
    # 路径绝不按索引销毁窗口）
    psmux("kill-window", "-t", f"{msess}:0")
    set_session_ui(msess, f"[{msess}]")
    psmux("pipe-pane", "-t", f"{msess}:{module}",
          f'bash "{PIPESRC}" "{d}/output.log"')

    with open(state_file(dispatch_id), "w", encoding="utf-8", newline="\n") as f:
        f.write(
            "STATUS=running\n"
            f"MODULE={module}\nTASK={a.get('task') or ''}\nWINDOW={module}\n"
            f"DISPATCH={dispatch_id}\nSTARTED={now()}\nALERTED=0\nRESULT=\n")

    # 静默看护（后台子进程，无窗口）
    subprocess.Popen(
        [sys.executable, "-X", "utf8", MANAGER_ABS, "watch", "--dispatch", dispatch_id],
        creationflags=0x08000000,
    )

    print(dispatch_id)


def cmd_dev_done(argv):
    a = parse_args(argv, {"--dispatch": "id", "--result-file": "resultfile"})
    dispatch_id = a.get("id")
    if not dispatch_id:
        die("--dispatch 必填")
    st = state_get(dispatch_id, "STATUS")
    if st is None:
        die(f"派发不存在: {dispatch_id}")
    if st == "done":
        die(f"该派发已完成: {dispatch_id}")
    if st not in ("running", "waiting-input"):
        # waiting-input 是 running 的静默子态，同可完成（静默看护可能恰在完成
        # 瞬间标过，不构成失败）
        die(f"派发已终结（{st}），不能上报完成: {dispatch_id}")
    module = state_get(dispatch_id, "MODULE") or ""
    resultfile = winpath_of(a["resultfile"]) if a.get("resultfile") else ""
    # result.md 持久化：复制到 results/<派发ID>.md，面板 x 清理派发目录时摘要不丢
    # （开发摘要的唯一持久落点）。持久化失败不阻塞 done——开发已完成，摘要缺失
    # 不算失败，退回原路径并告警。
    persisted = ""
    if resultfile:
        if os.path.isfile(resultfile):
            try:
                os.makedirs(RESULTS, exist_ok=True)
                persisted = j(RESULTS, f"{dispatch_id}.md")
                shutil.copyfile(resultfile, persisted)
            except OSError as e:
                print(f"[manager] result.md 持久化失败（{e}），保留原路径",
                      file=sys.stderr)
                persisted = ""
        else:
            print(f"[manager] result-file 不存在: {resultfile}（未持久化摘要）",
                  file=sys.stderr)
    state_set(dispatch_id, STATUS="done", RESULT=persisted or resultfile, ALERTED="0")
    psmux("wait-for", "-S", dispatch_id)
    bubble(f"模块 {module} 任务完成（{dispatch_id}）")
    print(f"[manager] {dispatch_id} -> done")


def cmd_wait(argv):
    a = parse_args(argv, {"--dispatch": "id", "--timeout": "timeout"})
    dispatch_id = a.get("id")
    if not dispatch_id:
        die("--dispatch 必填")
    timeout = 0
    if a.get("timeout"):
        try:
            timeout = int(a["timeout"])
        except ValueError:
            die("--timeout 须为秒数")
    tick = 0
    while True:
        st = state_get(dispatch_id, "STATUS")
        if not st:
            print(f"[manager wait] state 丢失: {dispatch_id}", file=sys.stderr)
            sys.exit(3)
        if st == "done":
            res = state_get(dispatch_id, "RESULT") or j(DISPATCH, dispatch_id, "result.md")
            print(f"[manager wait] {dispatch_id} done；结果摘要: {res}")
            sys.exit(0)
        if st in ("failed", "aborted"):
            note = state_get(dispatch_id, "NOTE") or ""
            print(f"[manager wait] {dispatch_id} {st}：{note}", file=sys.stderr)
            sys.exit(1)
        win = state_get(dispatch_id, "WINDOW")
        if win and not find_window(list_targets(), win):
            # CLI 未写完成状态即退出（窗口随会话一同消亡；实证可靠）：置 failed
            # 并唤醒；退出码=崩溃
            state_set(dispatch_id, STATUS="failed",
                      NOTE="开发窗口消失（CLI 未上报完成即退出）")
            psmux("wait-for", "-S", dispatch_id)
            module = state_get(dispatch_id, "MODULE") or ""
            bubble(f"模块 {module} 的开发 CLI 已退出（未上报完成）")
            print(f"[manager wait] {dispatch_id} 崩溃：开发窗口消失且未上报完成",
                  file=sys.stderr)
            sys.exit(2)
        if timeout > 0 and tick >= timeout:
            print(f"[manager wait] {dispatch_id} 等待超时（{timeout}s）",
                  file=sys.stderr)
            sys.exit(4)
        time.sleep(1)
        tick += 1


def dev_stop_module(module):
    """先落终态再销毁窗口：反序会留毫秒级竞态——等待方轮询到「窗口已亡 +
    未终结」会把用户主动终止误判成崩溃落 failed；先落 aborted，等待方立即
    按 abort 收敛（终态派发不动）。cmd_dev_stop 与面板 d 键共用；销毁失败
    抛 RuntimeError。"""
    msgs = []
    if os.path.isdir(DISPATCH):
        for name in sorted(os.listdir(DISPATCH)):
            d = j(DISPATCH, name)
            if not os.path.isfile(j(d, "state")):
                continue
            if (state_get(name, "WINDOW") or "") != module:
                continue
            st = state_get(name, "STATUS")
            if st in ("running", "waiting-input"):
                state_set(name, STATUS="aborted", NOTE="dev-stop 终止")
                psmux("wait-for", "-S", name)
                bubble(f"模块 {module} 已终止（{name}）")
                msgs.append(f"[manager] {name} -> aborted")
    sess = find_window(list_targets(), module)
    if sess == SESSION:
        # 升级前派出的旧结构窗口（在主会话内）：只杀窗口，主会话保留
        ok = psmux("kill-window", "-t", f"{SESSION}:{module}").returncode == 0
        what = "开发窗口（主会话内的旧结构，主会话保留）"
    elif sess:
        ok = psmux("kill-session", "-t", sess).returncode == 0
        what = "CLI 会话"
    else:
        raise RuntimeError(f"模块 {module} 的 CLI 会话不存在"
                           f"（python manager.py status 查看）")
    if not ok:
        raise RuntimeError(f"销毁模块 {module} 失败（会话 {sess}；"
                           f"python manager.py status 查看）")
    msgs.append(f"[manager] 模块 {module} 的{what}已销毁")
    return msgs


def cmd_dev_stop(argv):
    a = parse_args(argv, {"--module": "module"})
    module = a.get("module")
    if not module:
        die("--module 必填")
    try:
        for m in dev_stop_module(module):
            print(m)
    except RuntimeError as e:
        die(str(e))


def cmd_stop(argv):
    # 只动本项目带归属标记的会话（主会话 + 各模块会话），逐个 kill-session；
    # kill-server 是整个命名空间、会连带其他项目，本脚本不用。主会话可能已
    # 随编排者退出而消亡（模块会话各自独立存活）——此时只剩模块会话可停
    names = sorted(list_targets())
    if not names:
        die("psmux 会话不存在")
    mods = [s for s in names if s != SESSION]
    if SESSION in names:
        print(f"[manager] 将销毁 psmux 会话 {SESSION}（编排者窗口与 CLI 进程）")
    for s in mods:
        print(f"[manager] 连带销毁模块 CLI 会话 {s}")
    reply = input("确认？输入 y 执行: ")
    if reply != "y":
        print("[manager] 已取消")
        return
    failed = [s for s in names if psmux("kill-session", "-t", s).returncode != 0]
    for s in names:
        print(f"[manager] 会话 {s} " + ("销毁失败（可能已不存在）" if s in failed
                                       else "已销毁"))
    if failed:
        sys.exit(1)


def _perm_prompt_on_screen(dispatch_id):
    """开发者 CLI 窗口屏幕上是否挂着原生确认/选择框（见 PERM_SIGS 注释）。
    取屏幕实况而非字节流历史：提示的字节是间歇重绘、可能早已滚出流尾部，
    而屏幕仍显示——capture-pane 是当前显示内容的唯一地面真相。窗口不在/
    捕获失败按无提示处理（崩溃判定归 wait 与面板）。"""
    win = state_get(dispatch_id, "WINDOW")
    if not win:
        return False
    return window_prompt(sess_of(win), win) or window_prompt(SESSION, win)


def cmd_watch(argv):
    a = parse_args(argv, {"--dispatch": "id", "--silence": "silence"})
    dispatch_id = a.get("id")
    if not dispatch_id:
        die("--dispatch 必填")
    silence = WATCH_SILENCE
    if a.get("silence"):
        try:
            silence = int(a["silence"])
        except ValueError:
            die("--silence 须为秒数")
    out = j(DISPATCH, dispatch_id, "output.log")
    last = None
    perm_since = None     # 确认框首次在场时刻
    perm_alerted = False  # 单次停滞只告警一次；确认框离场后重新武装
    while True:
        st = state_get(dispatch_id, "STATUS")
        if not st or st in TERMINAL_STATUS:
            sys.exit(0)
        if os.path.isfile(out):
            if _perm_prompt_on_screen(dispatch_id):
                # 原生确认/选择框在屏等待：spinner 使日志持续更新、真静默
                # 判据对这类等待永不触发，改以确认框在屏持续时长为判据
                # （阈值远短于真静默）
                if perm_since is None:
                    perm_since = now()
                elif (not perm_alerted and st == "running"
                      and now() - perm_since >= PROMPT_DWELL):
                    state_set(dispatch_id, STATUS="waiting-input", ALERTED="1")
                    module = state_get(dispatch_id, "MODULE") or ""
                    bubble(f"模块 {module} 的 CLI 在等待你的批复已超 {PROMPT_DWELL}s"
                           f"（切换: python manager.py attach {module} 批复后自动恢复）")
                    perm_alerted = True
            else:
                perm_since = None
                perm_alerted = False
                mtime = int(os.path.getmtime(out))
                if mtime != last:
                    # 输出流恢复活动：自动消警
                    if st == "waiting-input":
                        state_set(dispatch_id, STATUS="running", ALERTED="0")
                    last = mtime
                elif st == "running" and now() - mtime >= silence:
                    state_set(dispatch_id, STATUS="waiting-input", ALERTED="1")
                    module = state_get(dispatch_id, "MODULE") or ""
                    bubble(f"模块 {module} 已静默 {silence}s，可能在等待你的输入"
                           f"（切换: python manager.py attach {module}）")
                    last = mtime
        time.sleep(5)


def pause_close():
    """view 常由面板 Enter 从新控制台窗口拉起：直接退出窗口会瞬间关闭
    （一闪而过，日志与报错都读不到）。停下来等回车；EOF/Ctrl+C 视为关窗。"""
    try:
        input("\n[manager view] 按回车关闭本窗口…")
    except (EOFError, KeyboardInterrupt):
        pass


def cmd_view(argv):
    """只读日志流查看：0.3s 轮询 output.log 增量打印 + 状态迁移提示；进入
    终态时打印 result.md 并停留等回车（面板拉起的新窗口不闪退）。无输入
    通道——真实 CLI 的交互输入走 attach。"""
    dispatch_id = argv[0] if argv else ""
    if not dispatch_id:
        die("用法: python manager.py view <派发ID>")
    d = j(DISPATCH, dispatch_id)
    if not os.path.isdir(d):
        die(f"派发不存在: {dispatch_id}")
    out = j(d, "output.log")
    result = state_get(dispatch_id, "RESULT") or j(d, "result.md")
    pos = 0
    last_status = state_get(dispatch_id, "STATUS")
    print(f"[manager view] 派发 {dispatch_id}"
          + (f"（状态: {last_status}）" if last_status else "（state 不存在）"))
    try:
        while True:
            data, pos = read_new_bytes(out, pos)
            if data:
                sys.stdout.write(data.decode("utf-8", errors="replace"))
                sys.stdout.flush()
            st = state_get(dispatch_id, "STATUS")
            if st != last_status:
                if st:
                    print(f"\n[manager view] 状态: {last_status or '-'} -> {st}")
                last_status = st
            if st in TERMINAL_STATUS:
                print(f"\n[manager view] 已终结（{st}）。")
                if os.path.isfile(result):
                    print("── result.md ──")
                    with open(result, encoding="utf-8", errors="replace") as f:
                        print(f.read())
                else:
                    print("（result.md 不存在）")
                pause_close()
                sys.exit(0)
            if st is None:
                print("\n[manager view] state 丢失，退出。", file=sys.stderr)
                pause_close()
                sys.exit(3)
            time.sleep(0.3)
    except KeyboardInterrupt:
        print("\n[manager view] 已退出查看。")
        sys.exit(0)
    except Exception:
        import traceback
        print(traceback.format_exc())
        pause_close()
        sys.exit(1)


# ── TUI 面板（无参数启动）────────────────────────────────────────────

STATUS_TEXT = {
    "running": ("运行中", 32),
    "waiting-input": ("等待输入", 33),
    "done": ("已完成", 36),
    "aborted": ("已终止", 90),
    "failed": ("失败", 31),
}


def enable_vt():
    kernel32 = ctypes.windll.kernel32
    h = kernel32.GetStdHandle(-11)
    mode = ctypes.c_uint32()
    kernel32.GetConsoleMode(h, ctypes.byref(mode))
    kernel32.SetConsoleMode(h, mode.value | 0x4)   # ENABLE_VIRTUAL_TERMINAL_PROCESSING


_ORCH_SCAN = {"at": 0.0, "since": 0, "alerted": False}


def orchestrator_waiting(alive):
    """编排者窗口是否停在其原生确认/选择框上（编排者无 output.log、无 watch
    进程，看护由面板承担：刷新时顺带抓屏，限频约 2 秒一次）。对话框连续在屏
    超驻留阈值即成立，并气泡一次（对话框离场后重新武装）。面板未运行期间
    不检测。"""
    if not alive:
        _ORCH_SCAN.update(since=0, alerted=False)
        return False
    t = time.time()
    if t - _ORCH_SCAN["at"] < 2:
        return bool(_ORCH_SCAN["since"]) and t - _ORCH_SCAN["since"] >= PROMPT_DWELL
    _ORCH_SCAN["at"] = t
    if window_prompt(SESSION, ORCH_WINDOW):
        if not _ORCH_SCAN["since"]:
            _ORCH_SCAN["since"] = int(t)
        elif not _ORCH_SCAN["alerted"] and t - _ORCH_SCAN["since"] >= PROMPT_DWELL:
            _ORCH_SCAN["alerted"] = True
            bubble("编排者在等待你的批复（Enter 接入编排者窗口答复）")
    else:
        _ORCH_SCAN.update(since=0, alerted=False)
    return bool(_ORCH_SCAN["since"]) and t - _ORCH_SCAN["since"] >= PROMPT_DWELL


def gather_rows():
    """面板数据：编排者行 + 全部派发行（按 STARTED 排序，含历史终态——与
    status 命令一致）。

    崩溃兜底（与 wait 幂等共存）：非终态 + 窗口从 list-windows 消失 → 面板
    写 STATUS=failed（附 NOTE）+ 气泡。双方都先查终态，先落终态者生效；
    dev-stop「先 aborted 后销毁」的顺序保证用户主动终止不被误判。"""
    targets = list_targets()
    orch_alive = ORCH_WINDOW in targets.get(SESSION, ())
    rows = [{
        "kind": "orchestrator", "sid": ORCH_WINDOW, "name": ORCH_WINDOW,
        "alive": orch_alive, "waiting": orchestrator_waiting(orch_alive),
        "st": {}, "silence": -1, "started": "0", "note": "",
    }]
    if os.path.isdir(DISPATCH):
        for name in os.listdir(DISPATCH):
            d = j(DISPATCH, name)
            if not os.path.isfile(j(d, "state")):
                continue
            st = read_state_all(name)
            if not st:
                continue
            win = st.get("WINDOW", "")
            sess = find_window(targets, win)
            alive = bool(sess)
            note = st.get("NOTE", "")
            if st.get("STATUS") in ("running", "waiting-input") and win and not sess:
                # CLI 未上报完成即退出（窗口随会话消亡）：兜底落 failed
                # （wait 不在跑时由面板承担）
                state_set(name, STATUS="failed",
                          NOTE="开发窗口消失（CLI 未上报完成即退出）")
                st = read_state_all(name)
                alive = False
                module = st.get("MODULE", "")
                bubble(f"模块 {module} 的开发 CLI 已退出（未上报完成）")
            out = j(d, "output.log")
            silence = int(time.time() - os.path.getmtime(out)) if os.path.isfile(out) else -1
            rows.append({
                "kind": "dispatch", "sid": name, "sdir": d, "st": st,
                "module": st.get("MODULE", "?"), "task": st.get("TASK", "") or "-",
                "status": st.get("STATUS", "?"), "alive": alive, "sess": sess,
                "silence": silence, "note": note, "started": st.get("STARTED", "0"),
            })
    rows.sort(key=lambda r: (r.get("started", "0"), r.get("sid", "")))
    return rows


def row_hint(r):
    """选中行的上下文提示行。"""
    if r["kind"] == "orchestrator":
        if r.get("waiting"):
            return "▶ 编排者正在等待你的批复 → Enter 接入编排者窗口答复"
        if r["alive"]:
            return "▶ 编排者窗口运行中 → Enter 接入（Claude Code，唯一 AI 入口；关窗任务继续）"
        return "▶ 编排者窗口未运行 → Enter 拉起并接入（幂等，保留既有会话）"
    status = r["status"]
    if status in TERMINAL_STATUS:
        return f"▶ 已结束（{status}）→ Enter 打开日志流查看窗口（终态含 result.md）"
    if not r["alive"]:
        return "▶ 窗口已消失且未上报完成（已标 failed）→ Enter 查看日志；重派请回编排者"
    if status == "waiting-input":
        return "▶ 正在等待你的批复 → Enter 接入窗口直接答复"
    return "▶ 开发中 → Enter 接入 psmux 原生窗口（关闭窗口任务继续）"


def build_frame(rows, sel, flash, confirm=None):
    """一帧面板。confirm 为二次确认态：'quit'（退出确认，含照跑/可清理计数）
    或 ('stop', 模块ID)（d 终止确认）；渲染在闪示行之下、运行时目录之上。"""
    width = shutil.get_terminal_size((100, 30)).columns
    L = []
    L.append("═" * width)
    L.append(f"  CLI 会话管理面板 · {SESSION}（派发由编排者负责，面板为监控/运维台）")
    L.append("  ↑/↓ 选择  Enter=接入运行中窗口/查看已结束日志  d=终止选中(确认)  x=清理已结束  q=退出(确认)")
    L.append("─" * width)
    header = (pad("  目标", 34) + pad("模块", 12) + pad("任务", 16)
              + pad("状态", 12) + pad("窗口", 10) + "静默")
    L.append("\x1b[1m" + header + "\x1b[0m")

    if not any(r["kind"] == "dispatch" for r in rows):
        L.append("  （暂无派发记录：派发由编排者在会话内执行 python manager.py dev-start）")
    for i, r in enumerate(rows):
        sel_mark = "▶ " if i == sel else "  "
        if r["kind"] == "orchestrator":
            if not r["alive"]:
                text, color = "未运行", 90
            elif r.get("waiting"):
                text, color = STATUS_TEXT["waiting-input"]
            else:
                text, color = "运行中", 32
            row = pad(sel_mark + r["name"], 34) + pad("-", 12) + pad("-", 16)
        else:
            text, color = STATUS_TEXT.get(r["status"], (r["status"], 90))
            silence = "—" if r["silence"] < 0 else f"{r['silence']}s"
            row = (pad(sel_mark + r["sid"], 34)
                   + pad(cut(r["module"], 11), 12)
                   + pad(cut(r["task"], 15), 16))
        # 状态列按「先定宽、再上色」渲染：颜色转义序列不参与宽度计算
        # （否则 pad 按含转义的长度补空格，高亮条会短一截；窄终端下 cut
        # 还会把转义序列拦腰截断，整行花屏）
        s0 = len(row)
        row += pad(text, 12)
        s1 = len(row)
        row += pad("存活" if r["alive"] else "已退出", 10)
        row += "—" if r["kind"] == "orchestrator" else silence
        if i == sel:
            # 整行反显；状态列以 反显+颜色 叠加（SGR 组合，避免嵌套 \x1b[0m 互相清除）
            row = cut(pad(row, width - 1), width)
            row = ("\x1b[7m" + row[:s0] + f"\x1b[7;{color}m" + row[s0:s1]
                   + "\x1b[7m" + row[s1:] + "\x1b[0m")
        else:
            row = cut(row, width)
            row = row[:s0] + f"\x1b[{color}m" + row[s0:s1] + "\x1b[0m" + row[s1:]
        L.append(row)
    L.append("─" * width)

    if rows:
        r = rows[sel]
        L.append(cut("  " + row_hint(r), width))
        if r["kind"] == "dispatch" and r.get("note"):
            L.append(cut(f"  备注: {r['note']}", width))
    if flash:
        L.append(cut(f"  {flash}", width))
    if confirm == "quit":
        keep, stale = quit_summary(rows)
        L.append("─" * width)
        L.append(cut("  确认退出面板？", width))
        opts = (f"  y=退出（{keep} 个会话照跑）" if keep else "  y=退出（无运行中会话）")
        if stale:
            opts += f"   x=清理 {stale} 个已结束的 CLI 窗口后退出"
        opts += "   Esc=取消"
        L.append("\x1b[7m" + cut(opts, width - 1) + "\x1b[0m")
    elif confirm and confirm[0] == "stop":
        L.append("─" * width)
        L.append(cut(f"  确认终止模块 {confirm[1]} 的 CLI 会话？"
                     f"（运行中的开发者 CLI 会被销毁，state 置 aborted）", width))
        L.append("\x1b[7m" + cut("  y=终止   Esc=取消", width - 1) + "\x1b[0m")
    L.append(cut(f"  运行时目录: {RUNTIME}", width))
    L.append("═" * width)
    # 每行先整行擦除再写：帧内各行只是覆盖，末尾 \x1b[0J 只清帧以下——某行
    # 变短时（如提示行由「运行中 → …」切到「正在等待你的批复 → …」）旧行的
    # 尾巴会留在屏上
    return "\x1b[H" + "\n".join("\x1b[2K" + ln for ln in L) + "\x1b[0J"


def enter_session(r):
    """Enter 双分支：非终态且窗口存活 → 新控制台窗口 attach 到该 CLI 自己的
    会话（打开的就是 CLI 的原生界面）；终态/窗口已亡 → 新控制台窗口跑 view
    查看日志流。编排者行未运行 → start_core 幂等拉起后接入（面板是运维台，
    start 是零决策幂等命令，一键恢复）。start 标题须含空格（否则被当作待
    执行文件名，实证）。"""
    sid = r["sid"]
    if r["kind"] == "orchestrator":
        relaunched = False
        if not r["alive"]:
            try:
                start_core()
                relaunched = True
            except RuntimeError as e:
                return f"编排者拉起失败: {e}"
        psmux("select-window", "-t", f"{SESSION}:{ORCH_WINDOW}")
        subprocess.Popen(
            ["cmd", "/c", "start", f"CLI会话 {ORCH_WINDOW}",
             "psmux", "attach", "-t", SESSION],
            creationflags=0x08000000,
        )
        return ("已拉起编排者并接入新窗口（编排者将执行冷启动恢复）" if relaunched
                else "已接入编排者窗口（claude 自己的界面；关闭窗口任务继续）")
    win = r["st"].get("WINDOW", "")
    sess = find_window(list_targets(), win)
    if r["status"] not in TERMINAL_STATUS and sess:
        focus_window(sess, win)
        subprocess.Popen(
            ["cmd", "/c", "start", f"CLI会话 {sid}",
             "psmux", "attach", "-t", sess],
            creationflags=0x08000000,
        )
        return "已接入 psmux 原生窗口（CLI 自己的界面；关闭窗口任务继续）"
    # 窗口已不在（kill/崩溃）：回退日志流查看窗口
    subprocess.Popen(
        ["cmd", "/c", "start", f"CLI会话 {sid}",
         sys.executable, "-X", "utf8", MANAGER_ABS, "view", sid],
        creationflags=0x08000000,
    )
    return "已打开日志流查看窗口（view，只读；交互输入走 attach）"


def purge_terminal(rows):
    """清理已结束派发：删派发目录（result.md 已在 dev-done 时持久化到 results/，
    不受影响），并回收其仍残留的 CLI 会话（dev-done 后 CLI 窗口不自动消失，只删
    记录会让它成孤儿）。窗口按模块 ID 归属——同模块若还有未结束的派发，残留会话
    归它占用（旧记录与它同名），只删记录、绝不动该会话；编排者行不动。"""
    live = {r["st"].get("WINDOW", "") for r in rows
            if r["kind"] == "dispatch" and r["status"] not in TERMINAL_STATUS}
    targets = list_targets()
    n = 0
    for r in rows:
        if r["kind"] != "dispatch" or r["status"] not in TERMINAL_STATUS:
            continue
        win = r["st"].get("WINDOW", "")
        sess = find_window(targets, win) if win and win not in live else ""
        if sess == SESSION:
            # 升级前派出的旧结构窗口（在主会话内）：只杀窗口，主会话保留
            psmux("kill-window", "-t", f"{SESSION}:{win}")
        elif sess:
            psmux("kill-session", "-t", sess)
            targets.pop(sess, None)
        shutil.rmtree(r["sdir"], ignore_errors=True)
        n += 1
    return f"已清理 {n} 条已结束派发记录" if n else "没有可清理的已结束派发"


def quit_summary(rows):
    """退出确认的计数（口径同 purge_terminal）：keep = 退出后照跑的会话数
    （编排者窗口存活 + 非终态且窗口存活的派发）；stale = 可顺带回收的已结束
    CLI 窗口数（终态、窗口仍在、且未被同模块运行中派发占用；按窗口去重）。"""
    live = {r["st"].get("WINDOW", "") for r in rows
            if r["kind"] == "dispatch" and r["status"] not in TERMINAL_STATUS}
    keep = sum(1 for r in rows if r["kind"] == "orchestrator" and r["alive"])
    keep += sum(1 for r in rows if r["kind"] == "dispatch"
                and r["status"] not in TERMINAL_STATUS and r["alive"])
    stale = {r["st"].get("WINDOW", "") for r in rows
             if r["kind"] == "dispatch" and r["status"] in TERMINAL_STATUS
             and r["alive"] and r["st"].get("WINDOW", "")
             and r["st"].get("WINDOW", "") not in live}
    return keep, len(stale)


def tui(selftest_secs=None):
    """TUI 面板主循环：0.5s 整帧重绘；↑/↓ 选择、Enter 接入/查看、d 终止（y 确认）、
    x 清理、q 退出（二次确认：y 仅退面板、真实会话照跑——psmux 语义；x 顺带
    清理已结束的 CLI 窗口再退；编排者与运行中窗口任何选项都不动）。"""
    if selftest_secs is not None:
        os.environ["MANAGER_NO_NOTIFY"] = "1"
    elif not sys.stdout.isatty():
        # msvcrt 仅真实控制台可用：mintty（Git Bash 默认终端）是管道形态
        sys.exit("TUI 面板须在 PowerShell / cmd 控制台运行（mintty 不支持 "
                 "msvcrt 按键）；命令子命令不受限，可继续 python manager.py <命令>。")
    enable_vt()
    print("\x1b[2J\x1b[?25l", end="", flush=True)
    sel = 0
    flash = None
    flash_until = 0.0
    confirm = None        # 二次确认态：'quit'（q）或 ('stop', 模块ID)（d）；None = 无
    exit_note = ""        # 退出时顺带清理的结果，退出提示里一并打印
    deadline = time.time() + selftest_secs if selftest_secs else None
    import msvcrt

    try:
        while True:
            rows = gather_rows()
            sel = max(0, min(sel, len(rows) - 1)) if rows else 0
            print(build_frame(rows, sel, flash if time.time() < flash_until else None,
                              confirm), flush=True)

            t0 = time.time()
            while time.time() - t0 < 0.5:
                if deadline and time.time() > deadline:
                    raise KeyboardInterrupt
                if selftest_secs is not None:
                    time.sleep(0.05)
                    continue
                if msvcrt.kbhit():
                    ch = msvcrt.getwch()
                    if ch in ("\x00", "\xe0"):
                        ch2 = msvcrt.getwch()
                        if confirm:
                            confirm = None
                            break
                        if ch2 == "H":
                            sel = max(0, sel - 1)
                        elif ch2 == "P":
                            sel = sel + 1
                    elif confirm:
                        # 二次确认态：只认提示行列出的键，其余（含 Esc、方向键）一律取消
                        if confirm == "quit":
                            if ch in ("y", "Y"):
                                raise KeyboardInterrupt
                            if ch in ("x", "X"):
                                exit_note = purge_terminal(rows)
                                raise KeyboardInterrupt
                        elif ch in ("y", "Y"):
                            module = confirm[1]
                            try:
                                dev_stop_module(module)
                                flash = f"已终止模块 {module}"
                            except RuntimeError as e:
                                flash = str(e)
                            flash_until = time.time() + 4
                        confirm = None
                        break
                    elif ch == "\r":
                        if rows:
                            flash = enter_session(rows[sel])
                            flash_until = time.time() + 4
                    elif ch in ("d", "D"):
                        if rows:
                            r = rows[sel]
                            if r["kind"] != "dispatch":
                                flash = "编排者窗口不能用 d 终止（整体下线: python manager.py stop）"
                                flash_until = time.time() + 4
                            elif r["status"] in TERMINAL_STATUS:
                                flash = "该派发已结束（x 可清理记录）"
                                flash_until = time.time() + 4
                            else:
                                confirm = ("stop", r["st"].get("MODULE", ""))
                                break
                    elif ch in ("x", "X"):
                        flash = purge_terminal(rows)
                        flash_until = time.time() + 4
                    elif ch in ("q", "Q"):
                        confirm = "quit"
                        break
    except KeyboardInterrupt:
        pass
    finally:
        # 退出面板：会话与窗口在 psmux 后台继续运行（psmux 语义）
        print("\x1b[?25h\x1b[0m\x1b[2J\x1b[H", end="")
        if exit_note:
            print(exit_note)
        print(f"已退出管理面板（会话与窗口在 psmux 后台继续运行，重开面板: "
              f"python manager.py）。运行时目录: {RUNTIME}")


# ── 入口 ────────────────────────────────────────────────────────────────

USAGE = """用法: python manager.py <命令> [参数]（无参数 = TUI 面板，PowerShell/cmd 运行）

  start [--no-attach]     启动/接入：确保主会话与编排者窗口就绪，
                          最后 attach 当前终端到主会话（--no-attach 仅就绪不接入）
  status                  全部窗口与派发状态一览（状态/存活/静默时长）
  attach <目标>           接入 orchestrator 或模块 CLI 的会话（各 CLI 独立会话；
                          在 psmux 客户端内执行 = 把当前客户端切过去）
  view <派发ID>           只读查看某派发输出日志流（终态后打印 result.md，停留等回车再关窗）
  dev-start --module <id> --repo <绝对路径> --cmd "<CLI启动命令>"
           --prompt-file <绝对路径> --task <任务编号>
                          派发开发者 CLI（独占会话 <会话>-<模块ID>；输出派发ID）
  dev-done --dispatch <派发ID> [--result-file <绝对路径>]
                          开发者 CLI 上报完成
  wait --dispatch <派发ID> [--timeout <秒>]
                          阻塞等待某派发终结；退出码 0=done 1=failed/aborted
                          2=崩溃(窗口消失未上报) 3=state丢失 4=超时
  dev-stop --module <id>  销毁某模块的 CLI 会话（state 置 aborted）
  stop                    销毁本项目的全部 psmux 会话（确认后）
  watch --dispatch <派发ID> [--silence <秒>]
                          看护（dev-start 自动后台拉起）：原生确认框在屏超
                          驻留阈值、或真静默超 --silence → 提醒并置等待输入
  --selftest <秒>         面板无头渲染冒烟（不读键，到时自动退）

面板按键: ↑/↓ 选择  Enter=接入运行中窗口/查看已结束日志  d=终止选中（y 确认）
          x=清理已结束  q=退出（二次确认：y 退面板不影响会话 / x 清理已结束
          的 CLI 窗口后退 / 其他键取消）
环境变量: CLI_MANAGER_SILENCE=<秒> 真静默提醒阈值（默认 180）
          CLI_MANAGER_PROMPT_DWELL=<秒> 确认框在屏提醒阈值（默认 15）"""


def main():
    argv = sys.argv[1:]
    if not argv:
        tui()
    elif argv[0] == "--selftest":
        secs = 10
        if len(argv) > 1:
            try:
                secs = int(argv[1])
            except ValueError:
                pass
        tui(secs)
    elif argv[0] in ("-h", "--help", "help"):
        print(USAGE)
    else:
        table = {
            "start": cmd_start, "status": cmd_status, "attach": cmd_attach,
            "view": cmd_view, "dev-start": cmd_dev_start, "dev-done": cmd_dev_done,
            "wait": cmd_wait, "dev-stop": cmd_dev_stop, "stop": cmd_stop,
            "watch": cmd_watch,
        }
        fn = table.get(argv[0])
        if fn is None:
            print(USAGE, file=sys.stderr)
            die(f"未知命令: {argv[0]}")
        fn(argv[1:])


if __name__ == "__main__":
    main()
