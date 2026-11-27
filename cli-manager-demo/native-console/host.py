# -*- coding: utf-8 -*-
"""host：psmux 语义的会话宿主——ConPTY 伪控制台承载交互式 claude。

claude 以原生交互模式运行在 ConPTY 伪控制台里（自始无窗口，任何窗口关闭都影响不到它）：
- 输出侧：claude 渲染的 VT 字节流实时转发给查看窗口（viewer.py，经 TCP），
  并剥 ANSI 后写 output.log（面板静默列 / 只读视图可读）。
- 输入侧：查看窗口的按键字节、input.queue 的批复文字 → 写入伪控制台输入端
  （等价 psmux send-keys；两条入口共用同一通道语义）。
- 重绘：查看窗口接上时把自身尺寸写入 term-size，宿主据此 ResizePseudoConsole，
  claude 的 TUI 收到尺寸变化即全量重绘——重开窗口即见完整界面（tmux 同款语义）；
  尺寸恰好相同无 Resize 可触发时，宿主在接入瞬间微调一列再复原，强制全量重绘。
- 生命周期：claude 仍经 manager update / dev-done 驱动 state（宿主零决策）；
  终态后宿主收掉进程树；claude 未到终态就退出则标 failed。

用法（由 manager dev-start 拉起，无需手跑）: python host.py <会话目录>
"""
import ctypes
import os
import re
import shutil
import socket
import subprocess
import sys
import threading
import time
from ctypes import wintypes

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import common

kernel32 = ctypes.windll.kernel32

PROC_THREAD_ATTRIBUTE_PSEUDOCONSOLE = 0x00020016
EXTENDED_STARTUPINFO_PRESENT = 0x00080000
DEFAULT_SIZE = (120, 30)


class COORD(ctypes.Structure):
    _fields_ = [("X", wintypes.SHORT), ("Y", wintypes.SHORT)]


class STARTUPINFOW(ctypes.Structure):
    _fields_ = [
        ("cb", wintypes.DWORD), ("lpReserved", wintypes.LPWSTR),
        ("lpDesktop", wintypes.LPWSTR), ("lpTitle", wintypes.LPWSTR),
        ("dwX", wintypes.DWORD), ("dwY", wintypes.DWORD),
        ("dwXSize", wintypes.DWORD), ("dwYSize", wintypes.DWORD),
        ("dwXCountChars", wintypes.DWORD), ("dwYCountChars", wintypes.DWORD),
        ("dwFillAttribute", wintypes.DWORD), ("dwFlags", wintypes.DWORD),
        ("wShowWindow", wintypes.WORD), ("cbReserved2", wintypes.WORD),
        ("lpReserved2", ctypes.c_void_p),
        ("hStdInput", wintypes.HANDLE), ("hStdOutput", wintypes.HANDLE),
        ("hStdError", wintypes.HANDLE),
    ]


class STARTUPINFOEXW(ctypes.Structure):
    _fields_ = [("StartupInfo", STARTUPINFOW), ("lpAttributeList", ctypes.c_void_p)]


class PROCESS_INFORMATION(ctypes.Structure):
    _fields_ = [("hProcess", wintypes.HANDLE), ("hThread", wintypes.HANDLE),
                ("dwProcessId", wintypes.DWORD), ("dwThreadId", wintypes.DWORD)]


kernel32.CreatePipe.argtypes = [
    ctypes.POINTER(wintypes.HANDLE), ctypes.POINTER(wintypes.HANDLE), ctypes.c_void_p, wintypes.DWORD,
]
kernel32.CreatePseudoConsole.argtypes = [
    COORD, wintypes.HANDLE, wintypes.HANDLE, wintypes.DWORD, ctypes.POINTER(wintypes.HANDLE),
]
kernel32.CreatePseudoConsole.restype = ctypes.c_long  # HRESULT
kernel32.ResizePseudoConsole.argtypes = [wintypes.HANDLE, COORD]
kernel32.ResizePseudoConsole.restype = ctypes.c_long
kernel32.ClosePseudoConsole.argtypes = [wintypes.HANDLE]
kernel32.InitializeProcThreadAttributeList.argtypes = [
    ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD, ctypes.POINTER(ctypes.c_size_t),
]
kernel32.InitializeProcThreadAttributeList.restype = wintypes.BOOL
kernel32.UpdateProcThreadAttribute.argtypes = [
    ctypes.c_void_p, wintypes.DWORD, wintypes.ULONG,
    ctypes.c_void_p, ctypes.c_size_t, ctypes.c_void_p, ctypes.c_void_p,
]
kernel32.UpdateProcThreadAttribute.restype = wintypes.BOOL
kernel32.DeleteProcThreadAttributeList.argtypes = [ctypes.c_void_p]
kernel32.CreateProcessW.argtypes = [
    wintypes.LPCWSTR, wintypes.LPWSTR, ctypes.c_void_p, ctypes.c_void_p, wintypes.BOOL,
    wintypes.DWORD, ctypes.c_void_p, wintypes.LPCWSTR,
    ctypes.POINTER(STARTUPINFOW), ctypes.POINTER(PROCESS_INFORMATION),
]
kernel32.CreateProcessW.restype = wintypes.BOOL
kernel32.ReadFile.argtypes = [wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD), ctypes.c_void_p]
kernel32.WriteFile.argtypes = [wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD), ctypes.c_void_p]

ANSI_RE = re.compile(rb"\x1b(?:\[[0-9;?]*[ -/]*[@-~]|\][^\x07\x1b]*(?:\x07|\x1b\\)|[@-~])")


class AnsiStripper:
    """跨块边界的 ANSI 序列剥离器：转义序列可能被分在两次 ReadFile 里，
    尾部不完整序列留到下一块再处理。"""

    def __init__(self):
        self.buf = b""

    def feed(self, data):
        buf = self.buf + data
        buf = ANSI_RE.sub(b"", buf)
        i = buf.rfind(b"\x1b")
        if i != -1:  # 尾部残留不完整转义序列，留待下块
            self.buf, out = buf[i:], buf[:i]
        else:
            self.buf, out = b"", buf
        return out


def spawn_conpty(cmdline, size):
    """在伪控制台里启动进程（零第三方依赖的 ConPTY 接法：属性化 CreateProcessW）。"""
    in_r, in_w, out_r, out_w = (wintypes.HANDLE() for _ in range(4))
    if not kernel32.CreatePipe(ctypes.byref(in_r), ctypes.byref(in_w), None, 0):
        raise OSError("CreatePipe(in) 失败")
    if not kernel32.CreatePipe(ctypes.byref(out_r), ctypes.byref(out_w), None, 0):
        raise OSError("CreatePipe(out) 失败")
    hpc = wintypes.HANDLE()
    hr = kernel32.CreatePseudoConsole(COORD(size[0], size[1]), in_r, out_w, 0, ctypes.byref(hpc))
    # ConPTY 已持有自己的引用，立刻关掉转交端，避免句柄泄漏
    kernel32.CloseHandle(in_r)
    kernel32.CloseHandle(out_w)
    if hr != 0:
        raise OSError(f"CreatePseudoConsole 失败 hr=0x{hr & 0xFFFFFFFF:08x}")

    need = ctypes.c_size_t(0)
    kernel32.InitializeProcThreadAttributeList(None, 1, 0, ctypes.byref(need))
    attrbuf = ctypes.create_string_buffer(need.value)
    alist = ctypes.cast(attrbuf, ctypes.c_void_p)
    if not kernel32.InitializeProcThreadAttributeList(alist, 1, 0, ctypes.byref(need)):
        raise OSError("InitializeProcThreadAttributeList 失败")
    if not kernel32.UpdateProcThreadAttribute(
        alist, 0, PROC_THREAD_ATTRIBUTE_PSEUDOCONSOLE,
        ctypes.cast(hpc, ctypes.c_void_p), ctypes.sizeof(ctypes.c_void_p), None, None,
    ):
        kernel32.DeleteProcThreadAttributeList(alist)
        raise OSError("UpdateProcThreadAttribute 失败")

    siex = STARTUPINFOEXW()
    siex.StartupInfo.cb = ctypes.sizeof(siex)
    siex.lpAttributeList = alist
    pi = PROCESS_INFORMATION()
    cmd = ctypes.create_unicode_buffer(cmdline)
    ok = kernel32.CreateProcessW(
        None, cmd, None, None, False, EXTENDED_STARTUPINFO_PRESENT, None,
        None, ctypes.byref(siex.StartupInfo), ctypes.byref(pi),
    )
    kernel32.DeleteProcThreadAttributeList(alist)
    if not ok:
        kernel32.ClosePseudoConsole(hpc)
        raise OSError(f"CreateProcessW 失败 err={ctypes.GetLastError()}")
    return hpc, in_w, out_r, pi


def main(sdir):
    sdir = os.path.abspath(sdir)
    sid = os.path.basename(sdir)
    workspace = os.path.join(sdir, "workspace")
    prompt_abs = os.path.join(workspace, "prompt.md").replace("\\", "/")
    if not shutil.which("claude"):
        common.write_state(sdir, STATUS="failed", NOTE="未找到 claude 命令（PATH）")
        return

    # cmd /c bootstrap.cmd：claude 是 .cmd shim，CreateProcessW 无法直接执行；
    # 批处理纯 ASCII 规避编码链路，中文上下文由 claude 读 prompt.md 获得
    bootstrap = os.path.join(sdir, "bootstrap.cmd")
    with open(bootstrap, "w", encoding="ascii", newline="\r\n") as f:
        f.write(
            "@echo off\r\n"
            f'cd /d "{workspace.replace(os.sep, "/")}"\r\n'
            f'claude "Read the file \'{prompt_abs}\' and follow its instructions strictly. '
            f"Dispatch ID: {sid}. The instructions are in Chinese; work in Chinese.\" "
            f'--permission-mode acceptEdits --allowedTools "Bash(python *)"\r\n'
        )

    hpc, in_w, out_r, pi = spawn_conpty(f'cmd /c "{bootstrap}"', DEFAULT_SIZE)
    common.append_log(sdir, f"[host] claude 已在伪控制台启动（child pid={pi.dwProcessId}，无窗口）")

    srv = socket.socket()
    srv.bind(("127.0.0.1", 0))
    srv.listen(2)
    common.write_state(sdir, VIEWPORT=str(srv.getsockname()[1]))

    run = {"alive": True}
    cur = {"sock": None}
    lock = threading.Lock()
    stripper = AnsiStripper()
    repaint = {"need": False}

    def append_out(data):
        clean = stripper.feed(data)
        if clean:
            text = clean.decode("utf-8", "replace").replace("\r", "\n")
            with open(os.path.join(sdir, "output.log"), "a", encoding="utf-8", errors="replace") as f:
                f.write(text)

    def write_input(payload):
        n = wintypes.DWORD()
        kernel32.WriteFile(in_w, payload, len(payload), ctypes.byref(n), None)

    def pump_out():
        buf = ctypes.create_string_buffer(8192)
        n = wintypes.DWORD()
        while run["alive"]:
            if not kernel32.ReadFile(out_r, buf, 8192, ctypes.byref(n), None) or n.value == 0:
                break
            data = buf.raw[: n.value]
            try:
                append_out(data)
            except Exception:
                pass
            with lock:
                s = cur["sock"]
            if s:
                try:
                    s.sendall(data)
                except OSError:
                    with lock:
                        if cur["sock"] is s:
                            cur["sock"] = None

    def client_in(sock):
        while True:
            try:
                data = sock.recv(4096)
            except OSError:
                break
            if not data:
                break
            try:
                write_input(data)
            except Exception:
                break
        with lock:
            if cur["sock"] is sock:
                cur["sock"] = None

    def server():
        srv.settimeout(0.5)
        while run["alive"]:
            try:
                c, _ = srv.accept()
            except (OSError, socket.timeout):
                continue
            with lock:
                busy = cur["sock"] is not None
                if not busy:
                    cur["sock"] = c
            if busy:
                try:
                    c.sendall(b"\x00BUSY")
                    c.close()
                except OSError:
                    pass
                continue
            repaint["need"] = True  # 接入即强制重绘（见主循环）
            threading.Thread(target=client_in, args=(c,), daemon=True).start()

    def child_watch():
        kernel32.WaitForSingleObject(pi.hProcess, 0xFFFFFFFF)
        if run["alive"]:
            run["alive"] = False
            if common.read_state(sdir).get("STATUS") not in common.TERMINAL_STATUS:
                common.write_state(sdir, STATUS="failed", NOTE="CLI 进程已退出（未到终态；可在面板 x 清理）")

    for fn in (pump_out, server, child_watch):
        threading.Thread(target=fn, daemon=True).start()

    # 主循环：viewer 接入 → 强制重绘；尺寸变化 → Resize；input.queue → 伪控制台输入；终态 → 收树
    qpos = 0
    last_size = DEFAULT_SIZE
    while run["alive"]:
        tsf = os.path.join(sdir, "term-size")
        if os.path.isfile(tsf):
            try:
                with open(tsf, encoding="ascii") as f:
                    w, h = (int(x) for x in f.read().strip().lower().split("x"))
                if (w, h) != last_size:
                    kernel32.ResizePseudoConsole(hpc, COORD(w, h))
                    last_size = (w, h)
                    repaint["need"] = False  # 尺寸变化本身即触发 claude 全量重绘
            except Exception:
                pass
        if repaint["need"]:
            # ConPTY 不像 tmux 在服务端存屏幕模型：同尺寸接入不发生 Resize，
            # claude 不会重绘、查看窗口空白——微调一列再复原，强制全量重绘
            repaint["need"] = False
            kernel32.ResizePseudoConsole(hpc, COORD(last_size[0] - 1, last_size[1]))
            kernel32.ResizePseudoConsole(hpc, COORD(*last_size))
        data, qpos = common.read_new_bytes(os.path.join(sdir, "input.queue"), qpos)
        for line in data.decode("utf-8", "replace").splitlines():
            if not line.strip():
                continue
            common.append_log(sdir, f"[批复] {line}")
            write_input((line + "\r").encode("utf-8"))
        st = common.read_state(sdir)
        if st.get("STATUS") in common.TERMINAL_STATUS:
            # dev-done = 协议终点。claude 交互态不会自行退出，收掉进程树；
            # 缓 1.2 秒让告别语在查看窗口里渲染完
            time.sleep(1.2)
            subprocess.run(
                ["taskkill", "/T", "/F", "/PID", str(pi.dwProcessId)],
                creationflags=0x08000000, capture_output=True,
            )
            run["alive"] = False
            break
        time.sleep(0.2)

    srv.close()
    with lock:
        s = cur["sock"]
        cur["sock"] = None
    if s:
        try:
            s.close()
        except OSError:
            pass
    kernel32.ClosePseudoConsole(hpc)
    for h in (in_w, out_r, pi.hProcess, pi.hThread):
        kernel32.CloseHandle(h)


if __name__ == "__main__":
    try:
        main(sys.argv[1])
    except Exception:
        import traceback

        common.append_log(sys.argv[1], f"[host] 宿主异常:\n{traceback.format_exc()}")
        if common.read_state(sys.argv[1]).get("STATUS") not in common.TERMINAL_STATUS:
            common.write_state(sys.argv[1], STATUS="failed", NOTE="host 宿主进程异常")
