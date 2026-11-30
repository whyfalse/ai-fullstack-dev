# 多 CLI 架构升级实施方案（Manager / Orchestrator / Developer）

> 需求来源：`项目升级.md`（目标架构与核心约束）。
> 本方案基于仓库真实实现盘点（非 README 推测），已与用户确认 4 项关键决策与 1 项形态迁移裁定（见第 0 节）。
> 实施对象：本仓库的**模板源**（Agent / skills / SKILL.md / 升级流程），经初始化与升级流程传导到各项目。

---

## 0. 决策记录（已确认）

| # | 决策点 | 结论 |
|---|--------|------|
| 1 | Orchestrator 与现有角色对应 | **项目经理 Agent 升级为 Orchestrator**（唯一 AI 入口）；需求分析师、架构师、测试者**保留为 Orchestrator 会话内子代理**（只操作 manager 空间文件，无需独立目录）；仅开发者从"会话内子代理"升级为"独立 CLI" |
| 2 | Manager CLI 形态 | **轻量 bash 管理脚本**（单文件 `manager`，随模板安装到项目根），封装全部 psmux 操作；Manager 保持零决策，路径与命令由 Orchestrator 在请求参数中给出，脚本不解析 modules.json / setting.local.json（2026-11-30 形态迁移为 Python 单文件，见第 5 行） |
| 3 | 完成事件回传 | **后台等待任务**：Orchestrator 派发后以后台 Bash 运行 `manager.py wait <派发ID>`；开发者 CLI 按规范在完成时执行 `manager.py dev-done` 发信号；等待任务完成即自动通知 Orchestrator 会话继续编排（等价现有"后台派发、完成即通知"体验） |
| 4 | 工具与平台范围 | **通用多工具**：开发者 CLI 可为任意 AI CLI（claude / codex / gemini / …），监控采用 psmux 通用信号（活动 / 静默 / 铃振），**不依赖任何 CLI 专属 hooks**；Orchestrator 与 Manager 依赖 Claude Code + psmux（Windows） |
| 5 | Manager 形态迁移（2026-11-30，用户裁定） | **Python 单文件 `manager.py`（TUI 面板 + 命令集）**，蓝本 `cli-manager-demo/native-console/`；命令语义 / state 布局 / 退出码族 / 无钩子设计全保留，新增 `view` 命令、目录预信任与面板崩溃兜底；运行前提新增 Python 3.8+。详见 §17.3 |

---

## 1. 目标架构总览

```
┌─────────────────────────── 用户 ───────────────────────────┐
│                                                            │
│  日常交互（唯一 AI 入口）        按提醒切换、原生审批         │
└──────────┬──────────────────────────┬──────────────────────┘
           ▼                          ▼
┌─────────────────────┐     提醒（哪个CLI需要关注） ┌──────────────────┐
│  Orchestrator CLI   │◀─────────────────────────│   Manager CLI    │
│  (Claude Code)      │   启动请求(manager.py)     │ (manager.py +    │
│  运行于 manager 目录 │─────────────────────────▶│  psmux server)   │
│                     │                          └───┬──────────┬───┘
│  会话内子代理：      │            psmux new-window │          │
│  · 需求分析师(前台)  │                          ▼          ▼
│  · 架构师(前台)      │                 ┌──────────┐  ┌──────────┐
│  · 测试者(按需)      │                 │前端开发CLI│  │后端开发CLI│
└─────────────────────┘                 │(任意工具) │  │(任意工具) │
                                        │cwd=前端仓│  │cwd=后端仓 │
                                        └────┬─────┘  └────┬─────┘
                                             │   dev-done   │
                                             └──────┬───────┘
                                                    ▼
                          .cli-manager/dispatch/<派发ID>/  (状态与结果文件)
```

三个组成部分：

1. **Manager CLI**：`manager.py`（Python 单文件：TUI 面板 + 命令集）+ psmux server。用户在项目管理目录执行 `python manager.py start` 启动（或无参数进入面板）；负责全部 CLI 进程生命周期（启动/销毁/切换/状态/监控/提醒），不做任何 AI 决策。
2. **Orchestrator Agent**：`python manager.py start` 自动拉起的 Claude Code 会话，运行于项目管理目录。唯一 AI 交互入口；负责需求理解、流程编排、子代理派发（分析/架构/测试）、向 Manager 请求启动开发者 CLI、跟踪进度、汇总反馈。
3. **Developer CLI**：任意 AI CLI，各自运行于对应业务代码仓目录（psmux 独立窗口）。读取 manager 空间统一维护的 Agent/Rules/Skills（跨目录 Read，零框架不变），原生处理自己的审批交互，完成时执行 `python manager.py dev-done` 汇报。

---

## 2. 现状盘点：保留 / 调整 / 废止

| 现有机制（真实实现） | 去向 | 说明 |
|---|---|---|
| 双空间架构（manager 空间持全部框架产物；代码仓零框架） | **保留** | 开发者 CLI 改为在代码仓运行后，规范改为跨目录 Read 加载（绝对路径），代码仓仍零框架 |
| `setting.local.json` 唯一纽带 + `modules.json` 注册表 | **保留（小幅扩展）** | `setting.local.json` 每模块增加 `cliCommand` 字段（本机开发者 CLI 启动命令，属个人配置，不入库，位置合理） |
| 契约先行、两层标识（变更ID/任务编号）、模块映射、DB change-log | **保留不动** | 与运行位置无关，全部沿用 |
| 看板 `dev-tasks/<moduleId>.md` + 断点标记 | **保留不动** | 继续作为任务状态持久层与中断恢复依据 |
| 需求分析师 / 架构师 / 测试者 Agent | **保留不动** | 仍为会话内子代理（前台派发 + GATE 往返机制原样保留） |
| 项目经理 Agent（`项目经理Agent.md`） | **重写并改名为编排者 Agent（`编排者Agent.md`，name: orchestrator）** | 职责升级：开发阶段从"会话内后台子代理派发"改为"manager 命令派发 + 后台等待" |
| 开发者 Agent（`common-ai-space/agents/开发者Agent.md`） | **重写** | 运行环境反转：从"运行于项目管理目录、目标是另一个仓"改为"运行于目标仓、经绝对路径访问 manager 空间"；GATE 改为原生交互；增加 dev-done 汇报 |
| project-orchestration 派发通道（仅会话内子代理；禁止独立 CLI 进程、禁止 prompt/result 文件、禁止轮询） | **拆为两轨** | 分析/架构/测试轨：会话内子代理，全部禁令继续有效。开发轨：独立 CLI 进程 + 派发提示词/结果文件 + `manager.py wait` 后台等待——旧禁令在此轨**废止**（文件通道正是跨进程任务信息的载体，符合目标方案"传递启动提示词和任务信息"） |
| 开发者 GATE（编码清单确认/契约违反上报）经项目经理中转批复 | **废止** | 开发者 CLI 内直接向用户原生提问并等待；Orchestrator 不转发、不代批、不回传 |
| 中断恢复（冷启动重派） | **机制保留，对象更换** | 重派对象从"会话内子代理"变为"manager.py dev-start 重启开发者 CLI"；存活窗口只重挂等待，不重启 |
| 手动模式（用户直接调用各 Agent） | **保留** | 开发者手动模式改为：用户自行在代码仓启动 CLI 并让其 Read 开发者 Agent 定义 |

---

## 3. 职责划分

### 3.1 Manager CLI（manager.py：TUI 面板 + 命令集，封装 psmux）

**做**：
- `start`：启动 psmux session、拉起 Orchestrator 窗口、attach 终端。
- 开发者 CLI 生命周期：`dev-start`（在指定目录以指定命令启动）、`dev-stop`（销毁）、`attach`（切换进入）。
- `status`：汇总所有 CLI 窗口存活状态、任务状态、静默时长。
- 监控与提醒：`watch` 静默看护（轮询 output.log）→ Windows 气泡通知 + psmux 状态栏消息；只提示"哪个 CLI 需要关注"，不含审批内容。
- 等待与信号：`wait`（阻塞至某派发完成/失败）、`dev-done`（接收开发者完成信号）。
- **TUI 面板**（无参数启动）：编排者窗口 + 全部派发的可视化监控台（选择 / 接入 / 终止 / 清理 / 日志查看），兼崩溃兜底。

**不做**：不解析业务配置（modules.json / setting.local.json / 看板），不做任何开发决策，不与用户进行 AI 交互，不转发审批内容。

### 3.2 Orchestrator Agent（编排者，Claude Code 会话）

**做**：
- 唯一 AI 交互入口：接收用户需求、意图识别（新需求全流程 / 恢复 / 指定重跑，沿用现有三入口）。
- 会话内子代理派发：需求分析师、架构师（前台阻塞）；测试者（用户按需触发时前台派发）。
- 开发阶段编排：读看板确定派发范围 → 读 `setting.local.json` 解析各模块 `projectPath` 与 `cliCommand` → 撰写各模块派发提示词文件 → 逐模块调用 `python manager.py dev-start` → 为每模块启动一个后台 `python manager.py wait`。
- 跟踪与推进：任一等待返回即记录该模块完成并读其结果摘要；全部完成输出总结；失败走 GATE(缺陷处置) 呈现用户。
- 中断恢复冷启动（见第 11 节）。
- 每阶段进度摘要、最终总结（沿用现有输出规范）。

**不做**：不直接操作 psmux（一切进程操作经 manager 命令请求）；不转发/代理开发者 CLI 的审批；不复核开发者产物（信任 dev-done 结果摘要，沿用"信任子代理返回"原则）；不改契约、不写看板（权限边界沿用，仅新增 `.cli-manager/` 下派发提示词文件的写入，这是编排者唯一的文件写入点）。

### 3.3 Developer CLI（任意 AI CLI，运行于业务代码仓）

**做**：
- 接收启动提示词（含任务三元组、必读清单绝对路径、派发ID）。
- 跨目录 Read 加载统一规范：开发者 Agent 定义、task-driven-dev、dev-thinking 端文件、manager 空间契约/看板、目标仓自身行为约束文件。
- 按任务执行开发；**原生**处理自己的一切审批与人工确认（向用户直接提问并等待）。
- 按现有规范维护自己模块的看板状态与断点标记。
- 完成时：完成摘要写入结果文件 → 执行 `python manager.py dev-done --dispatch <派发ID>`。

**不做**：不改变工作目录（始终在业务仓）；不写 `requirements/`、`architecture/`；不改契约（契约违反原地上报用户）；不与其他 CLI 通信。

---

## 4. Manager CLI 设计（manager.py：TUI 面板 + 命令集）

> 形态沿革：P1-P4 落地阶段为 bash 单文件脚本；2026-11-30 经用户裁定迁移为 **Python 单文件 `manager.py`**（同一文件承载 TUI 面板与全部命令，蓝本 `cli-manager-demo/native-console/`），原 bash `manager` 从模板源移除。**命令语义、state 布局、退出码族、无钩子设计全部原样保留**（迁移红线清单见 §17.3），本节按迁移后形态描述。

### 4.1 安装与运行时布局

- 脚本位置：项目管理目录根 `manager.py`（Python 单文件，UTF-8，仅标准库）。由初始化流程从模板源 `init-templates/manager脚本模板/manager.py` 复制生成。
- 运行前提：psmux（进程编排）、Git Bash（run-shell / pipe-pane 命令经 psmux 服务器继承的 Git Bash 解释，路径须 `D:/` 形态）、**Python 3.8+**、Claude Code（仅编排者窗口需要；开发者 CLI 可为任意 AI CLI）。
- 终端适用性：**TUI 面板须在 PowerShell / cmd 等真实控制台运行**（mintty 管道形态下 msvcrt 不可用，脚本以 isatty 守卫拒绝并提示换终端）；命令子命令任意终端可用。
- psmux session 名 = 项目目录名（非 ASCII 时回退 `cli-manager-<路径 md5 前6位>`，避免多个中文目录项目共用固定名互相污染）；窗口命名：`orchestrator`、`<moduleId>`（每模块同时最多一个开发窗口，由编排状态机"逐变更推进、变更内模块并行"保证）。
- 运行时目录 `.cli-manager/`（初始化时加入 `.gitignore`，不入库）：
  ```
  .cli-manager/
  ├── pipe-receiver.sh           # pipe-pane 接收端（manager.py start 自动生成）
  ├── orchestrator-bootstrap.cmd # 编排者窗口引导批处理（manager.py start 自动生成）
  └── dispatch/<派发ID>/
      ├── state        # key=value：STATUS/MODULE/TASK/WINDOW/DISPATCH/STARTED/ALERTED/RESULT/NOTE
      ├── prompt.md    # 完整任务上下文（dev-start 从暂存文件复制并替换 <派发ID> 占位符）
      ├── result.md    # 开发者写入的完成摘要（dev-done 的 --result-file 指向此）
      ├── output.log   # pipe-pane 捕获的窗口输出流（静默看护的数据源）
      └── bootstrap.cmd # dev-start 生成：cwd=业务仓 + 派发环境变量 + CLI 启动命令（cmd.exe /c + 8.3 短路径）
  ```
  派发提示词由 Orchestrator 写入暂存文件 `.cli-manager/dispatch/prompt-<moduleId>.md`（含 `<派发ID>` 占位符）——这是编排者唯一的文件写入点；`dev-start --prompt-file` 将其复制为派发目录 prompt.md 并替换占位符。
- 派发ID 格式：`dev-<moduleId>-<YYYYMMDD>-<HHmmss>`（纯 ASCII，规避中文通道名问题）。

### 4.2 命令集与 TUI 面板

命令集（调用形态 `python manager.py <子命令>`；`--selftest <秒>` 为面板无头渲染模式，不读键、到时自动退，供冒烟验证）：

| 命令 | 调用方 | 作用 |
|---|---|---|
| `start` | 用户 | 幂等：确保 psmux server 与 session 存在（不存在则两步建会话 `new-session -d -s <项目名> -c <manager目录>`——new-session 不接受窗口命令，先建默认窗口再补建、随后清理默认初始窗口）；`orchestrator` 窗口不存在则创建（见 4.4）；配置状态栏；最后 attach（`--no-attach` 仅就绪不接入，供无头验证）。已存在则只 attach |
| `status` | 用户 / Orchestrator | 输出表：窗口 / 模块 / 任务 / 派发ID / 状态(running/waiting-input/done/failed/aborted) / 窗口存活 / 静默秒数 |
| `attach <orchestrator\|moduleId>` | 用户 | 将当前 attached 客户端切到对应窗口（`select-window -t <session>:<name>`）；psmux 客户端外则新开 attach |
| `dev-start --module <id> --repo <绝对路径> --cmd "<CLI启动命令>" --prompt-file <绝对路径> --task <任务编号>` | Orchestrator | 校验同模块窗口不存在（存在则报错退出，由 Orchestrator 处置）→ 生成派发ID、复制 prompt.md 并替换 `<派发ID>` 占位符 → **先开窗后写 state**（反序会把"窗口未建"误判为崩溃）→ 生成派发目录 `bootstrap.cmd`（`cd /d <repo>` → `set` 派发环境变量 → 清除 `NoDefaultCurrentDirectoryInExePath` → `<CLI启动命令> "<引导提示>"`）→ `psmux new-window -t <session> -n <moduleId> -c <repoPath> -d -- "cmd.exe /c <bootstrap.cmd 的 8.3 短路径>"`（单字符串、无引号参数——实证唯一可靠形态）→ `psmux pipe-pane -t <窗口> "bash <pipe-receiver的D:/路径> <派发目录>/output.log"` 捕获输出流 → 后台拉起 `watch`（Python 子进程，CREATE_NO_WINDOW）→ stdout 输出派发ID |
| `dev-done --dispatch <派发ID> [--result-file <绝对路径>]` | 开发者 CLI（在业务仓内以绝对路径调用：`python "<managerPath>/manager.py" dev-done ...`） | 校验 state 存在且 STATUS=running\|waiting-input → 写 STATUS=done、RESULT → `psmux wait-for -S <派发ID>` 发信号 → 气泡通知用户"模块 X 任务完成" |
| `wait --dispatch <派发ID> [--timeout <秒>]` | Orchestrator（后台 Bash） | 1 秒轮询循环：查 state（done/failed/aborted → 返回对应退出码并打印 result 摘要路径）；STATUS=running 且窗口已从 `list-windows` 消失 → 置 STATUS=failed（附 NOTE）后返回**崩溃**（CLI 未写完成状态即退出，实证可靠，demo T4）。退出码：0=done，1=failed/aborted，2=崩溃，3=state 丢失，4=超时。（实证：psmux `wait-for` 无超时阻塞形态，轮询为准；state 文件是完成事实的唯一来源） |
| `dev-stop --module <id>` | 用户 / Orchestrator | state 先置 aborted（反序会留毫秒级竞态——等待方把用户主动终止误判为崩溃）→ 发信号 → `psmux kill-window`（wait 方按 abort 收敛） |
| `stop` | 用户 | confirm-after 提示后杀整个 session |
| `watch --dispatch <派发ID> [--silence <秒>]` | manager 自身（dev-start 后台拉起） | 静默看护双判据（实证：alert-silence/alert-activity/alert-bell 钩子均不触发、monitor-silence 选项不存在）：① 轮询 output.log 修改时间，真静默超阈值（默认 180s，环境变量 `CLI_MANAGER_SILENCE` 可调）且 STATUS=running 且未 ALERTED → 标记 waiting-input、ALERTED=1 → 气泡提醒"模块 X 已静默 N 秒，可能在等待你的输入/审批（python manager.py attach <id>）"；② capture-pane 周期扫描窗口屏幕的原生确认提示签名，权限确认等待（spinner 动画使日志持续更新、①永不触发）持续在场超阈值同样告警；恢复活动或提示离场自动消警 |
| `view <派发ID>` | 用户（面板 Enter 终态行自动调用） | 只读日志流查看：0.3s 轮询 output.log 增量打印 + 状态迁移提示；进入终态时打印 result.md 并停留等回车再关窗（面板从新控制台窗口拉起 view，直接退出窗口会一闪而过、日志与报错均不可读；无输入通道，真实 CLI 的交互输入走 attach） |

零决策原则：`dev-start` 的 `--repo` 与 `--cmd` 均由 Orchestrator 解析 `setting.local.json` 后传入；脚本本身不读任何业务 JSON。

**TUI 面板**（无参数启动 `python manager.py`）：

- 0.5 秒刷新循环：msvcrt 轮询按键 + VT 转义序列整帧重绘；行模型 = **编排者行 + 全部派发目录行**（按 STARTED 排序，含历史终态行，与 status 一致）；列：派发ID / 模块 / 任务 / 状态（着色：running 绿 / waiting-input 黄 / done 青 / failed 红 / aborted 灰）/ 窗口存活 / 静默秒。
- 按键：`↑↓` 选择、`Enter` 接入、`d` 终止选中派发（等价 dev-stop）、`x` 清理选中派发目录（含 result.md，不可恢复）、`q` 退出面板（仅退出面板本身，窗口与会话照跑）。**不设手工派发键**（demo 的 n/s 已舍弃）：派发是编排者职责，面板定位为监控/运维台。
- `Enter` 双分支：非终态且窗口存活 → `select-window` + 新控制台窗口 `psmux attach` 接入；终态 → 新控制台窗口跑 `python manager.py view <派发ID>` 查看日志流（打印 result.md 后停留等回车，窗口不闪退）。编排者行 → 接入编排者窗口；**未运行时 Enter 直接以 start 幂等核心拉起再接入**（面板是运维台，start 零决策；拉起的编排者执行冷启动恢复）。选中行整行反显（状态列为反显+颜色叠加的 SGR 组合；颜色转义不参与宽度计算，避免高亮条短缺/截断花屏）。
- **崩溃兜底**：刷新时发现非终态派发的窗口从 `list-windows` 消失 → 面板置 STATUS=failed（附 NOTE）+ 气泡；与 `wait` 的崩溃检测**幂等共存**（双方均先查终态，先落终态者生效；dev-stop 的"先 aborted 后杀窗"顺序保证用户主动终止不被误判）。
- 终端要求见 4.1（PowerShell / cmd；mintty 拒绝启动并提示）。

### 4.3 引导提示（bootstrap prompt）

实证（psmux 3.3.7，P2 冒烟复核）：窗口命令经 PowerShell 解释，仅"单字符串 + 无引号参数"形态可靠，嵌套引号会使 PowerShell 5.1 参数重引号失效；`-e` 环境注入不生效；`new-session` 的命令参数走 CreateProcessW 直接引号包装、不接受窗口命令（两步建会话）。因此 dev-start 为每个派发生成 `bootstrap.cmd`（`cd /d <repo>` → `set` 派发环境变量 → 清除 `NoDefaultCurrentDirectoryInExePath` → `<CLI启动命令> "<引导提示>"`），窗口命令固定为 `cmd.exe /c <bootstrap.cmd 的 8.3 短路径>`（短路径免疫空格；Python 经 ctypes `GetShortPathNameW` 获取，禁用 8.3 的卷上退化为原路径并沿用含空格局限）。引导提示为英文短文本（规避 argv 转义、长度与编码问题，中文一律走文件通道）：

```
Read the file '<promptFile绝对路径>' and follow its instructions strictly.
Dispatch ID: <派发ID>. The instructions are in Chinese; work in Chinese.
```

完整任务上下文（新版统一派发模板，见第 7 节）都在 prompt.md 内，由开发者 CLI 自行读取——任何支持"读文件 + 执行任务"的 AI CLI 均可接入。中文经 prompt.md 文件通道实证 UTF-8 完整保真；编排者在暂存提示词中留 `<派发ID>` 占位符，dev-start 复制后替换为真实值，开发者读到的 prompt.md 即含可执行的 dev-done 命令。

**目录预信任（pretrust）**：`start` 与 `dev-start` 在拉起 Claude Code 窗口前（编排者=项目管理目录；开发者=cliCommand 以 claude 启动时的业务仓目录），编辑 `~/.claude.json` 的 `projects.<目录>` 条目（正反斜杠双写法）置 `hasTrustDialogAccepted/hasCompletedProjectOnboarding=true`（临时文件 + 原子替换写回），消除 Claude Code 首跑信任对话框摩擦；目录已信任则跳过。

### 4.4 Orchestrator 窗口拉起

`start` 创建 orchestrator 窗口：生成 `.cli-manager/orchestrator-bootstrap.cmd`（两行：`cd /d <manager目录>` + `claude "<启动提示>"`），窗口命令与开发者窗口同形态：

```
psmux new-window -t <session> -n orchestrator -c <manager目录> -d -- "cmd.exe /c <orchestrator-bootstrap.cmd 的 8.3 短路径>"
```

（单字符串形态；中文 argv 经 PowerShell→CLI 链路 P2 冒烟实测保真，无需 send-keys 降级；创建前对项目管理目录执行 pretrust，见 4.3。）

启动提示（短文本）：`你是本项目的编排者（Orchestrator）。先 Read '<manager目录>/.claude/agents/orchestrator.md' 并严格遵循；随后按其中的中断恢复流程检查是否有待恢复任务，无则向用户问好并等待需求。`

（Claude Code 主会话 cwd = manager 目录，自动加载项目 CLAUDE.md/README 上下文；编排者 Agent 定义文件按 init 时实际生成的位置写入提示。）

### 4.5 监控与崩溃检测（实施修正：无钩子设计）

实施修正（P2 冒烟，2026-11-27）：pane-died 钩子事件在 manager 的 cmd.exe 窗口形态下经对照实验**不触发**——钩子注册正确（`show-hooks` 确认）、直调 `run-shell` 命令形态正常、CLI 自然退出与 `kill-window` 双路均无事件。结论：manager **不注册任何钩子**；静默看护由 `watch` 轮询 output.log 实现（dev-start 以 Python 子进程 CREATE_NO_WINDOW 自拉起，不再依赖 nohup bash），崩溃判定与失败气泡由 `wait` 的窗口存活轮询（1 秒）承担。原设计的 `_on-pane-died`（事件记录 + 唤醒加速）随之移除。

实证修正（2026-11-26 四轮探针 + 端到端 demo，证据与可运行复现见 `cli-manager-demo/`；2026-11-27 P2 冒烟复核）：

- `alert-silence` / `alert-activity` / `alert-bell` 钩子均不触发（分离会话下），`monitor-silence` 窗口选项不存在——静默看护改由 `watch` 轮询 output.log 实现（见 4.2）。
- cmd.exe 裸名解析被禁：psmux 进程链继承 MSYS 的 `NoDefaultCurrentDirectoryInExePath`（安全默认），cwd 内 .cmd/.exe 不再按名解析（实证 9009）——dev-start 的 bootstrap 先 `set "NoDefaultCurrentDirectoryInExePath=" ` 清除，仓库目录内、不在 PATH 的本地 CLI 方可裸名启动。
- **双解释器路径规则**（最重要操作约束）：窗口命令经 PowerShell 解释（唯一可靠形态 = 单字符串无引号参数 + `cmd.exe /c <bootstrap.cmd>`，8.3 短路径规避空格）；run-shell / pipe-pane 命令经 psmux 服务器继承的 Git Bash 解释（脚本路径须用 `D:/...`）。manager.py 内部统一封装路径换算。
- `wait-for` 通道名 = 派发ID（纯 ASCII），信号仅作唤醒加速；state 文件是完成事实的唯一来源，`wait` 以 1 秒轮询为准，规避信号一次性消费的竞态。
- 陷阱备忘：`capture-pane` 对已销毁窗口名会**静默回退到当前窗口**（不报错；P4 曾因漏 `-t` 抓到无关会话画面）——每条 psmux 命令必须带 `-t`；窗格首行混有 PowerShell 标题与转义序列（不影响 grep）。
- **静默看护双判据（2026-11-30 补强；P4 实证 + 试点 2h 停滞零提醒教训）**：① 真静默——提问式门禁（AskUserQuestion）等待与 CLI 挂起使 output.log 超阈值无更新 → 正常触发；② 原生确认提示在场——Claude Code 工具权限确认等待期间 spinner 持续动画、output.log 持续更新永不静默，①永不触发，故以 capture-pane 周期扫描窗口屏幕确认提示签名（屏幕实况是地面真相），持续在场超阈值同样触发。提示离场或恢复活动自动消警；其他 AI CLI 确认提示无已知签名，此类等待退化为仅判据①。
- **崩溃检测双通道幂等**：`wait` 轮询与 TUI 面板刷新循环都执行"非终态 + 窗口消失 → 置 failed"，先落终态者生效，语义一致（均路由 GATE 缺陷处置）；`dev-stop` 先置 aborted 后杀窗，保证用户主动终止不被误判。

### 4.6 提醒与面板

- Windows 气泡通知：PowerShell（`System.Windows.Forms.NotifyIcon` balloon tip，无第三方依赖）；标题与正文经环境变量 `NT_TITLE/NT_MSG` 传递（中文经环境变量通道保真）；`start` 检测 psmux 缺失时同样以气泡+终端提示。
- psmux 状态栏：status-left 显示项目名，status-right 显示提示文案（如 `python manager.py status | attach <模块>`）与时间；`display-message` 用于 attach 状态下的事件横幅。
- 提醒内容只含"哪个 CLI 需要关注 + 切换命令"，**不包含审批问题内容**（符合核心原则）。
- TUI 面板（见 4.2）是提醒之外的常驻监控入口：状态着色、静默秒、Enter 一键接入。

---

## 5. Orchestrator 设计

### 5.1 Agent 定义（由 `项目经理Agent.md` 重写而来）

- 文件：`dev-manager-ai-space/agents/编排者Agent.md`，`name: orchestrator`，`required-skills: [project-orchestration]`（沿用）。
- 保留：意图识别三入口、只调度不决策、信任子代理返回、上下文纪律、GATE 原样呈现不代批。
- 调整：
  - "零文件写入"放宽为"除 `.cli-manager/dispatch/prompt-<moduleId>.md` 派发提示词暂存文件外零文件写入"（派发提示词是 CLI 派发轨的必要载体；dev-start 复制进派发目录并替换占位符）。
  - 开发阶段流程改为：读看板任务行（确定派发范围，沿用）→ Read `setting.local.json` 取各模块 `projectPath`/`cliCommand` → 逐模块写 prompt.md 暂存文件 → 逐模块 Bash 调用 `python manager.py dev-start ...`（前台快速返回，拿到派发ID）→ 逐模块以**后台 Bash** 启动 `python manager.py wait --dispatch <派发ID>`。
  - 每个后台等待完成即收到通知（Claude Code 后台任务完成即通知）：读该模块 result.md 摘要、记录完成；全部模块完成 → 输出总结（含前端模块的"需人工浏览器验证项"清单，来自各 result.md）；任一失败（退出码非 0）→ GATE(缺陷处置) 呈现用户（重试=重新 dev-start 重派 / 人工介入 / 终止=dev-stop）。
  - 开发期间开发者 CLI 的门禁与审批**不进入 Orchestrator 视野**：等待任务持续挂起直到开发者最终 dev-done 或失败。Orchestrator 不因"长时间未完成"主动打扰用户（Manager 的静默提醒已覆盖"需要用户关注"场景）。
  - 总结后按用户意愿调用 `python manager.py dev-stop` 清理已完成窗口（默认保留供用户查看摘要，问一句再清）。

### 5.2 会话内子代理轨（不变，摘录确认）

- 需求分析师、架构师：前台派发阻塞等待，GATE 往返（呈现用户批复 → 续接/重派兜底），完成摘要直达会话——全部沿用现有 project-orchestration 规范。
- 测试者：用户手动触发时由 Orchestrator 前台派发，流程不变。

### 5.3 编排状态机（更新版）

| 当前状态 | 事件 | 动作 | 下一状态 |
|---|---|---|---|
| 初始 | 用户输入需求 | 派发需求分析师子代理（前台） | 需求分析中 |
| 需求分析中 | 子代理返回 GATE | 呈现用户、收集批复、续接 | 需求分析中 |
| 需求分析中 | 子代理返回完成摘要 | 派发架构师子代理（前台，附模块清单） | 架构设计中 |
| 架构设计中 | 子代理返回 GATE（设计确认等） | 门禁往返 | 架构设计中 |
| 架构设计中 | 子代理返回完成摘要 | 读看板新增任务行（确定派发范围与各模块 projectPath/cliCommand） | 任务就绪 |
| 任务就绪 | 任务行状态=todo | 逐模块：写 prompt.md 暂存 → `python manager.py dev-start` → 后台 `python manager.py wait`；全部派发后向用户输出"已启动 N 个开发者 CLI"并结束本轮回复 | 开发中（挂起等待） |
| 开发中 | 某后台 wait 返回 done | 记录该模块完成、读 result.md；若全部完成 → 输出总结（测试环节建议） | 全部完成→结束；否则仍为开发中 |
| 开发中 | 某后台 wait 返回 failed/aborted | GATE(缺陷处置) 呈现用户；同变更其余模块的后续动作暂停（沿用失败传播规则：不新增派发，已在跑的等待保留） | 门禁等待 |
| 门禁等待 | 用户批复 | 按批复执行：重试（重新 dev-start 该模块，恢复提示）/ 终止（dev-stop + 取消等待）/ 人工介入后继续 | 对应状态 |

推进单位不变：以单个变更ID 为单位，逐变更执行"任务就绪 → 开发"循环；变更内全部模块并行、每模块一个独立 CLI 窗口与一个后台等待。

---

## 6. Developer CLI 设计

### 6.1 启动与运行

- 运行目录：`setting.local.json` 的 `modules.<id>.projectPath`（psmux new-window -c 指定，CLI 进程的工作目录即业务仓，**不改变**）。
- CLI 命令：`setting.local.json` 的 `modules.<id>.cliCommand`（个人配置；默认 `claude --settings <manager目录>/.claude/dev-cli-settings.json`，init 时生成；其他工具如 `codex`、`gemini` 由用户自填，含各自需要的启动参数）。
- Claude Code 模块的 `dev-cli-settings.json`（init 生成，放 manager 空间 `.claude/` 下）：`permissions.additionalDirectories = [<manager目录>]`（允许跨目录读规范/契约/看板）+ 危险命令 deny 规则（沿用现有 deny 清单）。其他工具的跨目录读授权由各自原生机制处理（首次读取会有一次授权确认，属预期行为，开发者 CLI 保留原生交互）。

### 6.2 开发者 Agent 定义重写要点（`common-ai-space/agents/开发者Agent.md`）

- 运行环境反转：**你运行在目标代码仓目录**；`<devManagerPath>` 不再是当前工作目录，而是派发提示/设置文件给出的绝对路径；看板、契约、技能均以绝对路径 Read。
- 必读清单（绝对路径）：目标仓行为约束文件、`<devManagerPath>` 下技能目录的 task-driven-dev 与 dev-thinking 端文件、开发者 Agent 定义本身（init 生成的 `<moduleId>-developer`，引导提示指示先读）。
- 调用模式：
  - **派遣模式**（manager 引导提示进入）：任务三元组来自 prompt.md；遇需人工决策点（编码清单确认、契约违反上报等）→ **直接向用户提问并等待答复**（原生交互，替代原 GATE 段落机制；提问前照旧在看板写断点标记）；批复后从断点继续。
  - **手动模式**（用户自行在业务仓启动 CLI）：用户提示中给出任务或让开发者列看板 todo 任务；确认点同样直接与用户交互。
- 完成汇报（两模式通用，派遣模式必填）：完成摘要（完成了什么/修改了哪些文件/结论/需人工浏览器验证项/建议下一步）写入 `<manager目录>/.cli-manager/dispatch/<派发ID>/result.md` → 执行 `python "<manager目录>/manager.py" dev-done --dispatch <派发ID> --result-file <result.md绝对路径>`。
- 开发流程七步、契约纪律、dev-thinking 自检等章节**原样保留**（仅路径表述从"当前目录"改为"<devManagerPath> 绝对路径"）。

### 6.3 task-driven-dev 技能调整

- 第 1 步：`devManagerPath` 来源改为"派发提示给出（派遣模式）或读 setting.local.json 反查（手动模式，用户给出 manager 目录）"。
- 第 6 步（完成）：新增"写 result.md + 执行 python manager.py dev-done"两动作；状态列 `done` 仍由开发者写入。
- 断点标记规则保留（写于输出提问前、续跑时清除）——它是中断恢复的唯一持久依据。
- "派遣模式补充"章节：门禁批复来源改为"用户在本 CLI 会话内的直接答复"。

---

## 7. 新版统一派发模板（写入 prompt.md，由 Orchestrator 生成）

```text
[派遣模式] 你由编排者（Orchestrator）派发，本提示已包含全部上下文。
项目管理目录: <devManagerPath 绝对路径>
你的运行目录: <repoPath 绝对路径>（模块 <moduleId>，你已在该目录中运行）
本次任务: 任务编号 <X> | 关联的变更 <变更ID> | 所属模块 <模块>
开工前必读（Read 并严格遵循）:
  - <repoPath> 下的行为约束文件（rules、根部 AI 约束文件等）
  - <devManagerPath> 下生成的开发者 Agent 定义（<moduleId>-developer）
  - <devManagerPath> 技能目录下 task-driven-dev/SKILL.md 与 dev-thinking/<模块类型>.md
    （dev-thinking/SKILL.md 通用原则按需查阅）
  - <devManagerPath>/architecture/module/<模块>/change-log/<变更ID尾段>.md
遇到需人工决策的点（编码清单确认、契约违反上报等）: 直接向用户提问并等待答复，
  提问前先在看板本任务行备注写入断点标记；不要自行决策。
任务完成时（必做）:
  1. 将完成摘要（完成了什么/修改了哪些文件/结论/需人工浏览器验证项/建议下一步）
     写入 <devManagerPath>/.cli-manager/dispatch/<派发ID>/result.md
  2. 执行: python "<devManagerPath>/manager.py" dev-done --dispatch <派发ID> \
       --result-file <devManagerPath>/.cli-manager/dispatch/<派发ID>/result.md
已完成步骤: <摘要（重派恢复时）>
```

与旧模板的差异：增加"你的运行目录"（声明 cwd）；"门禁批复记录/输出 GATE 后结束"替换为原生提问指令；新增完成汇报两步；`<devManagerPath>` 语义从"当前工作目录"变为绝对路径。

---

## 8. 完整工作流（对应 项目升级.md 十步）

1. 用户进入项目管理目录，执行 `python manager.py start`（psmux session + orchestrator 窗口 + attach；日常也可无参数进入面板监控）。
2. Orchestrator（Claude Code）读取自身 Agent 定义，执行中断恢复检查；无恢复项则等待用户输入。
3. 用户在 Orchestrator 窗口输入需求。
4. Orchestrator 意图识别 → 前台派发需求分析师子代理 → GATE 往返 → 前台派发架构师子代理 → GATE 往返（均与现状一致）。
5. 不需要开发者 CLI 的工作（纯文档、测试执行等）：Orchestrator 直接组织其他子代理完成（现状能力保留）。
6. 需要业务代码开发：架构师产出后，Orchestrator 读看板任务行 + setting.local.json → 逐模块写 prompt.md 暂存 → `python manager.py dev-start`（manager.py 在各业务仓目录以各模块 cliCommand 启动独立 CLI 窗口）。
7. 各开发者 CLI 独立执行；期间出现审批/确认 → 该 CLI 原生提问 → 静默提醒触发 → 用户 `python manager.py attach <模块>`（或面板 Enter）切换过去原产地批复 → 开发继续。Orchestrator 的后台等待持续挂起，不受打扰。
8. 任一开发者完成 → `python manager.py dev-done` → 后台 wait 即刻返回 → Orchestrator 收到完成通知、读 result.md、记录并决定后续（等其余模块或进入总结）。
9. 全部完成 → Orchestrator 输出总结（产物位置、需人工浏览器验证项、建议下一步测试）→ 按用户意愿 `python manager.py dev-stop` 清理窗口。
10. 异常路径：某 CLI 崩溃/被杀（未上报完成即退出）→ wait 轮询发现窗口消失 → 返回 failed → GATE(缺陷处置) 由用户决策。

---

## 9. 任务与状态协调（并行无冲突论证）

| 共享资源 | 并行写入方 | 冲突结论 |
|---|---|---|
| `dev-tasks/<moduleId>.md` 看板 | 仅该模块的开发者 CLI | 每模块独立文件，无交叉写 |
| `requirements/`、`architecture/`、契约 | 仅 Orchestrator 的子代理（前台串行） | 无并行写 |
| 代码仓 | 仅对应模块的开发者 CLI | 目录级隔离 |
| `.cli-manager/dispatch/<派发ID>/` | 单个派发的 Orchestrator（prompt.md）与开发者（result.md/state 经 manager） | 按派发ID 目录隔离，文件不重叠 |
| `modules.json` / `setting.local.json` | 仅 init/升级流程 | 运行期只读 |

推进单位沿用"逐变更串行、变更内模块并行"，同模块窗口唯一（dev-start 冲突校验兜底）。任务行身份仍为三元组（任务编号+关联的变更+所属模块），与派发ID 的关系：派发ID 是一次**执行实例**的运行时标识（用于 CLI 生命周期与状态文件），不进入看板——同一任务重派会产生新派发ID，看板行身份不变。这条边界写进 project-orchestration 技能。

---

## 10. 审批与提醒机制（对应方案第三节）

- 感知（实证修正：alert-* 钩子均不可用；2026-11-30 补强为双判据）：`manager.py watch` 后台双判据——① 轮询派发 output.log 修改时间（pipe-pane 实时落盘，实证流式捕获），真静默超过阈值（默认 180s，可配）且 STATUS=running → 气泡提醒"模块 X 可能等待你的输入"；② capture-pane 周期扫描窗口屏幕的原生权限确认提示签名，持续在场超阈值同样提醒（权限确认等待期间 spinner 动画、日志持续更新，①对这类等待永不触发——试点曾停滞 2h 零提醒）；输出流恢复活动或提示离场自动消警。阈值有意偏保守：宁可惜报（用户看一眼即可），不可漏报。
- 提醒只做定位：通知文案 = 模块名 + 建议命令（`python manager.py attach <模块>`），不含任何审批内容。
- 审批始终发生在对应开发者 CLI 内部：用户切换过去，在原生界面确认/拒绝/答复；Orchestrator 不感知、不转发、不代批、不接收回传。
- Orchestrator 侧的 GATE（需求审查/设计确认/缺陷处置等）保持现状：这些是子代理轨的门禁，仍由 Orchestrator 呈现用户批复。

---

## 11. 中断与恢复

| 场景 | 检测方 | 恢复动作 |
|---|---|---|
| 开发者 CLI 崩溃/异常退出/被用户关闭 | `manager.py wait` 轮询发现窗口消失且 state=running（demo T4 实证；无钩子设计，见 4.5） | manager 置 failed + 信号 → Orchestrator 后台 wait 返回失败 → GATE(缺陷处置)：重试（重新 dev-start，恢复提示=新 prompt.md 附已完成步骤摘要，由看板断点标记+模块 change-log 推导）/ 人工介入 / 终止 |
| 用户关闭终端窗口（CLI 进程仍在） | — | psmux server 存续，所有窗口与 CLI 继续运行；重开终端 `python manager.py start` 重新 attach 即可，无需恢复 |
| Orchestrator 会话中断（用户退出 / claude 崩溃） | 用户重开 `python manager.py start` | orchestrator 窗口死则重建；新会话执行冷启动恢复：①Read 各模块看板提取 in-progress 任务与门禁挂起标记（沿用现有规则）②`python manager.py status` 判各任务开发窗口存活：**存活且未 done** → 仅重新后台 `python manager.py wait`（先查 state，已完成的直接返回，不重派、不打扰正在跑的 CLI）；**窗口已死** → 重新 dev-start 重派（恢复提示附已完成步骤摘要；门禁挂起任务重派后开发者重入检查发现断点未解除会重新提问，用户重新批复——中断前未消费的批复不可恢复，语义与现状一致）③无恢复项 → 正常等待新需求 |
| 开发者 CLI 等审批期间整机重启 | 同上两条组合 | psmux server 与全部 CLI 丢失 → `python manager.py start` 重建 → Orchestrator 冷启动：看板 in-progress + 窗口全死 → 全部重派恢复 |
| psmux server 被杀 | 同上 | 同上 |
| `manager.py wait` 的后台任务随 Orchestrator 会话死亡 | — | 无副作用：等待只是监听者，state 文件与信号不依赖它；新会话重挂即可 |

关键设计点：**状态文件（state）与看板（断点标记）是恢复事实源，psmux wait-for 只是唤醒通道**——任何一侧丢失都可由另一方重建。

---

## 12. 模板源改造清单（本仓库，按文件）

| # | 文件 | 改动 |
|---|---|---|
| 1 | `dev-manager-ai-space/agents/项目经理Agent.md` → **改名 `编排者Agent.md`** | 按 5.1 重写（name: orchestrator；入口/子代理轨/CLI 派发轨/后台等待/文件写入边界） |
| 2 | `common-ai-space/agents/开发者Agent.md` | 按 6.2 重写（运行环境反转、原生审批、dev-done、手动模式新解） |
| 3 | `dev-manager-ai-space/skills/project-orchestration/SKILL.md` | 大改：派发通道拆"子代理轨/CLI 派发轨"两章（旧三禁令仅约束子代理轨）；新派发模板（第 7 节）；GATE 章节拆分（子代理 GATE 保留、开发者原生提问）；状态机替换为 5.3 版；中断恢复替换为第 11 节流程；自检清单同步更新 |
| 4 | `dev-manager-ai-space/skills/task-driven-dev/SKILL.md` | 按 6.3 调整（devManagerPath 来源、完成动作、派遣模式补充） |
| 5 | `dev-manager-ai-space/skills/dev-thinking/SKILL.md` 及端文件 | 微调：涉及"当前工作目录/项目管理目录"的路径表述改为绝对路径语义（实施时逐处核对） |
| 6 | 根 `SKILL.md` | version → 3.0.0；步骤 2 增加多 CLI 模式确认（编排工具为 Claude Code 时启用；其他工具项目保持纯子代理模式不变）与逐模块开发者 CLI 命令收集（默认 claude）；步骤 4 写入 `cliCommand`；步骤 5 生成编排者 Agent + `dev-cli-settings.json` + 权限预授权（allow `Bash(manager *)`、additionalDirectories 沿用）；新增步骤：安装 manager 脚本、`.gitignore` 增 `.cli-manager/`、检测 psmux 可用性（缺失提示 winget/cargo/scoop 安装）；步骤 8 完成提示更新（`manager start` 启动全流程） |
| 7 | **新增** `init-templates/manager脚本模板/`（manager.py + 使用说明；2026-11-30 由 bash manager 迁移而来，见 §17.3） | 第 4 节全部命令与面板的可执行实现 |
| 8 | `init-templates/开发管理设置模板.md` | 增 `modules.<id>.cliCommand` 字段说明与示例 |
| 9 | `dev-manager-ai-space/rules/directory-structure.md` | 增 `.cli-manager/`（运行时目录，不入库）条目 |
| 10 | `升级流程.md` | 增迁移项：安装 manager 脚本（新增项）；项目经理 Agent → 编排者 Agent 重建（旧文件列入旧产物提示，不自动删除）；`setting.local.json` 补 `cliCommand`（独立确认项，含"命令由用户提供"的收集交互）；权限预授权同步（独立确认项）；`.gitignore` 补条目；目录结构补建 `.cli-manager/` |
| 11 | `README.md` + 仓库 `CLAUDE.md` | 架构说明更新：多 CLI 运行模式、三职责层、manager 命令速查 |
| 12 | 不动 | `templates/` 全部（看板/契约/测试模板）、需求分析师/架构师/测试者 Agent、skills: architectural-design / architect-thinking / dev-task-assignment / implementation-review / project-insight / test-execution（实施时核对 implementation-review 是否含开发者路径表述） |
| 13 | 2026-11-30 形态迁移 ripple（见 §17.3） | 行 1-4、6、9-11 所列文件中的命令形态 `bash manager` → `python manager.py`、权限预授权模式 `Bash(bash manager *)` → `Bash(python manager.py *)`；SKILL.md version 3.0.0 → 3.1.0；模板源删除 bash `manager`、新增 `manager.py`；`.gitignore` 增 `__pycache__/` |

---

## 13. 既有项目升级路径

走现有 `升级流程.md` 框架，无例外机制：

1. 版本比对（framework.json 2.x → 3.1.0）→ 生成变更清单；编排者 Agent 替换旧项目经理 Agent 按**冲突项**逐项确认（覆盖/手动合并）。
2. 新增项：manager.py（已装 bash `manager` 的项目升级时替换；旧 `manager` 文件列入旧产物提示，不自动删除）、`.gitignore` 条目（`.cli-manager/`、`__pycache__/`）、`.cli-manager/` 目录。
3. 独立确认项（涉安全/个人配置）：`setting.local.json` 补 `cliCommand`（逐模块询问用户使用的 AI CLI 与启动命令，默认 `claude --settings ...`）；权限预授权模式变更（bash 形态 `Bash(bash manager *)` / `Bash(bash *manager* dev-done*)` → Python 形态 `Bash(python manager.py *)` / `Bash(python *manager.py* dev-done*)`，旧条目同步清理）。
4. 业务数据（requirements/architecture/dev-tasks/tester）永不触碰。
5. 升级后提示：存在 in-progress 任务时，建议立即 `python manager.py start` 由编排者执行冷启动恢复接管（旧项目经理会话的派发上下文不可迁移，按重派语义从断点继续）；日常监控可用 PowerShell/cmd 中 `python manager.py` 面板。

---

## 14. 实施阶段

| 阶段 | 内容 | 完成标准 |
|---|---|---|
| P1 模板源改造 | 第 12 节清单全部落地（纯文档/模板编辑 + manager 脚本编写） | 逐文件 diff 评审通过；manager 脚本 `bash -n` 语法通过 |
| P2 manager 脚本单测 | throwaway 目录冒烟：start / dev-start（用 claude 与一个非交互占位命令各测一次）/ dev-done / wait（含崩溃检测用例：杀窗口不写完成状态）/ pane-died 事件日志 / watch 静默提醒 / output 输出流 / status / attach / stop；专项：中文 argv 经 PowerShell→CLI 保真性（乱码则改 send-keys 注入）、含空格仓库路径 | 全部命令按预期流转；静默提醒、崩溃检测与输出流捕获可复现（demo 已验证核心链路，见 `cli-manager-demo/`） |
| P3 init 与升级验证 | throwaway 目录执行完整 init（双模块，一 claude 一其他 CLI）；再对一个既有 2.x 项目执行升级 | init 产物齐全（manager/agents/skills/设置/权限）；升级迁移项按第 13 节逐项生效 |
| P4 端到端试点 | 真实双模块项目跑一个变更全流程：需求 → 架构 → 双开发者 CLI 并行 → 中途原生审批（验证静默提醒与 attach）→ dev-done → Orchestrator 总结 → 清理；另演练：杀掉一个开发者 CLI 的失败恢复 + 退出 Orchestrator 的冷启动恢复 | 十步工作流（第 8 节）全通；8 个重点问题对应行为逐项验证 |

---

## 15. 风险与开放问题

| # | 风险/问题 | 应对 |
|---|---|---|
| 1 | 静默提醒误报（长构建/长思考无输出）与漏报（CLI 不输出等待提示） | 阈值可配（默认 180s）+ 提醒去重（ALERTED 标记）+ 文案带"可能"；P4 调优（bell 通道实证不可用，已移除） |
| 2 | 非 Claude CLI 跨目录读 manager 空间文件被各自沙箱拦截 | 属各工具原生授权，首次读取会请求许可（与审批哲学一致）；codex/gemini 的沙箱参数由用户写入 cliCommand；P3 试点实测并在 README 记录各工具注意事项 |
| 3 | prompt 经 argv 传递的长度/转义（中文+空格路径） | 引导提示保持短文本（仅"读文件+派发ID"），完整上下文走 prompt.md 文件；命令一律单字符串单层单引号（嵌套引号实证不可用）；中文 argv P2 冒烟实测，乱码则降级 send-keys 注入（已实证保真） |
| 4 | `wait-for` 信号一次性消费 / 无超时阻塞形态 | wait 以 1 秒轮询 state 为准，信号仅作加速唤醒；state 是唯一事实源（第 11 节设计点，demo T1-T4 实证） |
| 5 | Orchestrator 后台 Bash 长时间挂起的稳定性 | Claude Code 后台任务无超时限制（运行前提，写入 README）；异常退出由冷启动恢复兜底 |
| 6 | psmux hook 中 manager 绝对路径失效（项目移动/改名） | 已消除：pane-died 实证不触发（见 4.5），脚本不注册任何钩子 |
| 7 | 中文路径/UTF-8 在 bash+psmux 链路的编码问题 | 派发ID/窗口名/通道名强制 ASCII（中文仅存在于文件内容）；P2 冒烟覆盖含中文的项目路径 |
| 8 | 平台限制：psmux 为 Windows 专属 | 本期明确 Windows-only；非 Windows 的 tmux 等价适配列为后续项，不在本期范围 |
| 9 | 同模块并发派发（用户手动 + Orchestrator 同时） | dev-start 同名窗口冲突校验直接报错；README 说明单模块单窗口约定 |

---

## 16. 问题对照表（项目升级.md 八问 → 本方案）

| 问题 | 章节 |
|---|---|
| 1. 保留/调整 | 第 2 节 |
| 2. 三方职责划分 | 第 3 节 |
| 3. CLI 启动/运行/切换/销毁组织 | 第 4 节（manager 命令集、psmux 窗口组织） |
| 4. 开发者在业务目录运行 + 统一规范 | 第 6 节（零框架 + 跨目录 Read + dev-cli-settings） |
| 5. Orchestrator 请求 Manager 启动并传任务 | 第 5.1 节 + 第 7 节（dev-start 参数 + 派发模板） |
| 6. Manager 监控状态/进度/待处理 | 第 4.5/4.6 节（pipe-pane 输出流 + watch 静默看护 + wait 窗口存活轮询 + 气泡提醒）+ 4.2（status/wait） |
| 7. 并行任务/状态/结果不冲突 | 第 9 节 |
| 8. 中断/异常退出/恢复 | 第 11 节 |

---

## 17. 可行性验证记录（2026-11-26，已完成）

`cli-manager-demo/` 完成四轮机制探针 + 端到端 demo，**结论：psmux 管理多 CLI 方案可行**。

- 端到端断言 13/13 通过：生命周期（派发→等待→result 生成→窗口自动销毁→pane-died 事件）、原生审批（pipe-pane 捕获等待标记→send-keys 注入中文意见→意见进入完成报告）、双模块并行、崩溃检测（窗口消失且未写完成状态）。
- 真实 CLI 实证：`claude -p '...'` 在 psmux 窗口内（业务仓目录）成功执行返回。
- 关键机制可用：`new-window -c <目录> -d -- "bash /mnt/.../bootstrap.sh"`（argv 含空格保真）、send-keys UTF-8 中文、pipe-pane 流式输出捕获、pane-died/pane-exited 钩子、wait-for 信号、状态文件轮询。
- 关键机制不可用（本文档已相应修订）：`-e` 环境注入、monitor-silence/alert-* 钩子、钩子内 `#{window_name}`（空）与 `#{hook_*}`（致命令静默失败）、`wait-for -t` 超时、嵌套引号命令、`& '带空格路径'` 调用符。
- 完整证据与运行方式见 `cli-manager-demo/README.md`。

### 17.1 manager 脚本落地补充实证（2026-11-27 P2 冒烟）

demo 采用 WSL bash 窗口形态（`bash /mnt/.../bootstrap.sh`）；manager 脚本落地为 cmd.exe 窗口形态（`cmd.exe /c <bootstrap.cmd>`，Windows 原生 CLI 无 WSL 冷启动开销），补充实证：

- **pane-died 在 cmd.exe 窗口形态下不触发**：钩子注册正确（`show-hooks` 确认）+ 直调 `run-shell` 正常的对照下，CLI 自然退出与 `kill-window` 双路均无事件 → 脚本移除钩子机制（4.5 实施修正）。demo §17 的 pane-died 记录属 WSL bash 形态，不适用于本形态。
- **cmd.exe 裸名解析被禁**：psmux 进程链继承 MSYS 的 `NoDefaultCurrentDirectoryInExePath`，cwd 内 .cmd 不按名解析（9009）→ bootstrap 显式清除后恢复（对照实验：清除前 9009 / 清除后可执行）。
- 冒烟通过用例：start 幂等（含 --no-attach）、status、dev-start（空格仓库路径、中文 prompt 文件通道、`<派发ID>` sed 替换、单模块单窗口冲突校验）、dev-done（活窗上报唤醒、终态/重复/ bogus 拒绝）、wait 全退出码族（0=done / 1=failed|aborted / 2=崩溃 / 3=state 丢失 / 4=超时）、dev-stop（先终态后杀窗、终态派发不动）、watch（静默告警 + 活动自动消警 + 恢复静默再告警）、attach（窗口不存在拒绝 / 客户端内切换分支）、stop（取消 / 确认）。

### 17.2 P4 端到端试点实证（2026-11-27，init-pm 试点项目）

真实双模块项目（FastAPI 后端 + Vue3/Vite 前端，均为空仓起步）跑通一个变更全流程（新增健康检查功能：需求 GATE 批复 → 架构设计 → 双开发者 CLI 并行 → 窗口内原生审批 → dev-done → 编排者总结 → dev-stop 清理），另完成两项恢复演练。十步工作流（§8）与八问行为（§16）逐项通过。要点：

- **静默看护 E2E 闭环**：编码确认门禁等待期间 pane 真静默（5 秒对照实验 mtime 冻结、画面零变化），超 180s 自动置 waiting-input + 气泡（ALERTED=1），批复后活动恢复自动消警（STATUS=running、ALERTED=0）。
- **看护适用边界（新发现）**：Claude Code 的工具权限确认等待期间 spinner 持续动画，output.log 永不静默，看护不触发——看护覆盖提问式门禁与真挂起，不覆盖权限确认等待。已写入 manager 使用说明与脚本头注。
- **崩溃恢复**：裸 kill-window（无终态）→ wait 检出窗口消失置 STATUS=failed、退出码 2 → 空闲编排者被后台任务完成通知自动唤醒 → GATE(缺陷处置) 附 output.log 重构的已完成步骤摘要 → 批复重派 → 恢复派发从断点（编译检查）继续、未重做已完成步骤 → dev-done。旧 failed 派发保留为历史。
- **冷启动恢复**：杀编排者窗口（后台 wait 随进程树消亡，两开发者窗口不受影响）→ `manager start` 拉起新编排者 → 从 state 文件重构上下文（含"backend 曾失败已重派"的历史），对存活派发只重挂 wait、不重派不打扰 → 双完成通知 → 整体总结 → 按用户指令 dev-stop 清理。
- **多题门禁形态**：Claude Code 的 AskUserQuestion 为多题打包 + 统一 Submit，开发者一次门禁确认 2-4 个决策点（编码清单/路由方案/API 地址/验证策略），效率高于逐题往返。
- **模板源修正（随试点提交）**：① 派发提示与开发者 Agent 的"目标仓行为约束文件"改为存在才读（代码仓零框架，缺失不报警不追问——试点中两个开发者均将其升级成了额外门禁）；② 架构师派遣提示须点名设计确认门禁（试点中架构师跳过了技能强制的设计确认 GATE 直接产出全部设计）；③ architectural-design 增加服务运行信息（dev 端口）约定步骤与自检项（试点中前端开发者因端口未约定被迫向用户追问请求地址）。

### 17.3 形态迁移记录（2026-11-30，bash manager → Python manager.py）

经用户裁定（体验 `cli-manager-demo/native-console/` 面板后）：manager 由 bash 单文件脚本迁移为 **Python 单文件 `manager.py`（TUI 面板 + 命令集）**。两项前置裁定：①**单文件 Python 全量替换**——同一文件承载面板与全部命令，原 bash `manager` 从模板源删除，运行前提新增 Python 3.8+；②**窗口模型保持产品模型**——窗口 = `orchestrator` + 模块 ID（单模块单窗口、冲突校验、崩溃重派复用窗口名），不采用 demo 的"每派发一个新窗口"。

**语义保真清单**（迁移红线，逐条对照 bash 版移植）：

- 9 命令语义与参数不变（start / status / attach / dev-start / dev-done / wait / dev-stop / stop / watch），调用形态 `bash manager <cmd>` → `python manager.py <cmd>`。
- wait 退出码族 0=done / 1=failed|aborted / 2=崩溃（置 failed 附 NOTE）/ 3=state 丢失 / 4=超时；dev-start **先开窗后写 state**；dev-stop **先置 aborted 后杀窗**；dev-done 只接受 running|waiting-input；watch 终态即退不写 state；start 两步建会话 + 仅首建清理默认窗口；单模块单窗口冲突校验；dev-start stdout 仅输出派发ID。
- state 九字段（STATUS/MODULE/TASK/WINDOW/DISPATCH/STARTED/ALERTED/RESULT/NOTE）与 `.cli-manager/` 运行时布局不变。
- 无钩子设计、双解释器路径规则、8.3 短路径窗口命令、`NoDefaultCurrentDirectoryInExePath` 清除（demo 缺失项，移植时补上）、pipe-receiver/pipe-pane 数据源、静默看护适用边界（§17.2）全部保留；psmux 实证备忘全量移植至 manager.py 头注。

**新增（demo 形态层）**：

- TUI 面板（无参数启动）：0.5s 刷新（msvcrt 轮询 + VT 整帧重绘）、↑↓/Enter/d/x/q 按键、行=编排者+全部派发（含历史终态）、状态着色、东亚宽度对齐、崩溃兜底（与 wait 幂等共存）、`--selftest <秒>` 无头渲染模式。
- `view <派发ID>`：只读日志流查看（0.3s 轮询 output.log 增量 + 终态打印 result.md 后停留等回车再关窗——demo attach.py 的 5 秒自动关窗改为用户控制），面板 Enter 终态行的落点。
- `pretrust_claude_dir()`：目录预信任（编辑 `~/.claude.json` 置 `hasTrustDialogAccepted/hasCompletedProjectOnboarding`，临时文件 + 原子替换写回），start 与 dev-start 应用，消除 Claude Code 首跑信任对话框摩擦。
- Python 实现替换：ctypes `GetShortPathNameW` 取 8.3 短路径（替换 `cygpath -d`）；watch 以 `sys.executable` 子进程 CREATE_NO_WINDOW 自拉起（替换 nohup bash）；气泡通知标题/正文经 `NT_TITLE/NT_MSG` 双环境变量传递（bash 为单变量 `BUBBLE_MSG`）。

**舍弃 demo 项及原因**：`n`/`s` 手工派发键（派发是编排者职责，面板定位为监控/运维台，帮助行注明）；worker.py 模拟会话与 `--sim`；input.queue 输入通道；attach.py 查看器（被 `view` 取代）；固定会话名 `cli-manager` / 固定模块清单（改项目目录名派生）；demo bootstrap 的 `--permission-mode acceptEdits --allowedTools` 标志（产品 cliCommand 由用户 setting.local.json 提供）。

**全仓库 ripple**（命令形态变更为根）：编排者 Agent、project-orchestration、task-driven-dev、开发者 Agent、SKILL.md（步骤 5 预授权 / 步骤 6 安装 / 步骤 9 完成提示）、升级流程.md、项目README模板、directory-structure、README.md、CLAUDE.md 中的命令与文件名全部改 `python manager.py ...` 形态；权限预授权模式 `Bash(bash manager *)` → `Bash(python manager.py *)`、`Bash(bash *manager* dev-done*)` → `Bash(python *manager.py* dev-done*)`（SKILL.md 与升级流程.md 两处；升级时列为独立确认项——不同步会导致试点反复弹权限框，P4 教训）；SKILL.md version 3.0.0 → 3.1.0；`.gitignore` 增 `init-templates/manager脚本模板/__pycache__/`。

**既知边界**：面板 `x` 清理删除派发目录（含 result.md，不可恢复——用户主动按键，demo 同款，按键帮助行写明）；面板与 wait 并发判崩溃幂等（先落终态者生效）；8.3 短路径在禁用 8.3 的卷上退化为含空格路径（bash 同款局限，沿用）；mintty（Git Bash 默认终端）不能跑面板（msvcrt 不可用——isatty 守卫拒绝 + 文档注明，命令子命令不受限）；面板须 PowerShell/cmd 等真实控制台。

**验证**：① `python -m py_compile` 语法；② throwaway 目录 `--selftest` 无头渲染（表头/着色/空态）；③ Temp/manager-py-smoke 命令族冒烟：start 幂等（含 --no-attach）/ status / attach 拒绝路径 / stop 取消路径 / dev-start 产物链（bootstrap 四行含 NoDefaultCurrentDirectoryInExePath、state 九字段、prompt.md 占位符替换、output.log 落盘）→ 窗口速死 → wait 退出码 2 / dev-done + wait 退出码 0 / 重复与 bogus 拒绝 / dev-stop 错误路径 / view 日志流；④ init-pm 试点交叉验证（status 显示 orchestrator 存活 + 3 条派发历史，面板渲染同一数据）；⑤ 面板人工验收（用户在 PowerShell 执行：↑↓/Enter/q）。

### 17.4 F1/F2 修复记录（2026-11-30，试点停滞事件复盘）

T4 任务流转审计（D1 发现）+ 试点现场复盘确认两项真实缺陷，同日修复：

**F2（权限确认等待零提醒——看护盲区）**：Claude Code 工具权限确认等待期间 spinner 持续动画、output.log mtime 持续更新，mtime 静默判据对这类等待永不触发；编排者按设计不感知开发者审批 → 试点 frontend CLI 因跨仓 find 触发权限确认，停滞 2h+ 无人知晓。关键实证：提示字节（"Do you want to"）在输出流中间歇重绘、早已滚出流尾——字节尾部扫描不可行，屏幕实况（capture-pane）才是地面真相。修复：watch 改双判据——保留① output.log 真静默，新增② capture-pane 周期扫描屏幕确认提示签名（PERM_SIGS：Do you want to / Do you trust），持续在场超阈值同样置 waiting-input + 气泡（文案区分"等待权限批复"），提示离场自动消警、单次停滞只告警一次。验证：合成检测（echo 签名 ~11s 告警 / cls 离场消警 / 真静默回归不破）+ 真实 claude E2E——真实权限对话框在场，检测触发时 output.log mtime 龄仅 0.1s，证明①永不触发的场景②可靠检出。

**F1（in-progress 迟写——恢复盲窗）**：试点 frontend 开发者执行了 task-driven-dev 流程但推迟第 4 步——权限批复后才写看板 in-progress（日志时间线：停滞 2h 内看板停留 todo，全部看板写入均在其后）。中断恢复仅识别 in-progress 行 → 停滞期间一旦崩溃，任务对恢复流程不可见、会被当全新任务重跑。修复（提示词强化，三处同源）：① task-driven-dev 第 4 步措辞强化——先于任何代码探索、方案设计与编码动作执行，并写明恢复盲窗后果；② project-orchestration CLI 派发模板新增"开工第一步"段（派发提示是开发者读到的第一份文本）；③ 开发者 Agent 注意节新增跨模块验证纪律——验证其他模块接口以契约为准、不访问其他模块代码仓（跨仓访问不在授权目录内，触发权限确认即落 F2 停滞形态——试点事件的根因链）。

版本 SKILL.md 3.1.0 → 3.1.1。设计节（4.2 watch 行 / 4.5 / §10）与 manager.py 头注、使用说明、README、SKILL.md 已同步双判据语义；§17.2 历史实证记录保持原样（记录当时的边界结论）。
