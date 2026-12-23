# AI 全栈开发工作流

`ai-fullstack-dev` 是一个用于创建 AI 全栈开发项目的技能。它通过定义需求分析师、架构师、开发者、测试者、编排者等 Agent 角色，结合标准化的 Rules、Skills 和模板，形成一套从需求到交付的结构化开发方法。

## 核心思维

- **流水线推进**：需求分析 → 架构设计 → 任务分配 → 各模块并行开发 → 测试。
- **契约优先**：架构师先产出 API 与数据库契约，再写模块设计；开发者只遵循契约，不发明、不修改，遇冲突上报并暂停。
- **需求与架构解耦**：需求模块与架构模块不要求同名或一一对应；一次需求变更可落到多个架构模块，契约统一设计，变更日志与任务按模块独立产出。
- **人工门禁**：模块拆分、设计、编码清单、契约违反等关键节点均由用户批复；有副作用或不可逆的操作（DDL、数据库迁移、路径配置）由人自行执行，Agent 不代替。
- **框架与代码分离**：全部框架产物（Agent、Rules、Skills、看板、配置）只安装在项目管理目录，代码仓保持零框架文件；两个空间仅靠 `setting.local.json` 的路径映射关联，模块清单以 `modules.json` 为唯一事实源。

## 架构

### 双空间结构

| 空间 | 内容 |
| ---- | ---- |
| 项目管理目录（dev-manager 空间） | 需求、架构契约、任务看板、模板，以及全部 Agent / Rules / Skills；多 CLI 模式下另有 `manager.py` 与运行时目录 `.cli-manager/` |
| 代码仓（各代码模块） | 纯用户代码，不写入任何框架文件；路径与开发者 CLI 启动命令登记在项目管理目录的 `setting.local.json` |

### 运行模式

初始化时二选一（升级时可切换），两种模式共用同一套契约流程与开发纪律：

- **多 CLI 模式**（编排工具为 Claude Code 的项目默认）——三层职责：
  - **编排者 Agent**：唯一 AI 入口；需求分析师、架构师、测试者经会话内子代理派发，开发阶段经 manager 将各模块开发者派发为独立 CLI 进程并后台等待完成。
  - **Manager CLI**（`manager.py`）：纯进程编排与状态跟踪，零业务决策；每个 CLI 一个独立 psmux 会话，派发状态文件是完成的唯一事实源；无参数启动即 TUI 监控面板。
  - **Developer CLI**（可为任意 AI CLI）：运行于各模块自己的代码仓，经绝对路径访问项目管理空间，审批与提问在自身窗口原生进行，完成时执行 `manager dev-done` 上报。
- **纯子代理模式**（其他 AI 工具）：全部角色（含开发者）均为会话内子代理，开发者门禁经 GATE 段落由编排者转呈用户批复。

## 核心模块

### Agent 角色

| Agent | 职责 |
| ----- | ---- |
| 编排者 | 自动化全流程的唯一 AI 入口：调度各角色、门禁转达用户、失败处置与中断恢复（需 AI 工具支持子代理） |
| 需求分析师 | 需求分析与模块拆分，输出结构化需求文档 |
| 架构师 | 架构设计与契约定义，产出 API 契约、数据库建模与任务分配 |
| 开发者 | 按模块生成（`<moduleId>-developer`），直接操作对应代码仓，严格遵循契约 |
| 测试者 | 依据 `test.md` 用例验证实现，生成测试报告 |

### 项目目录结构

```text
/
├── modules.json          # 代码模块注册表（模块清单唯一事实源）
├── setting.local.json    # 模块路径映射与开发者 CLI 启动命令（不入库）
├── framework.json        # 框架元信息（名称 / 版本 / 初始化日期）
├── manager.py            # 会话管理器（仅多 CLI 模式）
├── .cli-manager/         # manager 运行时目录（仅多 CLI 模式，不入库）
├── requirements/         # 需求：docs/ 通用文档；module/<模块>/ 需求文档 + change-log/
├── architecture/         # 架构：module/<模块>/ 功能文档 + test.md + change-log/；contracts/ API 与数据库契约
├── dev-tasks/            # 各代码模块任务看板 <moduleId>.md
├── tester/               # 测试配置与测试报告
└── templates/            # 契约 / 看板 / 测试等模板
```

## 使用方式

### 前置条件

- 已安装支持自定义 Agent / Skill（或等价机制）的 AI 编码助手，并接入本技能
- 已准备一个空目录作为项目管理目录，各代码模块的代码目录路径已确定
- 多 CLI 模式另需：Windows + Git Bash + psmux + Python 3.8+

### 初始化项目

在项目管理目录调用 `ai-fullstack-dev` 技能，按提示确认项目根目录、录入各代码模块信息（ID / 名称 / 类型 / 代码仓路径 / 依赖）、选择 AI 工具并确认运行模式。框架产物全部落于项目管理目录，代码仓不安装任何文件；多 CLI 模式另安装 `manager.py` 并预授权其命令。初始化后检查 `modules.json` 与 `setting.local.json` 是否正确。

### 升级已有项目

在项目管理目录再次调用技能并表达升级意图：比对已安装产物与模板源的差异并生成变更清单，确认后同步并更新 `framework.json` 版本；项目业务数据不比对、不覆盖、不删除。

### 开始开发

多 CLI 模式（推荐路径）：

1. `python manager.py start` 创建主会话并拉起编排者窗口
2. 在编排者对话中输入需求，自动推进全流程，各契约门由用户批复
3. 开发者 CLI 的审批在其窗口内原生进行，`python manager.py attach <模块ID>` 接入批复
4. 中断后重跑 `start`，编排者从看板断点与派发状态续跑

| 命令 | 说明 |
| ---- | ---- |
| `python manager.py` | TUI 状态面板（PowerShell / cmd 运行，mintty 终端不支持） |
| `python manager.py start` | 幂等创建主会话 + 编排者窗口并切入 |
| `python manager.py status` | 查看各窗口与派发状态 |
| `python manager.py attach <orchestrator\|模块ID>` | 接入对应 CLI 的会话（用于批复） |
| `python manager.py view <派发ID>` | 只读查看某派发的输出日志 |
| `python manager.py stop` | 确认后销毁本项目的全部会话 |

手动调用（两种模式均可）：依次调用需求分析师 → 架构师 → 各模块开发者（纯子代理模式直接调用 `<moduleId>-developer`；多 CLI 模式在代码仓以该模块 `cliCommand` 启动 CLI）→ 测试者（按需），进度经 `dev-tasks/<moduleId>.md` 看板追踪。
