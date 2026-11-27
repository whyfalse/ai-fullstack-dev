# -*- coding: utf-8 -*-
"""纯 ctypes GDI 截图（PNG）+ 前台窗口按键注入。诊断辅助脚本，不属于 demo 本体。

用法:
  python shot.py cap <L> <T> <W> <H> <out.png>   # 屏幕区域截为 PNG
  python shot.py type <text>                      # 向当前前台窗口逐字符键入 + 回车
"""
import binascii
import struct
import sys
import time
import zlib

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
import ctypes
from ctypes import wintypes

gdi32 = ctypes.windll.gdi32
user32 = ctypes.windll.user32

SRCCOPY = 0x00CC0020
BI_RGB = 0
DIB_RGB_COLORS = 0


def cap_png(L, T, W, H, out):
    hdc_screen = user32.GetDC(0)
    hdc_mem = gdi32.CreateCompatibleDC(hdc_screen)
    hbmp = gdi32.CreateCompatibleBitmap(hdc_screen, W, H)
    gdi32.SelectObject(hdc_mem, hbmp)
    gdi32.BitBlt(hdc_mem, 0, 0, W, H, hdc_screen, L, T, SRCCOPY)

    class BMI(ctypes.Structure):
        _fields_ = [
            ("biSize", wintypes.DWORD), ("biWidth", wintypes.LONG), ("biHeight", wintypes.LONG),
            ("biPlanes", wintypes.WORD), ("biBitCount", wintypes.WORD), ("biCompression", wintypes.DWORD),
            ("biSizeImage", wintypes.DWORD), ("biXPelsPerMeter", wintypes.LONG), ("biYPelsPerMeter", wintypes.LONG),
            ("biClrUsed", wintypes.DWORD), ("biClrImportant", wintypes.DWORD),
        ]

    bmi = BMI()
    bmi.biSize = ctypes.sizeof(BMI)
    bmi.biWidth, bmi.biHeight = W, -H  # 自上而下
    bmi.biPlanes, bmi.biBitCount = 1, 32
    bmi.biCompression = BI_RGB
    buf = ctypes.create_string_buffer(W * H * 4)
    gdi32.GetDIBits(hdc_mem, hbmp, 0, H, buf, ctypes.byref(bmi), DIB_RGB_COLORS)

    rows = []
    raw = buf.raw
    for y in range(H):
        row = bytearray()
        base = y * W * 4
        for x in range(W):
            i = base + x * 4
            row += bytes((raw[i + 2], raw[i + 1], raw[i]))  # BGR -> RGB
        rows.append(b"\x00" + bytes(row))

    ihdr = struct.pack(">IIBBBBB", W, H, 8, 2, 0, 0, 0)
    raw = b"".join(rows)
    def chunk(tag, data):
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", binascii.crc32(tag + data) & 0xFFFFFFFF)

    png = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", zlib.compress(raw, 6)) + chunk(b"IEND", b"")
    with open(out, "wb") as f:
        f.write(png)

    gdi32.DeleteObject(hbmp)
    gdi32.DeleteDC(hdc_mem)
    user32.ReleaseDC(0, hdc_screen)
    return len(png)


VK = {"ENTER": 0x0D, "BACKSPACE": 0x08}


def type_text(text, enter=True, char_delay=0.03):
    """逐字符注入（仅限 ASCII：经虚拟键码 + 当前键盘布局映射，不含扫描码Shift处理）。"""
    for ch in text:
        vk = user32.VkKeyScanW(ord(ch))
        if vk == -1:
            raise SystemExit(f"[shot] 字符无法映射到键盘: {ch!r}")
        code = vk & 0xFF
        shift = bool(vk >> 8 & 1)
        if shift:
            user32.keybd_event(0x10, 0, 0, 0)
        user32.keybd_event(code, 0, 0, 0)
        user32.keybd_event(code, 0, 2, 0)
        if shift:
            user32.keybd_event(0x10, 0, 2, 0)
        time.sleep(char_delay)
    if enter:
        time.sleep(0.15)
        user32.keybd_event(VK["ENTER"], 0, 0, 0)
        user32.keybd_event(VK["ENTER"], 0, 2, 0)


if __name__ == "__main__":
    if sys.argv[1] == "cap":
        n = cap_png(int(sys.argv[2]), int(sys.argv[3]), int(sys.argv[4]), int(sys.argv[5]), sys.argv[6])
        print(f"PNG_OK {n}")
    elif sys.argv[1] == "type":
        type_text(sys.argv[2])
        print("TYPED")
