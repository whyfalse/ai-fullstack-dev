# -*- coding: utf-8 -*-
"""共享工具：会话目录布局、state 文件读写、输入队列、进程存活探测、气泡提醒。

运行时目录（对应实施方案 4.1 节，纯 Windows 形态）：
  .cli-manager/sessions/<派发ID>/
    state        # key=value：STATUS/MODULE/TASK/STARTED/PID/HEARTBEAT
    prompt.md    # 模拟编排者写入的派发提示
    output.log   # 会话输出流（等价 pipe-pane 捕获）
    input.queue  # attach 窗口 -> 会话的输入通道（等价 send-keys）
    result.md    # 完成摘要
"""
import ctypes
import datetime
import os
import subprocess

ROOT = os.path.dirname(os.path.abspath(__file__))
RUNTIME = os.path.join(ROOT, ".cli-manager")
SESSIONS = os.path.join(RUNTIME, "sessions")

TERMINAL_STATUS = ("done", "aborted", "failed")


def ensure_dirs():
    os.makedirs(SESSIONS, exist_ok=True)


def new_session_dir(module):
    """派发ID 格式：dev-<moduleId>-<YYYYMMDD>-<HHMMss>（纯 ASCII）。"""
    ts = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    sid = f"dev-{module}-{ts}"
    sdir = os.path.join(SESSIONS, sid)
    n = 1
    while os.path.isdir(sdir):
        sid = f"dev-{module}-{ts}-{n}"
        sdir = os.path.join(SESSIONS, sid)
        n += 1
    os.makedirs(sdir)
    return sid, sdir


def read_state(sdir):
    state = {}
    path = os.path.join(sdir, "state")
    if not os.path.isfile(path):
        return state
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if "=" in line:
                k, v = line.split("=", 1)
                state[k] = v
    return state


def write_state(sdir, **kv):
    state = read_state(sdir)
    state.update(kv)
    with open(os.path.join(sdir, "state"), "w", encoding="utf-8") as f:
        for k, v in state.items():
            f.write(f"{k}={v}\n")
        f.flush()


def append_log(sdir, text):
    """追加输出流并顺手刷新心跳（output.log 修改时间即"活动"信号）。"""
    ts = datetime.datetime.now().strftime("%H:%M:%S")
    with open(os.path.join(sdir, "output.log"), "a", encoding="utf-8") as f:
        f.write(f"[{ts}] {text}\n")


def heartbeat(sdir):
    write_state(sdir, HEARTBEAT=str(int(datetime.datetime.now().timestamp())))


def push_input(sdir, line):
    """attach 窗口 -> 会话 的输入通道（UTF-8 追加）。"""
    with open(os.path.join(sdir, "input.queue"), "a", encoding="utf-8") as f:
        f.write(line + "\n")


def read_new_bytes(path, pos):
    """读取文件自 pos 之后追加的字节（流式 tail 的实现基础）。"""
    if not os.path.isfile(path) or os.path.getsize(path) < pos:
        return b"", pos
    size = os.path.getsize(path)
    if size == pos:
        return b"", pos
    with open(path, "rb") as f:
        f.seek(pos)
        data = f.read()
    return data, pos + len(data)


def pid_alive(pid):
    """纯 Windows 进程存活探测（等价 psmux list-windows 的窗口存活检查）。"""
    try:
        h = ctypes.windll.kernel32.OpenProcess(0x1000, False, int(pid))
        if not h:
            return False
        code = ctypes.c_ulong()
        ctypes.windll.kernel32.GetExitCodeProcess(h, ctypes.byref(code))
        ctypes.windll.kernel32.CloseHandle(h)
        return code.value == 259
    except Exception:
        return False


def notify(title, message):
    """Windows 气泡通知（实施方案 4.6 节，无第三方依赖）。
    文本经环境变量传递（Unicode），规避 PowerShell argv 编码问题。"""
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
    env = {**os.environ, "NT_TITLE": title, "NT_MSG": message}
    subprocess.Popen(
        ["powershell", "-NoProfile", "-Command", ps],
        env=env,
        creationflags=0x08000000,  # CREATE_NO_WINDOW
    )
