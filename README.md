# `agent-hub-mcp`

> 📖 [查看版本更新日志（CHANGELOG.md）](./CHANGELOG.md)

一个轻量、热插拔、双模运行（**Streamable HTTP + stdio**）的本地多 Agent 协同 MCP 枢纽。

让你的 **AGY（Gemini Pro）**、**Codex CLI（ChatGPT Plus）**、**Claude Code** 等订阅制/终端工具（Harness）与 **DeepSeek、GLM、Claude 中转站、Ollama** 等纯 API 模型共享同一个项目大脑——**彻底告别“当 AI 传声筒”和“离异家庭式开发”**。

---

## 核心特性

* **去中心化（谁开窗口，谁当大脑）**：同一套 MCP Server 挂载到 AGY、Codex、Claude Code 三端，随时自由组合（AGY 指挥 Codex、Codex 指挥 DeepSeek、Claude 指挥 AGY 等）。
* **双模运行（Streamable HTTP + stdio）**：
  * `--transport http`：后台常驻单服务，多窗口并发排队防 429 限流，终端实时滚屏看进度。
  * `--transport stdio`：零后台运维，打开客户端自动起、关闭自动灭。
* **配置驱动热插拔**：内置 3 类通用驱动（`cli` / `openai_api` / `anthropic_api`），新增模型（如 GLM、Qwen、中转站）只需改 `agents.yaml`，零代码修改、热重载立即生效。
* **4 个极简 MCP 工具**：
  * `list_agents`：查看所有可用 AI 成员的“能力简历”（成本档位、擅长领域、可选模型与思考深度）。
  * `call_agent`：单点派活与追问（默认只读 `ask`，授权才可 `edit`；支持临时指定 `model` / `effort` 与 `session_id` 续聊；自动留痕）。
  * `discuss`：多 AI 结构化开会（`parallel` 并行听证 / `debate` 2 轮强制交叉挑刺），自动保存完整 Markdown 会议纪要。
  * `project_memory`：项目级共享黑板（`CONTEXT.md` + 最近干活日志 + 会议纪要），某个 AI 额度用完或表现不佳时**一键无缝交接班**。
* **Windows 原生友好**：无 `tmux` 依赖；自动用 `shutil.which` 解析 `.cmd` 包装器；强制 UTF-8；对不吃 `stdin` 的 CLI（如 `agy`）内置超长 Prompt 临时文件逃生舱；`filelock` 保护多开读写安全；纵向深度守卫杜绝套娃死循环。

---

## 5 分钟快速上手

### 1. 安装依赖

```powershell
git clone <你的仓库地址> agent-hub-mcp
cd agent-hub-mcp
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e .
```

### 2. 初始化配置文件（或直接双击打开本地网页控制台）

```powershell
.\.venv\Scripts\agent-hub-mcp.exe init
```

这会在当前目录生成两份文件（已加入 `.gitignore`，不会泄露密钥）：
* **`.env`**：填写你使用的纯 API 密钥（如 `DEEPSEEK_API_KEY`）。Codex Plus / AGY Pro 走你本机登录态，**不需要**填 Key。
* **`agents.yaml`**：配置你的 AI 成员，支持随时修改并自动热重载。

> **可视化维护（推荐）**：Windows 用户可直接双击项目根目录的 **`AgentHub-UI.vbs`**（无黑框静默启动，也可在网页右上角一键「停止服务」；或运行 `agent-hub-mcp ui`），自动在浏览器打开 `http://127.0.0.1:8766` 本地控制台，支持可视化填 Key、一键拉取 `/v1/models` 模型列表、设置默认模型与思考等级、一键测通，以及翻看项目共享黑板和会议纪要。

### 3. 启动并挂载到你的 AI 客户端

#### 方式 A：Streamable HTTP 常驻单服务（多开推荐）

1. 启动服务（前台带实时进度日志，或用后台脚本）：
   ```powershell
   # 前台启动（可实时围观每个 AI 发言进度）
   .\scripts\start-http.ps1

   # 或后台静默启动
   .\scripts\start-http-background.ps1
   ```
2. 一键挂载到 AGY / Codex / Claude Code（只需执行一次）：
   ```powershell
   # 先预览将要执行的挂载命令
   .\scripts\mount-clients.ps1 -Mode http -DryRun

   # 确认无误后正式挂载
   .\scripts\mount-clients.ps1 -Mode http
   ```

#### 方式 B：stdio 零运维模式（不想开后台终端时用）

```powershell
.\scripts\mount-clients.ps1 -Mode stdio
```

---

## 日常怎么用？

挂载完成后，打开任意一个你顺手的客户端（AGY / Codex / Claude Code），直接用自然语言发号施令即可：

* **让大脑自动挑最划算的外援**：
  > “帮我找个便宜的外援，给 `src/utils.py` 补齐单元测试。”
* **点名指定模型与深度**：
  > “把刚才改的代码丢给 Codex，用 `high` 深度做个严格 Code Review，只看别改文件。”
* **拉几个 AI 开交叉挑刺会**：
  > “拉 Codex 和 Claude Code 开个 `debate` 挑刺会，讨论一下 `src/pipeline.v` 里的 Load-Use 冒险处理方案。”
* **额度用完 / 换 AI 无缝接班**：
  > 切到另一个 AI 窗口打开同一个项目目录，说一句：“先调 `project_memory` 看一下共享黑板和最近日志，接着把刚才未完成的模块做完。”

---

## 记忆与文件存在哪里？

所有与某个项目相关的记录，统一存放在**该项目根目录的 `.agent-hub/` 下**（不会散落在系统各处）：

```text
<你的项目目录>/
├── src/                        # 项目代码（edit 模式直接修改这里）
└── .agent-hub/                 # 该项目的 AI 共享档案室
    ├── CONTEXT.md              # 共享黑板（架构决议、进度、下一步待办）
    ├── logs/                   # 每次 call_agent 自动生成的留痕日志
    ├── meetings/               # 每次 discuss 自动生成的完整会议纪要
    ├── sessions/               # 纯 API 模型（DeepSeek/GLM 等）的多轮对话存档
    └── tmp/                    # 超长 Prompt 临时逃生文件（执行后自动清理）
```

> **原生历史记录说明**：调用 `codex` / `claude_code` 等 CLI 时，Hub 会将工作目录直接设为你的项目目录，因此它们原生的本地会话历史也会归档在对应项目下；如需让 Codex 无痕运行，只需在 `agents.yaml` 的命令中加上 `--ephemeral`。

---

## 项目目录结构

```text
agent-hub-mcp/
├── pyproject.toml              # 打包与依赖定义
├── agents.example.yaml         # 根目录参考模板
├── .env.example                # 密钥环境变量参考模板
├── scripts/
│   ├── start-http.ps1          # 前台启动 HTTP 服务（带实时进度日志）
│   ├── start-http-background.ps1 # 后台静默启动 HTTP 服务
│   └── mount-clients.ps1       # 一键挂载到 AGY / Codex / Claude Code
├── src/agent_hub_mcp/
│   ├── cli.py                  # 启动入口（--transport http|stdio & init）
│   ├── server.py               # MCP Server 与 4 大工具注册
│   ├── config.py               # agents.yaml + .env 热重载
│   ├── memory.py               # .agent-hub/ 共享黑板、filelock 与自动留痕
│   ├── discuss.py              # parallel / debate 会议编排引擎
│   ├── templates/              # 随包分发的配置模板
│   └── drivers/
│       ├── base.py             # 驱动抽象基类与并发信号量
│       ├── cli_driver.py       # 通用 CLI 驱动（shutil.which + 长文本逃生舱 + 防套娃）
│       ├── openai_driver.py    # DeepSeek / GLM / 兼容 API 驱动
│       └── anthropic_driver.py # Claude / Anthropic 兼容 API 驱动
└── tests/
    ├── smoke_test.py           # v0.1 核心闭环测试
    └── test_v02.py             # v0.2 开会 + 交接班实测
```
