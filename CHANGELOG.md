# 更新日志（CHANGELOG）

本项目遵循语义化版本号（[Semantic Versioning](https://semver.org/lang/zh-CN/)），所有重要功能更新、体验优化与问题修复均记录于此。

---

## [v1.2.0] - 2026-12-14

### 新增功能（Added）
* **零 Token 实时读取本机 CLI/API 会话（`project_memory(action="read_session")`）**：支持按 `session_id` 直接解析本机 Codex (`~/.codex/sessions/`)、Claude Code (`~/.claude/projects/`) 与项目纯 API (`.agent-hub/sessions/`) 的 `.jsonl` 原始对话记录，自动过滤系统提示词和工具噪音，让大脑 0 Token 秒看你在终端里与 Codex/Claude 单独续聊的最新内容。
* **本地控制台日志顶部 Session ID 快捷栏**：在「项目档案室」点开任意干活日志时，若包含 `session_id`，顶部自动弹出高亮 Session ID 栏，支持一键 **「复制 ID」**、一键 **「复制续聊命令」**（如 `codex resume <id>`）以及一键 **「查看实时完整对话（含终端私聊）」**。

---

## [v1.1.2] - 2026-12-14

### 修复（Fixed）
* **修复 Codex 自定义 `model_provider`（如 CCS 中转）被忽略的问题**：将 Codex 命令模板中的 `--ignore-user-config` 替换为精准防套娃参数 `-c mcp_servers.agent-hub.enabled=false`，在严格阻止递归调用的同时完整保留用户 `~/.codex/config.toml` 中的 `model_provider` 与新模型（如 `gpt-6.3-astra`）配置。

---

## [v1.1.1] - 2026-12-09

### 新增功能（Added）
* **无黑框双击启动器 `AgentHub-UI.vbs`**：底层走 `pythonw.exe` 静默启动本地控制台，不再弹出黑色命令行窗口；内置 `/api/health` 热路径探测，后台已运行时再次双击毫秒级秒开；网页右上角新增「停止服务」按钮（优雅触发 `server.should_exit = True`）。
* **项目档案室浏览与最近项目**：路径框旁新增 `⋯` 按钮（调用系统原生文件夹选择框）；新增「最近用过的项目」下拉列表，Hub 每次在任意项目写日志/开会/读黑板均自动记录至 `~/.agent-hub/recent_projects.json`。
* **离线 Markdown 渲染器**：项目档案室内置零 CDN 离线 Markdown 渲染（支持标题、代码块、表格、引用、列表等），右上角支持一键「查看源码 / Markdown 渲染」切换。
* **全局任务 / 开会超时自定义**：本地控制台顶部新增「全局任务 / 开会超时（秒）」设置栏（默认 300 秒 / 5 分钟），保存后热更新 `agents.yaml` 并自动同步写入 Codex 的 `~/.codex/config.toml`（`tool_timeout_sec`）。

### 修复与优化（Fixed & Improved）
* **修复 `pythonw.exe` 下 Uvicorn 启动崩溃与抢跑白屏**：无控制台环境下自动将 `stdout/stderr` 重定向至 `%LOCALAPPDATA%\agent-hub\ui.log`，Uvicorn 禁用 `use_colors` 避免 `sys.stdout.isatty()` 抛错；改用 `uvicorn.Server` 等待 `server.started` 与 `/api/health` 返回 `200` 后再打开浏览器，彻底消灭 `ERR_CONNECTION_REFUSED`。
* **优化冷启动速度**：`cli.py` 对 `mcp` SDK 改为延迟导入，`ui.py` 将 `httpx` 与驱动按需延迟加载，冷启动耗时降至约 2.2 秒。
* **修复 `AgentHub-UI.vbs` 热路径判断缺陷**：将 `On Error Resume Next` 下的单行 `And` 拆为安全嵌套判断，避免 VBScript 不短路特性导致端口未开时误弹浏览器。

---

## [v1.1.0] - 2026-12-09

### 首次正式发布（Initial Release）
* **双模 MCP Server**：基于 `mcp 2.x`（`MCPServer`），原生支持 `stdio`（零运维）与 `Streamable HTTP`（常驻单服务）双传输模式。
* **三大通用热插拔驱动**：
  * `cli`：支持 Codex CLI、Claude Code CLI、AGY CLI 等终端 Harness，内置 `shutil.which` `.cmd` 解析、`stdin` 管道与 `arg` 超长 Prompt 临时文件逃生舱、Windows UTF-8 强制编码、`session_id` 多轮续聊与源头防套娃隔离。
  * `openai_api`：支持 DeepSeek、GLM、Qwen、中转站等 OpenAI 兼容 API，支持本地 `sessions/` 多轮记忆与 `reasoning_effort` 自动降级。
  * `anthropic_api`：支持 Claude 官方与 Anthropic 协议中转站。
* **4 大核心 MCP 工具**：`list_agents`（能力简历热发现）、`call_agent`（单点派活与自动留痕）、`discuss`（并行听证 + 2 轮活泛实事求是交叉讨论）、`project_memory`（`CONTEXT.md` 共享黑板 + 一键交接班，`filelock` 并发保护）。
* **CCS 风格本地网页控制台（`agent-hub-mcp ui`）**：可视化管理成员与 `.env` 密钥（脱敏展示）、一键拉取 `/v1/models` 模型列表、配置默认模型与思考等级（`default_effort`）、一键测通连接，以及查看项目档案室。
* **开箱工具链**：`agent-hub-mcp init` 初始化命令、`scripts/mount-clients.ps1` 三端挂载脚本与完整 `README.md`。
