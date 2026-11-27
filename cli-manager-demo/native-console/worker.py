# -*- coding: utf-8 -*-
"""模拟开发者 CLI（对应实施方案第 6 节 Developer CLI）。

隐藏进程运行（无控制台窗口），全部输出去 output.log、状态去 state 文件，
供 manager 面板实时展示；批复经 input.queue 到达（模拟"原生审批提问"）。
真实接入时，本文件替换为 claude / codex / gemini 等真实 CLI 的启动引导。

用法: python worker.py <会话目录>
"""
import datetime
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import common


def main(sdir):
    state = common.read_state(sdir)
    module = state.get("MODULE", "module")
    task = state.get("TASK", "")
    gate_delay = float(state.get("GATE_DELAY", "6"))

    common.write_state(sdir, STATUS="running", PID=str(os.getpid()))
    common.append_log(sdir, f"开发者 CLI 已启动（模拟），模块 {module}")
    common.heartbeat(sdir)
    time.sleep(2)
    common.append_log(sdir, f"已读取派发提示 prompt.md：任务 {task}")
    common.heartbeat(sdir)
    time.sleep(2)
    common.append_log(sdir, "已跨目录 Read：task-driven-dev / dev-thinking / 契约与看板（模拟）")
    common.heartbeat(sdir)
    time.sleep(2)
    common.append_log(sdir, f"正在编码：src/{module}/feature.ts …")
    common.heartbeat(sdir)
    time.sleep(gate_delay)

    # —— 审批门禁：原生提问的模拟（对应 6.2 派遣模式人工决策点）——
    common.append_log(
        sdir,
        "[等待输入] 编码清单确认：本次将修改 2 个文件、不新增接口。"
        "请直接输入批复意见并回车（任意内容即视为批准继续）。",
    )
    common.write_state(sdir, STATUS="waiting-input")

    reply = wait_for_input(sdir)

    common.append_log(sdir, f"收到批复：{reply}")
    common.write_state(sdir, STATUS="running")
    time.sleep(2)
    common.append_log(sdir, f"完成编码：src/{module}/feature.ts（含单测）")
    common.heartbeat(sdir)
    time.sleep(2)
    common.append_log(sdir, "自检通过：契约零违反、看板状态已更新（模拟）")

    # —— 完成汇报（对应 6.2 完成汇报两步：result.md + dev-done）——
    result = os.path.join(sdir, "result.md")
    with open(result, "w", encoding="utf-8") as f:
        f.write(
            f"# 完成摘要（{task}）\n\n"
            f"- 完成了什么：{module} 模块按任务说明完成编码与自检\n"
            f"- 修改文件：src/{module}/feature.ts、src/{module}/feature.test.ts\n"
            f"- 结论：通过\n"
            f"- 需人工浏览器验证项：页面 {module} 主流程\n"
            f"- 建议下一步：执行测试者回归\n"
            f"- 批复记录：{reply}\n"
        )
    common.append_log(sdir, "已写入 result.md，执行 manager dev-done（模拟）→ state=done")
    common.write_state(sdir, STATUS="done")


def wait_for_input(sdir):
    """轮询 input.queue（等价实施方案 4.2 的 wait 轮询语义：state/queue 是事实源）。"""
    qpath = os.path.join(sdir, "input.queue")
    pos = os.path.getsize(qpath) if os.path.isfile(qpath) else 0
    while True:
        common.heartbeat(sdir)
        data, pos = common.read_new_bytes(qpath, pos)
        if data:
            lines = data.decode("utf-8", "replace").splitlines()
            if lines and lines[-1].strip():
                return lines[-1].strip()
        time.sleep(0.5)


if __name__ == "__main__":
    sdir = sys.argv[1]
    try:
        main(sdir)
    except SystemExit:
        raise
    except Exception:
        import traceback

        try:
            common.append_log(sdir, "异常退出：\n" + traceback.format_exc())
            common.write_state(sdir, STATUS="failed")
        except Exception:
            pass
