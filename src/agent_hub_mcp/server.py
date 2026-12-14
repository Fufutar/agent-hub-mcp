"""MCP server exposing all 4 core tools: list_agents, call_agent, discuss, project_memory."""

from __future__ import annotations

import os
import sys
import time
from typing import Any, Literal

from mcp.server.mcpserver import MCPServer

from .config import ConfigManager
from .discuss import run_discussion
from .drivers import AnthropicApiDriver, CliDriver, DriverRegistry, OpenAIApiDriver
from .memory import (
    list_project_logs,
    read_agent_session,
    read_project_memory,
    resolve_workdir,
    update_project_context,
    write_call_log,
)


def _log_progress(msg: str) -> None:
    ts = time.strftime("%H:%M:%S")
    print(f"[agent-hub {ts}] {msg}", file=sys.stderr, flush=True)


def create_server(config_manager: ConfigManager) -> MCPServer:
    mcp = MCPServer(
        name="agent-hub-mcp",
        instructions=(
            "You are connected to agent-hub-mcp, a local multi-agent collaboration hub. "
            "Use `list_agents` to inspect available AI teammates, their capabilities, cost tiers, "
            "and optional models. When the user does not explicitly specify an agent/model/effort, "
            "pick based on task difficulty: cheap/fast + effort='low' for simple or batch tasks, "
            "default agent + effort='medium' for standard work, and strong reasoning + effort='high' "
            "for hard bugs, architecture, or strict code reviews. Use `discuss` for multi-AI hearings "
            "or 2-round constructive cross-discussions (after `discuss`, always summarize the points of "
            "consensus and the 1-3 key open trade-offs for the user to decide), and `project_memory` to "
            "read/update the shared project blackboard (CONTEXT.md + recent logs) for seamless handoffs. "
            "Always pass the absolute project root directory as `workdir`."
        ),
    )

    registry = DriverRegistry()
    registry.register("cli", CliDriver())
    registry.register("openai_api", OpenAIApiDriver())
    registry.register("anthropic_api", AnthropicApiDriver())

    def _check_recursion_guard() -> dict[str, Any] | None:
        settings = config_manager.config.settings
        current_depth = int(os.environ.get(settings.recursion_guard_env, "0") or "0")
        if current_depth >= settings.max_depth:
            return {
                "success": False,
                "error": (
                    f"Recursion guard blocked nested call: {settings.recursion_guard_env}={current_depth} "
                    f"(max_depth={settings.max_depth}). Worker agents cannot invoke other agents."
                ),
            }
        return None

    @mcp.tool()
    async def list_agents() -> dict[str, Any]:
        """List all configured AI agents from agents.yaml (hot-reloaded automatically).

        Returns each agent's driver type, description, cost_tier, best_for tags,
        edit capability, model options, effort support, and current concurrency status.
        """
        cfg = config_manager.config
        items: list[dict[str, Any]] = []
        for name, agent in cfg.agents.items():
            items.append(
                {
                    "name": name,
                    "driver": agent.driver,
                    "description": agent.description,
                    "cost_tier": agent.cost_tier,
                    "best_for": agent.best_for,
                    "supports_edit": agent.supports_edit,
                    "default_model": agent.model or "(cli default)",
                    "available_models": agent.available_models,
                    "default_effort": agent.default_effort or "(default)",
                    "effort_options": agent.effort_options,
                    "supports_effort": agent.supports_effort,
                    "max_concurrency": agent.max_concurrency,
                    "in_flight": registry.in_flight_count(name),
                }
            )
        return {
            "config_path": str(config_manager.config_path),
            "agents": items,
        }

    @mcp.tool()
    async def call_agent(
        agent: str,
        prompt: str,
        workdir: str,
        mode: Literal["ask", "edit"] = "ask",
        model: str | None = None,
        effort: Literal["low", "medium", "high", "max"] | None = None,
        session_id: str | None = None,
        caller: str = "unknown",
    ) -> dict[str, Any]:
        """Invoke a configured AI teammate (CLI harness or API model) and record an audit log.

        Args:
            agent: Target agent name from `list_agents` (e.g., "codex", "claude_code", "agy", "deepseek").
            prompt: Task instruction, question, or review request.
            workdir: REQUIRED absolute path to the project root directory (prevents cross-project mixups).
            mode: "ask" (default, read-only) or "edit" (allows file modifications for CLI agents).
            model: Optional model override (leave empty to use the agent's default model).
            effort: Optional reasoning effort ("low", "medium", "high") for CLIs that support it.
            session_id: Optional session ID to continue a previous conversation (API sessions persisted locally).
            caller: Name of the calling brain (e.g., "agy", "codex", "claude_code") for audit logging.
        """
        blocked = _check_recursion_guard()
        if blocked:
            return blocked

        cfg = config_manager.config
        settings = cfg.settings

        if agent not in cfg.agents:
            return {
                "success": False,
                "error": f"Unknown agent '{agent}'. Available agents: {list(cfg.agents.keys())}",
            }

        try:
            resolved_workdir = resolve_workdir(workdir)
        except ValueError as exc:
            return {"success": False, "error": str(exc)}

        agent_cfg = cfg.agents[agent]
        start = time.monotonic()
        _log_progress(
            f"[call_agent] {caller} -> {agent} (mode={mode}, model={model or 'default'}, effort={effort or 'default'})"
        )

        try:
            result = await registry.execute(
                agent=agent_cfg,
                settings=settings,
                prompt=prompt,
                workdir=resolved_workdir,
                mode=mode,
                model=model,
                effort=effort,
                session_id=session_id,
            )
        except Exception as exc:
            duration = time.monotonic() - start
            log_path = write_call_log(
                workdir=resolved_workdir,
                caller=caller,
                agent=agent,
                mode=mode,
                actual_model=model or agent_cfg.model,
                effort=effort,
                session_id=session_id,
                duration_sec=duration,
                success=False,
                prompt=prompt,
                output="",
                error=str(exc),
            )
            _log_progress(f"[call_agent] {agent} FAILED ({duration:.1f}s): {exc}")
            return {
                "success": False,
                "agent": agent,
                "mode": mode,
                "duration_sec": round(duration, 2),
                "log_path": str(log_path),
                "error": str(exc),
            }

        duration = time.monotonic() - start
        log_path = write_call_log(
            workdir=resolved_workdir,
            caller=caller,
            agent=agent,
            mode=mode,
            actual_model=result.actual_model,
            effort=effort,
            session_id=result.session_id,
            duration_sec=duration,
            success=result.success,
            prompt=prompt,
            output=result.output,
            error=result.error,
        )
        _log_progress(
            f"[call_agent] {agent} finished ({'OK' if result.success else 'ERROR'}, {duration:.1f}s) -> {log_path.name}"
        )

        return {
            "success": result.success,
            "agent": agent,
            "actual_model": result.actual_model or "(cli default)",
            "effort": effort or "(default)",
            "mode": mode,
            "session_id": result.session_id,
            "duration_sec": round(duration, 2),
            "log_path": str(log_path),
            "output": result.output,
            "error": result.error,
        }

    @mcp.tool()
    async def discuss(
        topic: str,
        agents: list[str],
        workdir: str,
        mode: Literal["parallel", "debate"] = "parallel",
        effort: Literal["low", "medium", "high", "max"] | None = None,
        context_files: list[str] | None = None,
        caller: str = "unknown",
    ) -> dict[str, Any]:
        """Run a structured multi-AI meeting and save full Markdown minutes to <workdir>/.agent-hub/meetings/.

        Args:
            topic: Discussion topic, architecture question, or design to evaluate.
            agents: List of participant names (supports "agent" or "agent:model", e.g. ["codex", "deepseek:deepseek-reasoner"]).
            workdir: REQUIRED absolute path to the project root directory.
            mode: "parallel" (1-round concurrent opinions) or "debate" (2-round cross-critique, capped at 2 rounds).
            effort: Optional reasoning effort ("low", "medium", "high") applied to participants that support it.
            context_files: Optional list of file paths relative to `workdir` to attach for all participants.
            caller: Name of the brain initiating the meeting.
        """
        blocked = _check_recursion_guard()
        if blocked:
            return blocked

        try:
            resolved_workdir = resolve_workdir(workdir)
        except ValueError as exc:
            return {"success": False, "error": str(exc)}

        return await run_discussion(
            registry=registry,
            cfg=config_manager.config,
            topic=topic,
            agents=agents,
            workdir=resolved_workdir,
            mode=mode,
            effort=effort,
            context_files=context_files,
            caller=caller,
        )

    @mcp.tool()
    async def project_memory(
        workdir: str,
        action: Literal["read", "update_context", "append_context", "list_logs", "read_session"] = "read",
        content: str | None = None,
        recent_logs: int | None = None,
        session_id: str | None = None,
        agent: str | None = None,
        last_n: int = 20,
    ) -> dict[str, Any]:
        """Read/update shared project memory or inspect a live local CLI/API session transcript (0 tokens).

        Args:
            workdir: REQUIRED absolute path to the project root directory.
            action:
                - "read": Returns CONTEXT.md + recent automatic call log previews + recent meeting titles.
                - "update_context": Overwrites CONTEXT.md with `content`.
                - "append_context": Appends `content` to CONTEXT.md.
                - "list_logs": Lists recent call logs and meeting minutes files.
                - "read_session": Reads the latest messages directly from a local Codex/Claude/API session JSONL
                  by `session_id` (0 tokens; sees follow-up messages the user chatted directly in CLI!).
            content: Markdown text required when action is "update_context" or "append_context".
            recent_logs: Number of recent log previews to include when action is "read".
            session_id: Required when action is "read_session".
            agent: Optional hint ("codex", "claude_code", "deepseek", or auto) for "read_session".
            last_n: Number of most recent messages to return when action is "read_session" (default: 20).
        """
        try:
            resolved_workdir = resolve_workdir(workdir)
        except ValueError as exc:
            return {"success": False, "error": str(exc)}

        cfg = config_manager.config
        if action == "read":
            n = recent_logs if recent_logs is not None else cfg.settings.default_recent_logs
            data = read_project_memory(resolved_workdir, recent_logs=n)
            return {"success": True, **data}

        if action in ("update_context", "append_context"):
            if not content or not content.strip():
                return {"success": False, "error": "`content` is required for update_context / append_context."}
            ctx_path = update_project_context(
                resolved_workdir,
                content,
                append=(action == "append_context"),
            )
            return {"success": True, "context_path": str(ctx_path), "action": action}

        if action == "list_logs":
            data = list_project_logs(resolved_workdir)
            return {"success": True, **data}

        if action == "read_session":
            if not session_id or not session_id.strip():
                return {"success": False, "error": "`session_id` is required when action='read_session'."}
            data = read_agent_session(
                session_id=session_id,
                workdir=resolved_workdir,
                agent=agent,
                last_n=last_n,
            )
            ok = bool(data.pop("ok", False))
            return {"success": ok, **data}

        return {"success": False, "error": f"Unknown action: {action}"}

    return mcp
