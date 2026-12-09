"""Structured multi-AI meeting engine (parallel hearing & 2-round cross-critique debate)."""

from __future__ import annotations

import asyncio
import sys
import time
from pathlib import Path
from typing import Any

from .config import AgentConfig, HubConfig
from .drivers import DriverRegistry
from .memory import write_meeting_minutes

_MAX_CONTEXT_FILE_CHARS = 12000


def _log_progress(msg: str) -> None:
    """Print live discussion progress to stderr so users can watch in HTTP server terminal."""
    ts = time.strftime("%H:%M:%S")
    print(f"[agent-hub {ts}] {msg}", file=sys.stderr, flush=True)


def _parse_participant_spec(spec: str) -> tuple[str, str | None]:
    """Parse 'agent' or 'agent:model_override'."""
    if ":" in spec:
        name, model = spec.split(":", 1)
        return name.strip(), model.strip() or None
    return spec.strip(), None


def _load_context_files(workdir: Path, context_files: list[str] | None) -> tuple[str, list[str]]:
    """Safely read relative context files under workdir to include in discussion prompts."""
    if not context_files:
        return "", []

    sections: list[str] = []
    loaded_names: list[str] = []
    root = workdir.resolve()

    for rel in context_files:
        candidate = (root / rel).resolve()
        try:
            candidate.relative_to(root)
        except ValueError:
            sections.append(f"### File: `{rel}`\n(Skipped: path is outside project workdir)")
            continue

        if not candidate.exists() or not candidate.is_file():
            sections.append(f"### File: `{rel}`\n(Not found)")
            continue

        content = candidate.read_text(encoding="utf-8", errors="replace")
        if len(content) > _MAX_CONTEXT_FILE_CHARS:
            content = content[:_MAX_CONTEXT_FILE_CHARS] + "\n... (truncated)"
        loaded_names.append(rel)
        sections.append(f"### File: `{rel}`\n```\n{content}\n```")

    if not sections:
        return "", []
    return "\n\n## Attached Project Context Files\n\n" + "\n\n".join(sections), loaded_names


async def _query_one(
    *,
    registry: DriverRegistry,
    agent_cfg: AgentConfig,
    cfg: HubConfig,
    workdir: Path,
    prompt: str,
    model_override: str | None,
    effort: str | None,
    round_num: int,
) -> dict[str, Any]:
    start = time.monotonic()
    label = f"{agent_cfg.name}:{model_override}" if model_override else agent_cfg.name
    try:
        res = await registry.execute(
            agent=agent_cfg,
            settings=cfg.settings,
            prompt=prompt,
            workdir=workdir,
            mode="ask",
            model=model_override,
            effort=effort,
            session_id=None,
        )
        duration = time.monotonic() - start
        status = "OK" if res.success else "ERROR"
        _log_progress(f"[discuss R{round_num}] {label} finished ({status}, {duration:.1f}s)")
        return {
            "agent": agent_cfg.name,
            "requested_model": model_override,
            "actual_model": res.actual_model or "(cli default)",
            "duration_sec": round(duration, 2),
            "success": res.success,
            "output": res.output,
            "error": res.error,
        }
    except Exception as exc:
        duration = time.monotonic() - start
        _log_progress(f"[discuss R{round_num}] {label} failed ({duration:.1f}s): {exc}")
        return {
            "agent": agent_cfg.name,
            "requested_model": model_override,
            "actual_model": model_override or agent_cfg.model or "(cli default)",
            "duration_sec": round(duration, 2),
            "success": False,
            "output": "",
            "error": str(exc),
        }


async def run_discussion(
    *,
    registry: DriverRegistry,
    cfg: HubConfig,
    topic: str,
    agents: list[str],
    workdir: Path,
    mode: str = "parallel",
    effort: str | None = None,
    context_files: list[str] | None = None,
    caller: str = "unknown",
) -> dict[str, Any]:
    """Run a 1-round parallel hearing or a 2-round structured cross-critique debate."""
    if not agents:
        return {"success": False, "error": "`agents` must contain at least one participant."}

    parsed: list[tuple[AgentConfig, str | None, str]] = []
    for spec in agents:
        name, model_override = _parse_participant_spec(spec)
        if name not in cfg.agents:
            return {
                "success": False,
                "error": f"Unknown agent '{name}' in `agents`. Available: {list(cfg.agents.keys())}",
            }
        parsed.append((cfg.agents[name], model_override, spec))

    context_block, loaded_files = _load_context_files(workdir, context_files)
    participant_labels = [spec for _, _, spec in parsed]

    # --- Round 1: Open, grounded independent opinions ---
    _log_progress(f"[discuss] Starting {mode} meeting on '{topic[:50]}' with {participant_labels}")
    r1_prompt = (
        f"你正在参加一次多 AI 协作讨论（第 1 轮：独立建言）。\n"
        f"讨论风格要求：\n"
        f"1. 保持开放、活泛的思路，大胆提出你觉得真正有价值的方案、创意或切入角度，不必拘泥于固定模板。\n"
        f"2. 务必实事求是：如果附带了项目文件或代码，请紧扣真实材料说话，不要隔空泛谈或背诵教科书。\n"
        f"3. 简明直给，直接说清楚你的核心想法、关键权衡以及需要注意的坑。\n\n"
        f"## 议题\n{topic.strip()}"
        f"{context_block}"
    )

    r1_tasks = [
        _query_one(
            registry=registry,
            agent_cfg=agent_cfg,
            cfg=cfg,
            workdir=workdir,
            prompt=r1_prompt,
            model_override=model_override,
            effort=effort,
            round_num=1,
        )
        for agent_cfg, model_override, _ in parsed
    ]
    r1_responses = await asyncio.gather(*r1_tasks)

    rounds_data: list[dict[str, Any]] = [
        {
            "round": 1,
            "title": "独立建言 / 思路碰撞",
            "responses": r1_responses,
        }
    ]

    r1_ok_count = sum(1 for r in r1_responses if r["success"] and r.get("output"))
    warning: str | None = None

    # --- Round 2 (debate mode only): Constructive cross-review & idea synthesis ---
    if mode == "debate":
        if r1_ok_count < 2:
            warning = (
                f"Skipped Round 2 because only {r1_ok_count} participant(s) succeeded in Round 1 "
                "(at least 2 valid proposals are required for cross-discussion)."
            )
            _log_progress(f"[discuss] {warning}")
        else:
            _log_progress("[discuss] Starting Round 2: constructive cross-discussion...")
            r2_tasks = []
            for idx, (agent_cfg, model_override, _) in enumerate(parsed):
                if not (r1_responses[idx]["success"] and r1_responses[idx].get("output")):
                    continue
                peer_sections: list[str] = []
                for peer_idx, peer_resp in enumerate(r1_responses):
                    if peer_idx == idx:
                        continue
                    if peer_resp["success"] and peer_resp["output"]:
                        peer_sections.append(
                            f"### 队友 `{peer_resp['agent']}` 的观点：\n{peer_resp['output']}"
                        )

                if not peer_sections:
                    continue

                own_output = r1_responses[idx].get("output", "")
                r2_prompt = (
                    f"你正在参加多 AI 协作讨论（第 2 轮：思想碰撞与互补打磨）。\n"
                    f"讨论原则：\n"
                    f"1. 这是开放协作讨论，不是批斗大会——**完全允许认可、肯定和借鉴队友的好点子**，但**禁止空泛表扬和客套废话**。\n"
                    f"2. 认可某一点时，请具体说明它好在哪、可以怎么和你的思路融合；发现漏洞或不同看法时，实事求是指出来并给出具体改进思路。\n"
                    f"3. 不要为了凑字数硬挑刺，也不要和稀泥；如果队友的某部分方案更优，直接说明建议采纳。\n\n"
                    f"## 原始议题\n{topic.strip()}\n\n"
                    f"## 你在第 1 轮的观点\n{own_output}\n\n"
                    f"## 其他队友的第 1 轮观点\n\n" + "\n\n".join(peer_sections)
                )
                r2_tasks.append(
                    _query_one(
                        registry=registry,
                        agent_cfg=agent_cfg,
                        cfg=cfg,
                        workdir=workdir,
                        prompt=r2_prompt,
                        model_override=model_override,
                        effort=effort,
                        round_num=2,
                    )
                )

            if r2_tasks:
                r2_responses = await asyncio.gather(*r2_tasks)
                rounds_data.append(
                    {
                        "round": 2,
                        "title": "思想碰撞与互补打磨",
                        "responses": r2_responses,
                    }
                )

    # Compute accurate meeting health status instead of blindly returning success=True
    all_responses = [resp for rd in rounds_data for resp in rd["responses"]]
    failed_entries = [
        {"round": rd["round"], "agent": resp["agent"], "error": resp.get("error")}
        for rd in rounds_data
        for resp in rd["responses"]
        if not resp["success"]
    ]
    succeeded_total = sum(1 for resp in all_responses if resp["success"])

    if succeeded_total == 0:
        status = "failed"
        overall_success = False
    elif failed_entries or warning:
        status = "partial"
        overall_success = True
    else:
        status = "ok"
        overall_success = True

    meeting_path = write_meeting_minutes(
        workdir=workdir,
        topic=topic,
        caller=caller,
        mode=mode,
        participants=participant_labels,
        context_files=loaded_files,
        rounds_data=rounds_data,
    )
    _log_progress(f"[discuss] Meeting finished (status={status}) -> {meeting_path}")

    return {
        "success": overall_success,
        "status": status,
        "topic": topic,
        "mode": mode,
        "participants": participant_labels,
        "context_files": loaded_files,
        "meeting_path": str(meeting_path),
        "failed_agents": failed_entries,
        "warning": warning,
        "rounds": rounds_data,
    }
