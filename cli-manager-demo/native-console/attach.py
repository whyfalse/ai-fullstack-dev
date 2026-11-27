# -*- coding: utf-8 -*-
"""attach：在新的命令行窗口内「查看/进入会话」。

会话本体在后台运行（真实 Claude 经 relay.py 隐藏进程、模拟 worker 隐藏进程），
本窗口只是它的可丢弃视图：实时流式查看 output.log + 输入直接送 input.queue。
关闭本窗口不影响会话本身（psmux 语义）。

用法: python attach.py <会话目录>
"""
import os
import queue
import shutil
import sys
import threading
import time

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import common


def stdin_reader(q):
    while True:
        line = sys.stdin.readline()
        if not line:
            return
        q.put(line.rstrip("\n"))


def main(sdir):
    sid = os.path.basename(sdir)
    st = common.read_state(sdir)
    width = min(shutil.get_terminal_size((100, 30)).columns, 100)
    print("=" * width)
    print(f"会话视图：{sid}")
    print(f"模块 {st.get('MODULE','-')} | 任务 {st.get('TASK','-')} | 类型 {'真实CLI' if st.get('MODE') == 'real' else '模拟'}")
    print("会话在后台运行，本窗口只是查看器（关闭本窗口不影响会话）。")
    print("命令：直接输入文字+回车 = 发送给该会话（等待批复时生效）；exit = 退出本窗口")
    print("=" * width)

    q = queue.Queue()
    threading.Thread(target=stdin_reader, args=(q,), daemon=True).start()

    out = os.path.join(sdir, "output.log")
    pos = 0
    prev_status = None
    while True:
        st = common.read_state(sdir)

        data, pos = common.read_new_bytes(out, pos)
        if data:
            sys.stdout.write(data.decode("utf-8", "replace"))
            sys.stdout.flush()

        status = st.get("STATUS")
        if status != prev_status:
            if status is not None:
                print(f"[状态] {prev_status or '-'} → {status}")
            if status == "waiting-input":
                print("▼ 该会话正在等待你的批复，请直接输入内容并回车。")
            prev_status = status

        try:
            while True:
                line = q.get_nowait()
                if line.strip().lower() == "exit":
                    print("[attach] 本窗口已退出")
                    return
                if not line.strip():
                    continue
                common.push_input(sdir, line)
                print(f"[attach] 已发送: {line}")
        except queue.Empty:
            pass

        if status in common.TERMINAL_STATUS:
            rf = os.path.join(sdir, "result.md")
            if os.path.isfile(rf):
                with open(rf, encoding="utf-8") as f:
                    print("-" * width)
                    print(f.read())
            print(f"[attach] 会话已结束（{status}），本窗口 5 秒后自动关闭…", flush=True)
            time.sleep(5)
            return

        time.sleep(0.3)


if __name__ == "__main__":
    try:
        main(sys.argv[1])
    except Exception:
        import traceback

        print(traceback.format_exc())
        print("[attach] 发生异常，窗口 10 秒后关闭…", flush=True)
        time.sleep(10)
