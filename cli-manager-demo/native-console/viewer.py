# -*- coding: utf-8 -*-
"""viewer：会话查看窗口——原生 AI CLI 的宿主终端（psmux 的 attach/detach）。

宿主（host.py）把 claude 在伪控制台里渲染的原始 VT 字节流转发给本窗口，
本窗口直接写进自己的控制台——你看到的就是 claude 自己的原生界面；
按键被翻译成 VT 输入序列回传宿主、直达 claude。

关闭本窗口 = detach（字节流断开，claude 进程毫无感知，任务继续）；
面板再按 Enter = 重新接上（宿主 Resize 触发 claude 全量重绘，即见完整界面）。

用法（由 manager 面板 Enter 拉起）: python viewer.py <会话目录>
"""
import ctypes
import msvcrt
import os
import shutil
import socket
import sys
import time

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import common

# msvcrt 特殊键前缀码 → VT 输入序列（claude 的 ink TUI 按此解释）
SPECIAL = {
    "H": b"\x1b[A", "P": b"\x1b[B", "K": b"\x1b[C", "M": b"\x1b[D",
    "G": b"\x1b[H", "O": b"\x1b[F", "I": b"\x1b[5~", "Q": b"\x1b[6~",
    "S": b"\x1b[3~", "R": b"\x1b[2~",
}


def key_bytes():
    ch = msvcrt.getwch()
    if ch in ("\x00", "\xe0"):
        ch2 = msvcrt.getwch()
        return SPECIAL.get(ch2, b"")
    if ch in ("\r", "\n"):
        return b"\r"
    if ch == "\x08":
        return b"\x7f"  # 退格：Unix TTY 惯例是 DEL
    o = ord(ch)
    if o < 32:
        return bytes([o])  # Ctrl 组合键原样
    return ch.encode("utf-8")


def enable_vt():
    kernel32 = ctypes.windll.kernel32
    h = kernel32.GetStdHandle(-11)
    mode = ctypes.c_uint32()
    if kernel32.GetConsoleMode(h, ctypes.byref(mode)):
        kernel32.SetConsoleMode(h, mode.value | 0x4)


def main(sdir):
    enable_vt()
    sid = os.path.basename(sdir)
    st = common.read_state(sdir)
    port = st.get("VIEWPORT")
    if not port:
        print(f"[viewer] 会话 {sid} 无宿主端口（可能尚未启动完成），3 秒后关闭…")
        time.sleep(3)
        return
    try:
        sock = socket.create_connection(("127.0.0.1", int(port)), timeout=3)
    except OSError:
        print(f"[viewer] 宿主未在监听（会话 {sid} 可能已结束），3 秒后关闭…")
        time.sleep(3)
        return

    # BUSY 探测：已有查看窗口连接时宿主立即回 \x00BUSY
    sock.settimeout(2)
    try:
        first = sock.recv(256)
    except socket.timeout:
        first = b""
    if first.startswith(b"\x00BUSY"):
        print(f"[viewer] 会话 {sid} 已有打开的查看窗口（一次只允许一个），3 秒后关闭…")
        sock.close()
        time.sleep(3)
        return

    # 接入：报告本窗口尺寸 → 宿主 Resize → claude 全量重绘，本窗口即得完整界面
    sz = shutil.get_terminal_size((120, 30))
    with open(os.path.join(sdir, "term-size"), "w", encoding="ascii") as f:
        f.write(f"{sz.columns}x{sz.lines}\n")
    last_sz = (sz.columns, sz.lines)
    sys.stdout.buffer.write(b"\x1b[?1049h\x1b[2J\x1b[H")  # 切备用屏 + 清屏（断开时还原）
    sys.stdout.buffer.flush()
    if first:
        sys.stdout.buffer.write(first)
        sys.stdout.buffer.flush()

    sock.settimeout(0.05)
    while True:
        try:
            data = sock.recv(65536)
            if not data:
                raise ConnectionError
            sys.stdout.buffer.write(data)
            sys.stdout.buffer.flush()
        except socket.timeout:
            pass
        except OSError:
            break
        if msvcrt.kbhit():
            b = key_bytes()
            if b:
                try:
                    sock.sendall(b)
                except OSError:
                    break
        sz = shutil.get_terminal_size((120, 30))
        if (sz.columns, sz.lines) != last_sz:
            last_sz = (sz.columns, sz.lines)
            with open(os.path.join(sdir, "term-size"), "w", encoding="ascii") as f:
                f.write(f"{sz.columns}x{sz.lines}\n")
        time.sleep(0.01)

    sock.close()
    sys.stdout.buffer.write(b"\x1b[?1049l")  # 还原主屏
    sys.stdout.buffer.flush()
    status = common.read_state(sdir).get("STATUS")
    if status in common.TERMINAL_STATUS:
        print(f"[viewer] 会话 {sid} 已完成（{status}）。3 秒后本窗口关闭。", flush=True)
    else:
        print(f"[viewer] 已断开查看（会话 {sid} 仍在后台运行，面板 Enter 可重新打开）。3 秒后关闭…", flush=True)
    time.sleep(3)


if __name__ == "__main__":
    try:
        main(sys.argv[1])
    except Exception:
        import traceback

        print(traceback.format_exc())
        print("[viewer] 发生异常，窗口 5 秒后关闭…", flush=True)
        time.sleep(5)
