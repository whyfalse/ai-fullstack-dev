# -*- coding: utf-8 -*-
"""CLI 会话管理面板 + manager 命令集（实施方案第 4 节 Manager CLI 的纯 PowerShell/cmd 形态）。

    python manager.py                                        TUI 状态面板（默认，PowerShell/cmd 均可）
    python manager.py dev-start --module <m> --task <t> [--sim]   新开会话（默认真实 Claude Code，--sim 用模拟 worker）
    python manager.py update <会话> --status running|waiting-input [--note ...]   会话内 CLI 上报状态
    python manager.py dev-done <会话> --result-file <f>           会话内 CLI 完成汇报
    python manager.py dev-stop <会话>                              终止会话
    python manager.py --selftest <秒>                              无头冒烟（自动开 2 个模拟会话）

<会话> = 会话目录绝对路径或派发ID。真实会话由 psmux 托管：claude 交互进程运行在
psmux 会话 cli-manager 的独立窗口里（-d 创建、无可见窗口，psmux server 持有）——
关闭接入窗口、退出本面板都不影响会话（原生 psmux 语义）。面板 Enter 接入
（select-window + psmux attach），打开的就是 claude 自己的原生界面。
完整生命周期：派发 → update running → 原生提问（update waiting-input）→
用户在接入窗口答复 → update running → 写 result.md → dev-done → done。
"""
import ctypes
import json
import os
import shutil
import subprocess
import sys
import time
import unicodedata

if os.name != "nt":
    sys.exit("本 demo 仅支持 Windows（PowerShell / cmd）。")

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import common

MODULES = ["frontend", "backend"]
DEMO_TASK = "真实Claude验证"

STATUS_TEXT = {
    "starting": ("启动中", 33),
    "running": ("运行中", 32),
    "waiting-input": ("等待输入", 33),
    "done": ("已完成", 36),
    "aborted": ("已终止", 90),
    "failed": ("失败", 31),
}
CRASHED = ("异常退出", 31)

HERE = os.path.dirname(os.path.abspath(__file__))
MANAGER_ABS = os.path.abspath(__file__).replace("\\", "/")
WORKER = os.path.join(HERE, "worker.py")
ATTACH = os.path.join(HERE, "attach.py")
PIPER = os.path.join(HERE, "pipe-receiver.sh")
PSMUX_SESSION = "cli-manager"  # 本 demo 的项目级 psmux 会话，所有派发窗口住在这里


def psmux(*args):
    """跑一条 psmux 命令（面板与命令集的底层通道）。"""
    try:
        return subprocess.run(
            ["psmux", *args], creationflags=0x08000000, capture_output=True,
            text=True, encoding="utf-8", errors="replace",
        )
    except FileNotFoundError:  # psmux 不在 PATH：等价「目标不存在」，调用方按 rc 自行处置
        return subprocess.CompletedProcess(args, 127, "", "psmux not found")


def ensure_psmux_session():
    """幂等确保 psmux server 与本项目会话存在（实施方案 manager start 的核心语义）。"""
    if psmux("has-session", "-t", PSMUX_SESSION).returncode != 0:
        psmux("new-session", "-d", "-s", PSMUX_SESSION, "-c", tof(HERE))

REAL_PROMPT = """# 派发提示（真实 Claude Code 验证 demo）

你是模块 {module} 的开发者 CLI（真实 Claude Code 会话），由 CLI 会话管理面板派发运行。
当前目录就是你的工作目录，全部操作只在当前目录内进行。请严格按顺序执行以下四步，不要跳步、不要做额外的事：

1.【状态上报】执行 Bash（原样复制整行）：
   python "{manager}" update "{sdir}" --status running --note "已读取派发提示，开始执行"

2.【任务】在当前目录创建两个文件：
   - demo.txt：内容一行：hello from claude code
   - report.md：三行中文简报（做了什么 / 结论 / 建议下一步）

3.【原生确认】以普通文字向用户提问并等待答复（不要使用 AskUserQuestion 工具，不要自行假设答复）：
   提问内容："demo 产物已创建，请回复任意内容确认继续。"
   提问前先执行：python "{manager}" update "{sdir}" --status waiting-input --note "等待用户确认"
   收到用户答复后执行：python "{manager}" update "{sdir}" --status running --note "已获确认，收尾中"

4.【完成汇报（必做）】
   a. 在当前目录创建 result.md，内容包含五节：完成了什么 / 修改了哪些文件 / 结论 / 需人工验证项 / 建议下一步
   b. 执行：python "{manager}" dev-done "{sdir}" --result-file "{workspace}/result.md"
   c. 向用户简短告别后结束本轮回复。

说明：update / dev-done 是管理面板的状态通道命令，执行后立即继续下一步，不要等待其输出。
若某条命令无法执行，直接向用户说明并等待，不要跳过状态上报。
"""

SIM_PROMPT = """[派遣模式·模拟] 你是模块 {module} 的开发者 CLI（worker.py 模拟），由管理面板派发。
本次任务: {task}
完成时: 写 result.md 并置 state=done（由 worker 自动执行）。
"""


def tof(path):
    return os.path.abspath(path).replace("\\", "/")


def pretrust_claude_dir(path):
    """把目录在 ~/.claude.json 标记为已信任。

    claude 首次进入未信任目录会弹「文件夹信任确认」对话框并一直阻塞（连 REPL
    都进不去、不产生任何会话记录）——真实会话窗口会因此永远停在"启动中"。
    派发前预置信任标志即等价于用户点了「信任」。"""
    cfg_path = os.path.expanduser("~/.claude.json")
    try:
        with open(cfg_path, encoding="utf-8") as f:
            cfg = json.load(f)
    except Exception:
        return False
    projects = cfg.setdefault("projects", {})
    changed = False
    for key in {path, path.replace("\\", "/")}:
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


# ───────────────────────── 命令实现 ─────────────────────────

def dev_start(module, task, sim=False, gate_delay=6):
    common.ensure_dirs()
    sid, sdir = common.new_session_dir(module)
    if sim:
        workspace = sdir
        with open(os.path.join(sdir, "prompt.md"), "w", encoding="utf-8") as f:
            f.write(SIM_PROMPT.format(module=module, task=task))
        common.write_state(
            sdir,
            STATUS="starting",
            MODE="sim",
            MODULE=module,
            TASK=task,
            GATE_DELAY=str(gate_delay),
            STARTED=str(int(time.time())),
        )
        subprocess.Popen(
            [sys.executable, "-X", "utf8", WORKER, sdir],
            creationflags=0x08000000,
        )
    else:
        if not shutil.which("claude"):
            sys.exit("[manager] 未找到 claude 命令（PATH），无法派发真实会话")
        if not shutil.which("psmux"):
            sys.exit("[manager] 未找到 psmux 命令（PATH），无法派发真实会话")
        workspace = os.path.join(sdir, "workspace")
        os.makedirs(workspace)
        prompt_abs = os.path.join(workspace, "prompt.md")
        with open(prompt_abs, "w", encoding="utf-8") as f:
            f.write(
                REAL_PROMPT.format(
                    module=module, manager=MANAGER_ABS, sdir=tof(sdir), workspace=tof(workspace)
                )
            )
        pretrust_claude_dir(workspace)
        ensure_psmux_session()
        # bootstrap.cmd：claude 是 .cmd shim，psmux 窗口命令经 PowerShell 解释执行，
        # cmd.exe /c 直接可达（实证）；批处理纯 ASCII 规避编码链路，中文上下文由
        # claude 读 prompt.md 获得；提示词必须在 --allowedTools 之前（可变参数贪婪吞参）
        bootstrap = os.path.join(sdir, "bootstrap.cmd")
        with open(bootstrap, "w", encoding="ascii", newline="\r\n") as f:
            f.write(
                "@echo off\r\n"
                f'cd /d "{tof(workspace)}"\r\n'
                f'claude "Read the file \'{tof(prompt_abs)}\' and follow its instructions strictly. '
                f"Dispatch ID: {sid}. The instructions are in Chinese; work in Chinese.\" "
                f'--permission-mode acceptEdits --allowedTools "Bash(python *)"\r\n'
            )
        # 窗口命令唯一可靠形态：单字符串、无引号参数（实证）。进程树：
        # psmux pane powershell → cmd.exe → claude
        r = psmux(
            "new-window", "-t", PSMUX_SESSION, "-n", sid, "-d", "--",
            f"cmd.exe /c {tof(bootstrap)}",
        )
        if r.returncode != 0:
            sys.exit(f"[manager] psmux new-window 失败: {r.stderr.strip()}")
        # pipe-pane 实时捕获 pane 输出流（静默看护与事后查看的数据面）
        psmux(
            "pipe-pane", "-t", f"{PSMUX_SESSION}:{sid}",
            f"bash {tof(PIPER)} {tof(os.path.join(sdir, 'output.log'))}",
        )
        # 先开窗后写 state：面板存活判定以窗口为准，state 先行会看到「窗口未建」的假异常
        common.write_state(
            sdir,
            STATUS="starting",
            MODE="real",
            MODULE=module,
            TASK=task,
            STARTED=str(int(time.time())),
            SESSION=PSMUX_SESSION,
            WINDOW=sid,
        )
        common.notify(
            "CLI 管理提醒",
            f"已在后台启动真实 Claude Code：{sid}（psmux 窗口，无可见窗口；面板 Enter 接入原生界面）。",
        )
    return sid, sdir


def resolve_session(arg):
    arg = arg.strip().strip('"')
    if os.path.isdir(arg):
        return arg
    cand = os.path.join(common.SESSIONS, arg)
    if os.path.isdir(cand):
        return cand
    sys.exit(f"[manager] 找不到会话: {arg}")


def cli_update(sdir, status, note=None):
    st = common.read_state(sdir)
    if status not in ("running", "waiting-input"):
        sys.exit(f"[manager] 非法状态: {status}")
    if st.get("STATUS") in common.TERMINAL_STATUS:
        print(f"[manager] 会话已结束（{st.get('STATUS')}），忽略状态上报")
        return
    common.write_state(sdir, STATUS=status, HEARTBEAT=str(int(time.time())))
    if note:
        common.write_state(sdir, NOTE=note)
    print(f"[manager] {os.path.basename(sdir)} -> {status}")


def cli_dev_done(sdir, result_file=None):
    st = common.read_state(sdir)
    if st.get("STATUS") in common.TERMINAL_STATUS:
        print(f"[manager] 会话已是终态（{st.get('STATUS')}），忽略重复汇报")
        return
    if result_file and os.path.isfile(result_file):
        shutil.copyfile(result_file, os.path.join(sdir, "result.md"))
        common.write_state(sdir, RESULT=os.path.basename(result_file))
    common.write_state(sdir, STATUS="done", HEARTBEAT=str(int(time.time())))
    print(f"[manager] {os.path.basename(sdir)} -> done")
    common.notify("CLI 管理提醒", f"{os.path.basename(sdir)} 任务已完成，result.md 已就绪。")


def dev_stop(sdir):
    st = common.read_state(sdir)
    if st.get("MODE") == "real" and st.get("SESSION") and st.get("WINDOW"):
        # psmux 托管会话：kill-window 实证杀整棵进程树（pane powershell → cmd → claude）
        psmux("kill-window", "-t", f"{st['SESSION']}:{st['WINDOW']}")
    else:
        pid = st.get("PID")
        if pid and common.pid_alive(pid):
            subprocess.run(
                ["taskkill", "/T", "/F", "/PID", str(pid)],
                creationflags=0x08000000,
                capture_output=True,
            )
    if st.get("STATUS") not in common.TERMINAL_STATUS:
        common.write_state(sdir, STATUS="aborted")
    print(f"[manager] {os.path.basename(sdir)} -> {common.read_state(sdir).get('STATUS', 'aborted')}")


def cli_dispatch(argv):
    if argv[0] == "dev-start":
        kwargs = {}
        i = 1
        while i < len(argv):
            a = argv[i]
            if a == "--module":
                kwargs["module"] = argv[i + 1]
            elif a == "--task":
                kwargs["task"] = argv[i + 1]
            elif a == "--sim":
                kwargs["sim"] = True
            i += 2 if a.startswith("--") and a != "--sim" else 1
        sid, _ = dev_start(
            kwargs.get("module", MODULES[0]), kwargs.get("task", DEMO_TASK), sim=kwargs.get("sim", False)
        )
        print(sid)
    elif argv[0] == "update":
        sdir = resolve_session(argv[1])
        status = argv[argv.index("--status") + 1]
        note = argv[argv.index("--note") + 1] if "--note" in argv else None
        cli_update(sdir, status, note)
    elif argv[0] == "dev-done":
        sdir = resolve_session(argv[1])
        rf = argv[argv.index("--result-file") + 1] if "--result-file" in argv else None
        cli_dev_done(sdir, rf)
    elif argv[0] == "dev-stop":
        dev_stop(resolve_session(argv[1]))
    else:
        sys.exit(f"[manager] 未知命令: {argv[0]}")


# ───────────────────────── TUI 面板 ─────────────────────────

def dlen(s):
    return sum(2 if unicodedata.east_asian_width(c) in "FW" else 1 for c in s)


def pad(s, w):
    return s + " " * max(0, w - dlen(s))


def cut(s, w):
    out = []
    for c in s:
        if dlen("".join(out)) + (2 if unicodedata.east_asian_width(c) in "FW" else 1) > w - 1:
            break
        out.append(c)
    return "".join(out) or "?"


def enable_vt():
    kernel32 = ctypes.windll.kernel32
    h = kernel32.GetStdHandle(-11)
    mode = ctypes.c_uint32()
    kernel32.GetConsoleMode(h, ctypes.byref(mode))
    kernel32.SetConsoleMode(h, mode.value | 0x4)


def open_attach_window(sid, sdir):
    subprocess.Popen(
        ["cmd", "/c", "start", f"CLI会话 {sid}", sys.executable, "-X", "utf8", ATTACH, sdir],
        creationflags=0x08000000,
    )


def open_psmux_attach(sid, sdir, st):
    """接入 psmux 托管的真实会话：attach 只认 session 目标（实证不落 sess:win），
    先 select-window 把会话当前窗口切到派发窗口，再开新控制台窗口 attach——
    打开的就是 claude 自己的原生界面；start 标题须含空格（否则被当作待执行文件名）。"""
    win = st.get("WINDOW")
    if psmux("select-window", "-t", f"{PSMUX_SESSION}:{win}").returncode != 0:
        open_attach_window(sid, sdir)  # 窗口已不在（已 kill/崩溃）：回退日志流查看窗口
        return "psmux 窗口已不在，打开日志流查看窗口"
    subprocess.Popen(
        ["cmd", "/c", "start", f"CLI会话 {sid}", "psmux", "attach", "-t", PSMUX_SESSION],
        creationflags=0x08000000,
    )
    return "已接入 psmux 原生会话窗口（claude 自己的界面；关闭窗口任务继续）"


def gather_sessions():
    rows = []
    if os.path.isdir(common.SESSIONS):
        for name in os.listdir(common.SESSIONS):
            sdir = os.path.join(common.SESSIONS, name)
            if not os.path.isdir(sdir):
                continue
            st = common.read_state(sdir)
            if not st:
                continue
            out = os.path.join(sdir, "output.log")
            silence = int(time.time() - os.path.getmtime(out)) if os.path.isfile(out) else -1
            rows.append(
                {
                    "sid": name,
                    "sdir": sdir,
                    "st": st,
                    "alive": bool(st.get("PID")) and common.pid_alive(st["PID"]),
                    "silence": silence,
                    "started": st.get("STARTED", "0"),
                }
            )
    # 真实会话存活以 psmux 窗口为唯一事实源（等价实施方案 wait 的窗口存活检查）：
    # 一次 list-windows 取全部窗口名，非终态但窗口不在 = CLI 异常退出 → 落 failed
    if any(r["st"].get("MODE") == "real" for r in rows):
        res = psmux("list-windows", "-t", PSMUX_SESSION, "-F", "#{window_name}")
        live = set(res.stdout.split()) if res.returncode == 0 else set()
        for r in rows:
            st = r["st"]
            if st.get("MODE") != "real":
                continue
            if st.get("WINDOW"):
                r["alive"] = st["WINDOW"] in live
                if not r["alive"] and st.get("STATUS") in ("starting", "running", "waiting-input"):
                    common.write_state(
                        r["sdir"], STATUS="failed", NOTE="psmux 窗口已消失（CLI 未到终态即退出）"
                    )
                    r["st"] = common.read_state(r["sdir"])
            else:
                # ConPTY 时代遗留会话：退回宿主 PID 探测
                r["alive"] = bool(st.get("PID")) and common.pid_alive(st["PID"])
    rows.sort(key=lambda r: (r["started"], r["sid"]))
    return rows


def fire_alerts(rows):
    for r in rows:
        st = r["st"]
        for mark, status_value, msg in [
            (
                "wait",
                "waiting-input",
                f"{r['sid']} 正在等待你的批复：回到面板选中它按 Enter 打开窗口回复。",
            ),
            ("done", "done", f"{r['sid']} 任务已完成，可查看 result.md。"),
        ]:
            flag = os.path.join(r["sdir"], f".alerted-{mark}")
            if st.get("STATUS") == status_value and r["alive"] and not os.path.isfile(flag):
                with open(flag, "w") as f:
                    pass
                common.notify("CLI 管理提醒", msg)


def session_status(r):
    status = r["st"].get("STATUS", "?")
    if status in ("starting", "running", "waiting-input") and not r["alive"]:
        return CRASHED
    return STATUS_TEXT.get(status, (status, 90))


def build_frame(rows, sel, flash):
    width = shutil.get_terminal_size((100, 30)).columns
    L = []
    L.append("═" * width)
    L.append("  CLI 会话管理面板 · native-console demo（纯 PowerShell / cmd，真实 Claude Code 后台接入）")
    L.append("  ↑/↓ 选择  Enter=进入会话(原生窗口)  n=新开真实Claude  s=模拟会话  d=终止  x=清理已结束  q=退出")
    L.append("─" * width)
    header = pad("  派发ID", 34) + pad("类型", 7) + pad("任务", 15) + pad("状态", 11) + pad("进程", 8) + "静默"
    L.append("\x1b[1m" + header + "\x1b[0m")

    if not rows:
        L.append("  （暂无会话：n=后台启动真实 Claude Code，s=模拟会话）")
    for i, r in enumerate(rows):
        st = r["st"]
        text, color = session_status(r)
        proc = "存活" if r["alive"] else "已退出"
        silence = "—" if r["silence"] < 0 else f"{r['silence']}s"
        row = (
            pad(("▶ " if i == sel else "  ") + r["sid"], 34)
            + pad("真实" if st.get("MODE") == "real" else "模拟", 7)
            + pad(cut(st.get("TASK", "-"), 14), 15)
            + f"\x1b[{color}m" + pad(text, 11) + "\x1b[0m"
            + pad(proc, 8)
            + silence
        )
        if i == sel:
            row = "\x1b[7m" + pad(cut(row, width - 1), width - 1) + "\x1b[0m"
        L.append(cut(row, width))
    L.append("─" * width)

    if rows:
        r = rows[sel]
        st = r["st"]
        status = st.get("STATUS")
        if st.get("MODE") == "real":
            if status == "waiting-input" and r["alive"]:
                hint = "  ▶ 正在等待你的批复 → Enter 接入 psmux 原生窗口，在 claude 界面里直接答复"
            elif status in common.TERMINAL_STATUS:
                hint = "  ▶ 会话已结束 → Enter 打开窗口查看 result.md（d 可收掉残留窗口）"
            elif not r["alive"]:
                hint = "  ▶ psmux 窗口已消失但未到终态（面板已标 failed，x 可清理记录）"
            elif status == "starting":
                hint = "  ▶ Claude Code 在 psmux 窗口启动中（无可见窗口，首次约 10-30 秒）"
            else:
                hint = "  ▶ 会话后台运行中 → Enter 接入 psmux 原生窗口（关窗任务继续）"
        else:
            if status == "waiting-input" and r["alive"]:
                hint = "  ▶ 正在等待你的批复 → 按 Enter 打开新窗口回复"
            elif status in ("running", "starting") and r["alive"]:
                hint = "  ▶ 会话进行中 → 按 Enter 打开新窗口查看实时输出"
            else:
                hint = "  ▶ 会话已结束 → 按 Enter 打开新窗口查看 result.md"
        L.append(cut(hint, width))
        if st.get("NOTE"):
            L.append(cut(f"  备注: {st['NOTE']}", width))
    if flash:
        L.append(cut(f"  {flash}", width))
    L.append(cut(f"  运行时目录: {common.RUNTIME}", width))
    L.append("═" * width)
    return "\x1b[H" + "\n".join(L) + "\x1b[0J"


def enter_session(r):
    st = r["st"]
    if st.get("MODE") == "real" and st.get("SESSION") and st.get("WINDOW"):
        if st.get("STATUS") in ("starting", "running", "waiting-input") or r["alive"]:
            return open_psmux_attach(r["sid"], r["sdir"], st)
        if st.get("STATUS") in common.TERMINAL_STATUS:
            # 已结束且窗口已被收掉（dev-stop/purge 后）：看日志与 result.md
            open_attach_window(r["sid"], r["sdir"])
            return None
    open_attach_window(r["sid"], r["sdir"])
    return None


def purge_terminal(rows):
    n = 0
    for r in rows:
        st = r["st"]
        if st.get("STATUS") in common.TERMINAL_STATUS:
            # 先收窗口再删记录，否则 claude 窗口会变孤儿（state 目录没了没人管它）
            if st.get("MODE") == "real" and st.get("SESSION") and st.get("WINDOW"):
                psmux("kill-window", "-t", f"{st['SESSION']}:{st['WINDOW']}")
            shutil.rmtree(r["sdir"], ignore_errors=True)
            n += 1
    return f"已清理 {n} 条已结束会话记录" if n else "没有可清理的已结束会话"


def tui(selftest_secs=None):
    if selftest_secs is not None:
        os.environ["MANAGER_NO_NOTIFY"] = "1"
        dev_start("frontend", "支付页优化", sim=True, gate_delay=6)
        time.sleep(0.5)
        dev_start("backend", "订单接口改造", sim=True, gate_delay=14)
    common.ensure_dirs()
    enable_vt()
    print("\x1b[2J\x1b[?25l", end="", flush=True)
    sel = 0
    next_module = 0
    flash = None
    flash_until = 0
    deadline = time.time() + selftest_secs if selftest_secs else None
    import msvcrt

    try:
        while True:
            rows = gather_sessions()
            sel = max(0, min(sel, len(rows) - 1)) if rows else 0
            fire_alerts(rows)
            print(build_frame(rows, sel, flash if time.time() < flash_until else None), flush=True)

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
                        ch = msvcrt.getwch()
                        if ch == "H":
                            sel = max(0, sel - 1)
                        elif ch == "P":
                            sel = sel + 1
                    elif ch == "\r":
                        if rows:
                            flash = enter_session(rows[sel])
                            flash_until = time.time() + 4
                    elif ch in ("n", "N"):
                        missing = [c for c in ("claude", "psmux") if not shutil.which(c)]
                        if not missing:
                            module = MODULES[next_module % len(MODULES)]
                            next_module += 1
                            sid, _ = dev_start(module, DEMO_TASK)
                            sel = len(rows)
                            flash = f"已在后台启动真实 Claude Code（{sid}），Enter 可打开查看窗口"
                            flash_until = time.time() + 6
                        else:
                            flash = f"未找到 {'/'.join(missing)} 命令（PATH）"
                            flash_until = time.time() + 4
                    elif ch in ("s", "S"):
                        module = MODULES[next_module % len(MODULES)]
                        next_module += 1
                        sid, _ = dev_start(module, "模拟会话", sim=True, gate_delay=6)
                        sel = len(rows)
                        flash = f"已启动模拟会话（{sid}）"
                        flash_until = time.time() + 4
                    elif ch in ("d", "D"):
                        if rows:
                            st = rows[sel]["st"]
                            if st.get("STATUS") not in common.TERMINAL_STATUS:
                                dev_stop(rows[sel]["sdir"])
                                flash = "已终止选中会话"
                                flash_until = time.time() + 4
                    elif ch in ("x", "X"):
                        flash = purge_terminal(rows)
                        flash_until = time.time() + 4
                    elif ch in ("q", "Q"):
                        raise KeyboardInterrupt
    except KeyboardInterrupt:
        pass
    finally:
        # 退出面板：终止存活的模拟会话（隐藏孤儿进程）；真实会话在后台继续运行（psmux 语义）
        killed = 0
        for r in gather_sessions():
            if r["st"].get("MODE") != "real" and r["alive"] and r["st"].get("STATUS") not in common.TERMINAL_STATUS:
                dev_stop(r["sdir"])
                killed += 1
        print(f"\x1b[?25h\x1b[0m\x1b[2J\x1b[H", end="")
        print(f"已退出管理面板（终止 {killed} 个模拟会话；真实会话在后台继续运行，重开面板即可管理）。运行时目录: {common.RUNTIME}")


def main():
    argv = sys.argv[1:]
    if not argv:
        tui()
    elif argv[0] == "--selftest":
        tui(int(argv[1]) if len(argv) > 1 else 10)
    else:
        cli_dispatch(argv)


if __name__ == "__main__":
    main()
