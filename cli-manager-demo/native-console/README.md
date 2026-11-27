# native-console demo — psmux 托管的 CLI 会话管理

验证《多CLI架构升级实施方案》第 4 节 Manager CLI 的可行性。底层会话管理工具为 **psmux**（tmux 3.3.7 的 Windows 移植版，`winget install psmux`）；面板代码本身零第三方依赖，仅需 Python 3.8+（标准库：msvcrt / subprocess / unicodedata）。

**psmux 语义**：psmux server 在后台持有全部会话窗口，与任何窗口、面板、终端彻底解耦——关闭查看窗口、退出管理面板、甚至关掉派发它的终端，都不影响窗口里的进程。本 demo 用一个项目级 psmux 会话 `cli-manager` 承载所有派发：**每次派发 = 该会话里的一个窗口**（窗口名 = 派发ID），交互式 claude 跑在窗口里（`-d` 创建，无可见窗口）。面板 `Enter` 接入 = 先 `select-window` 切到目标窗口，再新开一个控制台窗口跑 `psmux attach`——打开的就是 **claude 自己的原生 TUI 界面**（配色、输入框、边框原样），按键直达，关窗只是断开客户端，claude 毫无感知。

## 快速开始

前置：PATH 中有 `python`（3.8+）、`psmux`（`winget install psmux`）；开真实会话还需 `claude`。

```powershell
cd cli-manager-demo/native-console
python manager.py                # TUI 状态面板
python manager.py --selftest 12  # 无头冒烟（自动开 2 个模拟会话跑完整生命周期）
```

面板按键：

| 按键 | 作用 |
|---|---|
| `↑` / `↓` | 选择会话 |
| `Enter` | 接入会话：真实会话（未终结）= 新控制台窗口 `psmux attach`（claude 自己的界面，在它的输入框里打字即可答复）；真实会话（已终结）= 日志流查看窗口看 result.md；模拟会话 = 日志流查看窗口 |
| `n` | 新开真实 Claude Code 派发（psmux 窗口内运行，无可见窗口） |
| `s` | 新开一个模拟会话 |
| `d` | 终止选中会话（真实会话 = `kill-window`，实证收整棵进程树） |
| `x` | 清理已结束会话记录（真实会话先 `kill-window` 再删目录，防孤儿窗口） |
| `q` | 退出面板（模拟会话终止；真实会话在 psmux server 里继续运行，重开面板即可继续管理） |

建议体验路径：`n` 开真实会话 → 面板观察「启动中 → 运行中」→ 变「等待输入」时 `Enter` 接入 → **在 claude 自己的界面里看到提问并直接打字答复** → 关掉查看窗口，面板状态照样走到「已完成」→ 再 `Enter`（已终结）窗口里看 result.md。

## 文件说明

| 文件 | 职责 |
|---|---|
| `manager.py` | TUI 会话状态面板（运行入口）+ 命令集（dev-start / update / dev-done / dev-stop / --selftest）；轮询 state/output.log 实时刷新；真实会话的底层通道全是 psmux 命令（has-session / new-session / new-window / pipe-pane / select-window / kill-window / list-windows） |
| `pipe-receiver.sh` | pipe-pane 接收端：`exec cat >> "$1"`，把窗口字节流实时追加进 output.log |
| `worker.py` | 模拟开发者 CLI：运行 → 等待批复 → 完成 → 写 result.md；隐藏进程 |
| `attach.py` | 模拟会话的日志流查看窗口（流式 tail output.log + 输入写回 input.queue）；也用于已终结真实会话的 result.md 查看 |
| `common.py` | 会话目录布局（`.cli-manager/sessions/<派发ID>/`）、state 读写、输入队列、PID 探测、气泡提醒 |
| `shot.py` | 诊断辅助（非 demo 本体）：纯 ctypes GDI 截图存 PNG + `keybd_event` 向前台窗口键入文字 |
| `host.py` / `viewer.py` | **未接线的备用形态**（ConPTY 伪控制台宿主 + 自绘查看窗口，2026-11-27 前的形态）：无 psmux 环境时的纯 ctypes 后备方案，当前代码不引用，保留备查 |

运行时目录 `.cli-manager/`（已 gitignore）与实施方案 4.1 节同构：`state` / `output.log` / `input.queue` / `result.md`；真实会话另有 `workspace/` 独立工作目录（prompt.md 在其内）+ `bootstrap.cmd` 启动批处理。state 里真实会话带 `SESSION` / `WINDOW` 两个字段（psmux 会话名与窗口名），无这两个字段的是 ConPTY 时代遗留会话（面板退回宿主 PID 探测判定存活）。

## 机制映射（实施方案 §4.2 → 本 demo）

实施方案按 tmux 语义设计，本 demo 底层就是 psmux 本尊，语义一一对应：

| 实施方案（tmux/psmux） | 本 demo |
|---|---|
| `new-session -d` 项目会话 | `ensure_psmux_session()` 幂等创建会话 `cli-manager`（psmux server 随首条命令自启，初始窗口作会话锚点） |
| `new-window -d -n <派发ID>` 挂 CLI | `psmux new-window -t cli-manager -n <派发ID> -d -- "cmd.exe /c D:/.../bootstrap.cmd"`（claude 是 .cmd shim，须 cmd /c；窗口命令由 PowerShell 解释，正斜杠 D:/ 路径直接可用） |
| `pipe-pane` 捕获输出 | `psmux pipe-pane -t cli-manager:<派发ID> "bash pipe-receiver.sh <output.log>"`，字节流实时落盘（不剥 ANSI——消费方只看 mtime 做静默判断） |
| `send-keys -l` 注入批复 | 两通道等价：原生接入窗口里直接打字（用户主路径，端到端已验证）；外部工具 `psmux send-keys -t cli-manager:<派发ID> -l "文字"` + `Enter`（中文保真已验证） |
| `attach` 接入 | attach 只认会话目标（实证 `-t sess:win` 不落在指定窗口）：先 `select-window -t cli-manager:<派发ID>` 再 `cmd /c start "标题 含空格" psmux attach -t cli-manager`——打开即 claude 原生界面；已开的接入窗口会实时跟随外部 select-window 切换 |
| `kill-window` 终止 | `dev-stop` / 面板 `d` / 面板 `x` 清理三处都走 `kill-window`，实证杀整棵进程树（pane powershell → cmd → claude）无孤儿 |
| `wait` 的窗口存活检查 | 面板每轮一次 `list-windows -F '#{window_name}'`；非终态但窗口消失 = CLI 异常退出 → 落 failed（替代旧 ConPTY 宿主的 child_watch） |
| state 派发目录与轮询语义 | 完全一致（state 文件是完成事实的唯一来源；psmux server 只管终端复用零决策，状态由会话内 claude 经 `manager update / dev-done` 驱动） |

## 冒烟验证记录（2026-11-26，全部通过）

- worker 完整生命周期：启动 → 等待批复 → input.queue 注入中文批复 → 回显「收到批复」→ 写 result.md → state=done → 退出码 0
- attach 双向通道（模拟会话）：对已完成会话流式展示 + 打印 result.md 自动关闭；对等待中会话经 stdin 发送批复，worker 实际收到并完成
- manager `--selftest`：帧渲染、状态实时变化（运行中/等待输入）、提醒标记生成、退出清理（会话终止为 aborted）；psmux 重构后回归通过（2026-11-27）

## 真实 Claude Code 会话（psmux 形态，2026-11-27 端到端验证通过）

`dev-start` 不带 `--sim` 即派发真实 Claude Code：

```powershell
python manager.py dev-start --module backend --task "任务描述"
```

派发流程：创建 `workspace/` 并写入 `prompt.md`（四步协议：状态上报 → 产物 → 原生确认 → 完成汇报）→ `pretrust_claude_dir()` 预置信任 → 确保 psmux 会话存在 → 生成 `bootstrap.cmd`（纯 ASCII + CRLF）→ `new-window`（窗口名 = 派发ID）→ `pipe-pane` 挂 output.log → 写 state（**先开窗后写 state**：面板存活判定以窗口为唯一事实源，state 先行会看到「窗口未建」的假异常）。

实测关键点：

1. claude 是 `.cmd` shim：窗口命令用 `cmd.exe /c D:/.../bootstrap.cmd`；批处理纯 ASCII 规避编码链路，中文上下文由 claude 读 prompt.md 获得。
2. 提示词必须在 `--allowedTools` **之前**：可变参数（`<tools...>`）会贪婪吞掉其后参数。
3. attach 只认会话目标：`psmux attach -t cli-manager:<win>` 不会落在指定窗口——先 `select-window` 再 attach（实证）。
4. `pretrust_claude_dir()` 预置信任仍是硬需求：未信任目录下 claude 卡在信任对话框，不产生任何输出。
5. 终态语义变化：claude 到 `dev-done` 后**窗口不会自动消失**（psmux 无生命周期钩子，也没有旧 ConPTY 宿主的收树逻辑）——用面板 `d` / `x` 或 `dev-stop` 显式 `kill-window`；纯交互式 claude 不会自行退出，放着无害但占资源。
6. 杀树实证：`kill-window` 后 pane powershell → cmd → claude 全灭、无孤儿进程。

端到端（派发ID `dev-backend-20261127-112540`）：`starting → running` → 产物落盘 → `waiting-input`（提问「demo 产物已创建，请回复任意内容确认继续。」）→ 面板 Enter 接入 → **claude 原生界面里看到提问**（截图核对：Write 工具条目、输入框、psmux 绿色状态栏 `1:dev-backend-...*`）→ `psmux send-keys -l "继续"` + `Enter` 送达 → `running（已获确认，收尾中）` → result.md 五节汇报 → `dev-done` → `done`；`dev-stop` kill-window 收树干净（窗口消失、无孤儿进程、output.log 句柄释放）。

## 形态演进（为什么最终是 psmux）

1. 可见窗口（`CREATE_NEW_CONSOLE`）：Windows 上「关掉控制台窗口 = 杀死该控制台进程」不可拦截——实测踩过，用户关窗，会话卡死。✗
2. headless stream-json 桥（`claude -p`）：关窗不死，但查看窗口只能显示翻译后的日志，不是 claude 原生界面。✗
3. ConPTY 伪控制台 + 原生查看窗口（host.py / viewer.py）：关窗不死 + 原生界面兼得，但等于用 ~500 行 ctypes 手搓终端复用层——ConPTY 无服务端屏幕模型，接入重绘要微调尺寸去逼、字节流转发、按键翻译全要自己做。✓（代码保留为无 psmux 环境的备用形态）
4. **psmux（当前形态）**：tmux 语义的原生 Windows 实现——服务端持有屏幕模型，attach 即全量重绘（tmux 天生语义，ConPTY 时代的手搓重绘不再需要）；kill-window 收树；§4.2 的设计直接落地，零自研复用层。✓

## 结论与边界

1. **可行**：会话生命周期、实时状态面板、psmux 原生接入窗口、审批等待与原生界面内答复、完成回报、气泡提醒——全链路成立；真实 Claude Code 以 **psmux 窗口托管 + attach 原生接入**形态端到端跑通（2026-11-27），关窗/关面板不死、可反复接入、重开即全屏（tmux 天生语义）。
2. **通用性**：psmux 托管不限于 claude——任何交互式 CLI 都能以同样方式挂进窗口（bootstrap.cmd 换成对应命令行即可）；纯机器派发场景另有 `claude -p` stream-json 探索结论备用（`--verbose` 硬性要求、回合后保活等 stdin、关 stdin 干净退出）。
3. 已知边界：`--permission-mode acceptEdits` 使文件写入免审批以保证后台会话可推进；若要求全部操作走人工审批，去掉该参数即可，代价是批复前可能多一轮权限等待。面板对真实会话零生命周期钩子——`dev-done` 后窗口残留，显式 `d` / `x` / `dev-stop` 收掉。
