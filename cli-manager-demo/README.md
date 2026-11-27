# cli-manager-demo

CLI 管理能力（实施方案第 4 节 Manager CLI）的可行性验证 demo。

| 内容 | 说明 |
|---|---|
| `native-console/` | **psmux 托管形态**（tmux 3.3.7 Windows 移植版）：TUI 会话状态面板 + **真实 Claude Code 后台会话**（psmux server 持有会话窗口，关窗/关面板不死；Enter 接入即 claude 原生界面，2026-11-27 端到端验证通过），见其 README.md |

注：实施方案 §17 引用的 psmux 探针证据（四轮机制探针 + 端到端 demo）未随仓库保留；当前目录内容为 native-console demo。
