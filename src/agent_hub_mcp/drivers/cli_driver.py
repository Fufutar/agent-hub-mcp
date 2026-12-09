"""Generic CLI driver with shutil.which resolution, stdin/arg escape hatch, UTF-8, and recursion guard."""

from __future__ import annotations

import asyncio
import os
import re
import shutil
import uuid
from pathlib import Path

from ..config import AgentConfig, HubSettings
from ..memory import ensure_hub_dirs
from .base import AgentResult, BaseDriver

_SESSION_ID_RE = re.compile(r"session id:\s*([0-9a-fA-F-]+)", re.IGNORECASE)


def _insert_optional_flags(cmd: list[str], extra_flags: list[str]) -> list[str]:
    """Insert optional CLI flags safely before positional '{session_id}', trailing '-', or '-p {prompt}'."""
    if not extra_flags:
        return list(cmd)
    result = list(cmd)
    # Codex resume: [..., "{session_id}", "-"] -> insert flags before "{session_id}"
    if len(result) >= 2 and result[-1] == "-" and result[-2] == "{session_id}":
        return result[:-2] + extra_flags + result[-2:]
    if result and result[-1] == "-":
        return result[:-1] + extra_flags + ["-"]
    if len(result) >= 2 and result[-1] == "{prompt}" and result[-2] in ("-p", "--print", "--prompt"):
        return result[:-2] + extra_flags + result[-2:]
    if result and result[-1] == "{prompt}":
        return result[:-1] + extra_flags + ["{prompt}"]
    return result + extra_flags


def _resolve_executable(executable: str) -> str:
    """Resolve executable via shutil.which so Windows .cmd wrappers work reliably."""
    resolved = shutil.which(executable)
    if resolved:
        return resolved
    # Fallback: try explicit .cmd / .exe on Windows
    if os.name == "nt":
        for ext in (".exe", ".cmd", ".bat"):
            candidate = shutil.which(executable + ext)
            if candidate:
                return candidate
    raise FileNotFoundError(
        f"CLI executable '{executable}' was not found in PATH. "
        "Please install it or check your PATH."
    )


class CliDriver(BaseDriver):
    async def run(
        self,
        *,
        agent: AgentConfig,
        settings: HubSettings,
        prompt: str,
        workdir: Path,
        mode: str = "ask",
        model: str | None = None,
        effort: str | None = None,
        session_id: str | None = None,
    ) -> AgentResult:
        if session_id:
            if mode == "edit":
                if not agent.resume_edit_command:
                    raise ValueError(
                        f"Agent '{agent.name}' does not configure `resume_edit_command` for session resume."
                    )
                template = list(agent.resume_edit_command)
            else:
                if not agent.resume_ask_command:
                    raise ValueError(
                        f"Agent '{agent.name}' does not configure `resume_ask_command` for session resume."
                    )
                template = list(agent.resume_ask_command)
        elif mode == "edit":
            if not agent.edit_command:
                raise ValueError(f"Agent '{agent.name}' does not configure `edit_command`.")
            template = list(agent.edit_command)
        else:
            if not agent.ask_command:
                raise ValueError(f"Agent '{agent.name}' does not configure `ask_command`.")
            template = list(agent.ask_command)

        extra_flags: list[str] = []
        actual_model = model or agent.model
        effective_effort = effort or agent.default_effort or None
        if actual_model and agent.model_flag:
            extra_flags.extend(part.replace("{model}", actual_model) for part in agent.model_flag)
        if effective_effort and agent.effort_flag:
            extra_flags.extend(part.replace("{effort}", effective_effort) for part in agent.effort_flag)

        cmd = _insert_optional_flags(template, extra_flags)
        if session_id:
            cmd = [part.replace("{session_id}", session_id) for part in cmd]
        cmd[0] = _resolve_executable(cmd[0])

        temp_prompt_file: Path | None = None
        stdin_bytes: bytes | None = None

        try:
            if agent.input_mode == "arg":
                prompt_arg = prompt
                if len(prompt) > settings.arg_escape_threshold:
                    dirs = ensure_hub_dirs(workdir)
                    temp_prompt_file = dirs["tmp"] / f"prompt_{uuid.uuid4().hex[:8]}.md"
                    temp_prompt_file.write_text(prompt, encoding="utf-8")
                    prompt_arg = f"请阅读并执行文件 {temp_prompt_file} 中的完整任务指令。"

                if any("{prompt}" in part for part in cmd):
                    cmd = [part.replace("{prompt}", prompt_arg) for part in cmd]
                else:
                    cmd.append(prompt_arg)
            else:
                # Default: pass prompt via UTF-8 stdin pipe to avoid Windows arg limits & quoting bugs
                cmd = [part for part in cmd if part != "{prompt}"]
                stdin_bytes = prompt.encode("utf-8")

            env = os.environ.copy()
            env["PYTHONIOENCODING"] = "utf-8"
            env["PYTHONUTF8"] = "1"
            current_depth = int(env.get(settings.recursion_guard_env, "0") or "0")
            env[settings.recursion_guard_env] = str(current_depth + 1)
            for k, v in agent.env.items():
                env[k] = os.path.expandvars(v)

            timeout = agent.timeout_seconds or settings.default_timeout_seconds

            proc = await asyncio.create_subprocess_exec(
                *cmd,
                stdin=asyncio.subprocess.PIPE if stdin_bytes is not None else asyncio.subprocess.DEVNULL,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                cwd=str(workdir),
                env=env,
            )

            try:
                stdout_raw, stderr_raw = await asyncio.wait_for(
                    proc.communicate(input=stdin_bytes),
                    timeout=timeout,
                )
            except asyncio.TimeoutError:
                proc.kill()
                await proc.wait()
                return AgentResult(
                    output="",
                    actual_model=actual_model,
                    success=False,
                    error=f"CLI '{agent.name}' timed out after {timeout}s.",
                )

            stdout_text = stdout_raw.decode("utf-8", errors="replace").strip()
            stderr_text = stderr_raw.decode("utf-8", errors="replace").strip()

            detected_session = session_id
            if not detected_session:
                m = _SESSION_ID_RE.search(stderr_text) or _SESSION_ID_RE.search(stdout_text)
                if m:
                    detected_session = m.group(1)

            if proc.returncode != 0:
                err_detail = stderr_text or stdout_text or f"Exit code {proc.returncode}"
                return AgentResult(
                    output=stdout_text,
                    actual_model=actual_model,
                    session_id=detected_session,
                    stderr=stderr_text,
                    success=False,
                    error=f"CLI '{agent.name}' exited with code {proc.returncode}: {err_detail}",
                )

            return AgentResult(
                output=stdout_text,
                actual_model=actual_model,
                session_id=detected_session,
                stderr=stderr_text,
                success=True,
            )
        finally:
            if temp_prompt_file and temp_prompt_file.exists():
                try:
                    temp_prompt_file.unlink()
                except OSError:
                    pass
