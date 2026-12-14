"""Project-level shared memory, automatic call logging, meeting minutes, and filelock-safe sessions."""

from __future__ import annotations

import json
import re
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any

from filelock import FileLock

HUB_DIR_NAME = ".agent-hub"
CONTEXT_FILE_NAME = "CONTEXT.md"
RECENT_PROJECTS_FILE = Path.home() / ".agent-hub" / "recent_projects.json"


def load_recent_projects(limit: int = 20) -> list[str]:
    """Load recently accessed project directories (newest first, existing dirs only)."""
    if not RECENT_PROJECTS_FILE.exists():
        return []
    lock = FileLock(str(RECENT_PROJECTS_FILE) + ".lock", timeout=10)
    with lock:
        try:
            raw = json.loads(RECENT_PROJECTS_FILE.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            return []
    if not isinstance(raw, list):
        return []
    out: list[str] = []
    for item in raw:
        if isinstance(item, str) and Path(item).exists() and item not in out:
            out.append(item)
        if len(out) >= limit:
            break
    return out


def record_recent_project(workdir: Path, limit: int = 20) -> None:
    """Record a project workdir in ~/.agent-hub/recent_projects.json for quick UI switching."""
    try:
        RECENT_PROJECTS_FILE.parent.mkdir(parents=True, exist_ok=True)
        resolved = str(workdir.resolve())
        lock = FileLock(str(RECENT_PROJECTS_FILE) + ".lock", timeout=10)
        with lock:
            items: list[str] = []
            if RECENT_PROJECTS_FILE.exists():
                try:
                    raw = json.loads(RECENT_PROJECTS_FILE.read_text(encoding="utf-8"))
                    if isinstance(raw, list):
                        items = [str(x) for x in raw if isinstance(x, str)]
                except (json.JSONDecodeError, OSError):
                    items = []
            items = [resolved] + [x for x in items if x.lower() != resolved.lower()]
            RECENT_PROJECTS_FILE.write_text(
                json.dumps(items[:limit], ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
    except OSError:
        pass


def resolve_workdir(workdir: str) -> Path:
    """Validate and resolve the explicit absolute project workdir."""
    if not workdir or not workdir.strip():
        raise ValueError("`workdir` is required and must be an absolute project directory path.")
    raw = Path(workdir).expanduser()
    if not raw.is_absolute():
        raise ValueError(
            f"`workdir` must be an absolute path (got relative path: '{workdir}'). "
            "Pass the full project root directory to prevent cross-project mixups."
        )
    path = raw.resolve()
    if not path.exists() or not path.is_dir():
        raise ValueError(f"`workdir` does not exist or is not a directory: {path}")
    return path


def ensure_hub_dirs(workdir: Path) -> dict[str, Path]:
    """Ensure <workdir>/.agent-hub/{logs,meetings,sessions,tmp} exist."""
    root = workdir / HUB_DIR_NAME
    dirs = {
        "root": root,
        "logs": root / "logs",
        "meetings": root / "meetings",
        "sessions": root / "sessions",
        "tmp": root / "tmp",
    }
    for d in dirs.values():
        d.mkdir(parents=True, exist_ok=True)
    return dirs


def _sanitize_slug(value: str, max_len: int = 40) -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9\u4e00-\u9fff_-]+", "-", value.strip())
    cleaned = cleaned.strip("-") or "item"
    return cleaned[:max_len]


def write_call_log(
    *,
    workdir: Path,
    caller: str,
    agent: str,
    mode: str,
    actual_model: str,
    effort: str | None,
    session_id: str | None,
    duration_sec: float,
    success: bool,
    prompt: str,
    output: str,
    error: str | None = None,
) -> Path:
    """Write a deterministic Markdown audit log for every call_agent invocation."""
    dirs = ensure_hub_dirs(workdir)
    now = datetime.now()
    ts_file = now.strftime("%Y-%m-%d_%H%M%S")
    ts_human = now.strftime("%Y-%m-%d %H:%M:%S")
    short_id = uuid.uuid4().hex[:4]
    filename = f"{ts_file}_{_sanitize_slug(caller)}-to-{_sanitize_slug(agent)}_{short_id}.md"
    log_path = dirs["logs"] / filename

    status_label = "SUCCESS" if success else "ERROR"
    lines = [
        f"# Agent Call Log: {caller} -> {agent}",
        "",
        f"- **Time**: {ts_human}",
        f"- **Workdir**: `{workdir}`",
        f"- **Caller**: `{caller}`",
        f"- **Target Agent**: `{agent}`",
        f"- **Mode**: `{mode}`",
        f"- **Model**: `{actual_model or 'default'}`",
        f"- **Effort**: `{effort or 'default'}`",
        f"- **Session ID**: `{session_id or 'none'}`",
        f"- **Duration**: `{duration_sec:.2f}s`",
        f"- **Status**: `{status_label}`",
        "",
        "## Prompt",
        "",
        prompt.strip(),
        "",
        "## Output",
        "",
        output.strip() if output else "(empty)",
    ]
    if error:
        lines.extend(["", "## Error", "", f"```\n{error.strip()}\n```"])

    log_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    record_recent_project(workdir)
    return log_path


def write_meeting_minutes(
    *,
    workdir: Path,
    topic: str,
    caller: str,
    mode: str,
    participants: list[str],
    context_files: list[str],
    rounds_data: list[dict[str, Any]],
) -> Path:
    """Write structured Markdown meeting minutes to <workdir>/.agent-hub/meetings/."""
    dirs = ensure_hub_dirs(workdir)
    now = datetime.now()
    ts_file = now.strftime("%Y-%m-%d_%H%M%S")
    ts_human = now.strftime("%Y-%m-%d %H:%M:%S")
    short_id = uuid.uuid4().hex[:4]
    slug = _sanitize_slug(topic, max_len=24)
    filename = f"{ts_file}_{mode}_{slug}_{short_id}.md"
    meeting_path = dirs["meetings"] / filename

    lines = [
        f"# AI 会议纪要: {topic}",
        "",
        f"- **时间**: {ts_human}",
        f"- **项目目录**: `{workdir}`",
        f"- **发起人**: `{caller}`",
        f"- **会议模式**: `{mode}`",
        f"- **参会成员**: {', '.join(f'`{p}`' for p in participants)}",
    ]
    if context_files:
        lines.append(f"- **参考文件**: {', '.join(f'`{f}`' for f in context_files)}")
    lines.append("")

    for round_item in rounds_data:
        r_num = round_item["round"]
        r_title = round_item["title"]
        lines.append(f"---")
        lines.append("")
        lines.append(f"## 第 {r_num} 轮：{r_title}")
        lines.append("")
        for entry in round_item["responses"]:
            agent_label = entry["agent"]
            model_label = entry.get("actual_model") or "default"
            dur = entry.get("duration_sec", 0.0)
            status = "OK" if entry.get("success") else "ERROR"
            lines.append(f"### `{agent_label}` (model: `{model_label}` | {dur:.2f}s | {status})")
            lines.append("")
            if entry.get("success"):
                lines.append(entry.get("output", "").strip() or "(empty)")
            else:
                lines.append(f"> Error: {entry.get('error', 'unknown error')}")
            lines.append("")

    meeting_path.write_text("\n".join(lines), encoding="utf-8")
    record_recent_project(workdir)
    return meeting_path


def _extract_log_preview(log_path: Path, max_chars: int = 500) -> dict[str, str]:
    text = log_path.read_text(encoding="utf-8", errors="replace")
    title = text.splitlines()[0].lstrip("# ").strip() if text else log_path.name
    snippet = text[:max_chars] + ("..." if len(text) > max_chars else "")
    return {
        "file": log_path.name,
        "path": str(log_path),
        "title": title,
        "preview": snippet,
    }


def read_project_memory(workdir: Path, recent_logs: int = 5) -> dict[str, Any]:
    """Bundle CONTEXT.md + recent auto logs + recent meeting titles for instant handoff."""
    dirs = ensure_hub_dirs(workdir)
    context_path = dirs["root"] / CONTEXT_FILE_NAME
    lock = FileLock(str(context_path) + ".lock", timeout=15)

    with lock:
        if context_path.exists():
            context_text = context_path.read_text(encoding="utf-8", errors="replace")
        else:
            context_text = "(CONTEXT.md 尚未初始化，可使用 project_memory(action='update_context') 写入项目共享黑板。)"

    log_files = sorted(dirs["logs"].glob("*.md"), key=lambda p: p.stat().st_mtime, reverse=True)
    recent_log_items = [_extract_log_preview(p) for p in log_files[: max(0, recent_logs)]]

    meeting_files = sorted(dirs["meetings"].glob("*.md"), key=lambda p: p.stat().st_mtime, reverse=True)
    recent_meetings = [
        {
            "file": p.name,
            "path": str(p),
            "title": (p.read_text(encoding="utf-8", errors="replace").splitlines() or [p.name])[0].lstrip("# ").strip(),
        }
        for p in meeting_files[:3]
    ]

    record_recent_project(workdir)
    return {
        "workdir": str(workdir),
        "context_path": str(context_path),
        "context": context_text,
        "recent_logs": recent_log_items,
        "recent_meetings": recent_meetings,
    }


def update_project_context(workdir: Path, content: str, *, append: bool = False) -> Path:
    """Update or append <workdir>/.agent-hub/CONTEXT.md with filelock safety."""
    dirs = ensure_hub_dirs(workdir)
    context_path = dirs["root"] / CONTEXT_FILE_NAME
    lock = FileLock(str(context_path) + ".lock", timeout=15)

    with lock:
        if append and context_path.exists():
            existing = context_path.read_text(encoding="utf-8", errors="replace").rstrip()
            new_text = f"{existing}\n\n{content.strip()}\n"
        else:
            new_text = content.strip() + "\n"
        context_path.write_text(new_text, encoding="utf-8")
    return context_path


def list_project_logs(workdir: Path, limit: int = 20) -> dict[str, Any]:
    """List recent call logs and meeting minutes for a project."""
    dirs = ensure_hub_dirs(workdir)
    log_files = sorted(dirs["logs"].glob("*.md"), key=lambda p: p.stat().st_mtime, reverse=True)
    meeting_files = sorted(dirs["meetings"].glob("*.md"), key=lambda p: p.stat().st_mtime, reverse=True)

    return {
        "workdir": str(workdir),
        "logs": [{"file": p.name, "path": str(p)} for p in log_files[:limit]],
        "meetings": [{"file": p.name, "path": str(p)} for p in meeting_files[:limit]],
    }


def load_session_messages(workdir: Path, session_id: str) -> list[dict[str, Any]]:
    """Load persisted chat history for stateless API agents with filelock safety."""
    dirs = ensure_hub_dirs(workdir)
    session_file = dirs["sessions"] / f"{_sanitize_slug(session_id)}.jsonl"
    if not session_file.exists():
        return []
    lock = FileLock(str(session_file) + ".lock", timeout=15)
    messages: list[dict[str, Any]] = []
    with lock:
        for line in session_file.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                messages.append(json.loads(line))
            except json.JSONDecodeError:
                continue
    return messages


def append_session_messages(
    workdir: Path,
    session_id: str,
    new_messages: list[dict[str, Any]],
) -> Path:
    """Append chat messages to a session JSONL file with filelock safety."""
    dirs = ensure_hub_dirs(workdir)
    session_file = dirs["sessions"] / f"{_sanitize_slug(session_id)}.jsonl"
    lock = FileLock(str(session_file) + ".lock", timeout=15)
    with lock:
        with session_file.open("a", encoding="utf-8") as fh:
            for msg in new_messages:
                fh.write(json.dumps(msg, ensure_ascii=False) + "\n")
    return session_file


def extract_log_metadata(log_text: str) -> dict[str, str]:
    """Extract Target Agent and Session ID from a Markdown call log."""
    meta: dict[str, str] = {"agent": "", "session_id": ""}
    m_agent = re.search(r"-\s+\*\*Target Agent\*\*:\s*`([^`]+)`", log_text)
    if m_agent:
        meta["agent"] = m_agent.group(1).strip()
    m_sid = re.search(r"-\s+\*\*Session ID\*\*:\s*`([^`]+)`", log_text)
    if m_sid:
        sid = m_sid.group(1).strip()
        if sid and sid.lower() != "none":
            meta["session_id"] = sid
    return meta


def _extract_text_from_content(content: Any) -> str:
    if isinstance(content, str):
        return content.strip()
    if isinstance(content, list):
        parts: list[str] = []
        for block in content:
            if isinstance(block, str):
                parts.append(block)
            elif isinstance(block, dict):
                btype = str(block.get("type", ""))
                if btype in ("text", "input_text", "output_text", ""):
                    txt = block.get("text")
                    if isinstance(txt, str) and txt.strip():
                        parts.append(txt.strip())
        return "\n".join(parts).strip()
    return ""


def _parse_codex_jsonl(path: Path) -> list[dict[str, str]]:
    messages: list[dict[str, str]] = []
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            d = json.loads(line)
        except json.JSONDecodeError:
            continue
        if d.get("type") != "response_item":
            continue
        payload = d.get("payload")
        if not isinstance(payload, dict) or payload.get("type") != "message":
            continue
        role = payload.get("role")
        if role not in ("user", "assistant"):
            continue
        text = _extract_text_from_content(payload.get("content"))
        if not text:
            continue
        # Skip Codex internal XML context wrappers injected as user turns
        if role == "user" and text.startswith(("<environment_context>", "<permissions ", "<AGENTS.md")):
            continue
        messages.append(
            {
                "role": role,
                "timestamp": str(d.get("timestamp", "")),
                "content": text,
            }
        )
    return messages


def _parse_claude_jsonl(path: Path) -> list[dict[str, str]]:
    messages: list[dict[str, str]] = []
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            d = json.loads(line)
        except json.JSONDecodeError:
            continue
        dtype = d.get("type")
        if dtype not in ("user", "assistant"):
            continue
        msg = d.get("message")
        content = msg.get("content") if isinstance(msg, dict) else d.get("content")
        text = _extract_text_from_content(content)
        if not text:
            continue
        messages.append(
            {
                "role": dtype,
                "timestamp": str(d.get("timestamp", "")),
                "content": text,
            }
        )
    return messages


def _parse_api_jsonl(path: Path) -> list[dict[str, str]]:
    messages: list[dict[str, str]] = []
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            d = json.loads(line)
        except json.JSONDecodeError:
            continue
        role = d.get("role")
        if role not in ("user", "assistant"):
            continue
        text = _extract_text_from_content(d.get("content"))
        if text:
            messages.append({"role": role, "timestamp": "", "content": text})
    return messages


def read_agent_session(
    session_id: str,
    *,
    workdir: Path | None = None,
    agent: str | None = None,
    last_n: int = 20,
) -> dict[str, Any]:
    """Read live user/assistant transcript from local Codex, Claude Code, or API session JSONL (0 tokens)."""
    sid = (session_id or "").strip()
    if not sid or sid.lower() == "none":
        return {"ok": False, "error": "`session_id` is required."}
    # Basic safety against wildcard/path injection
    if any(ch in sid for ch in ("/", "\\", "..", "*", "?")):
        return {"ok": False, "error": f"Invalid `session_id`: '{sid}'."}

    candidates: list[tuple[str, Path]] = []
    hint = (agent or "").strip().lower()

    # 1) Project-local API sessions
    if workdir is not None and hint in ("", "auto", "deepseek", "glm", "claude_api", "openai_api", "anthropic_api"):
        api_dir = workdir / HUB_DIR_NAME / "sessions"
        if api_dir.exists():
            for p in api_dir.glob(f"*{sid}*.jsonl"):
                candidates.append(("api", p))

    # 2) Local Codex CLI sessions (~/.codex/sessions)
    if hint in ("", "auto", "codex"):
        codex_dir = Path.home() / ".codex" / "sessions"
        if codex_dir.exists():
            matches = sorted(
                codex_dir.rglob(f"*{sid}*.jsonl"),
                key=lambda p: p.stat().st_mtime,
                reverse=True,
            )
            for p in matches:
                candidates.append(("codex", p))

    # 3) Local Claude Code sessions (~/.claude/projects)
    if hint in ("", "auto", "claude", "claude_code"):
        claude_dir = Path.home() / ".claude" / "projects"
        if claude_dir.exists():
            matches = sorted(
                claude_dir.rglob(f"*{sid}*.jsonl"),
                key=lambda p: p.stat().st_mtime,
                reverse=True,
            )
            for p in matches:
                candidates.append(("claude_code", p))

    if not candidates:
        return {
            "ok": False,
            "error": f"No local session file found for session_id='{sid}' (searched API/Codex/Claude local stores).",
        }

    source_kind, session_path = candidates[0]
    if source_kind == "codex":
        all_msgs = _parse_codex_jsonl(session_path)
    elif source_kind == "claude_code":
        all_msgs = _parse_claude_jsonl(session_path)
    else:
        all_msgs = _parse_api_jsonl(session_path)

    total = len(all_msgs)
    sliced = all_msgs[-max(1, last_n) :] if last_n > 0 else all_msgs

    # Format clean Markdown transcript for both brains and UI viewer
    md_lines = [
        f"# 实时会话记录（`{source_kind}` · `{sid}`）",
        "",
        f"- **来源文件**: `{session_path}`",
        f"- **总消息数**: `{total}`（当前展示最近 `{len(sliced)}` 条）",
        "",
    ]
    for idx, m in enumerate(sliced, start=max(1, total - len(sliced) + 1)):
        role_label = "👤 User" if m["role"] == "user" else f"🤖 {source_kind}"
        ts_part = f" · `{m['timestamp'][:19]}`" if m.get("timestamp") else ""
        md_lines.extend([f"---", "", f"### #{idx} {role_label}{ts_part}", "", m["content"], ""])

    return {
        "ok": True,
        "source": source_kind,
        "session_id": sid,
        "session_path": str(session_path),
        "total_messages": total,
        "returned_messages": len(sliced),
        "messages": sliced,
        "markdown": "\n".join(md_lines),
    }
