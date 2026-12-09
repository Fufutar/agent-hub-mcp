"""Real live acceptance test:
1. Real DeepSeek API 2-turn session continuity + automatic audit log
2. Real 3-AI parallel discussion (codex + claude_code + deepseek) with status == 'ok'
3. Project memory handoff read bundling CONTEXT.md + recent logs + 3-AI meeting
"""

from __future__ import annotations

import asyncio
from pathlib import Path

from agent_hub_mcp.config import ConfigManager
from agent_hub_mcp.server import create_server


async def main() -> None:
    repo_root = Path(__file__).resolve().parents[1]
    cfg_mgr = ConfigManager(repo_root / "agents.yaml")
    mcp = create_server(cfg_mgr)
    tools = {t.name: t.fn for t in mcp._tool_manager.list_tools()}

    demo_workdir = (repo_root / "tests" / "demo_workspace").resolve()
    demo_workdir.mkdir(parents=True, exist_ok=True)

    print("=== 1. Testing REAL DeepSeek API (2-turn session + audit log) ===")
    ds1 = await tools["call_agent"](
        agent="deepseek",
        prompt="记住这个项目暗号：HUB-DS-2026。只回复：OK",
        workdir=str(demo_workdir),
        mode="ask",
        caller="acceptance_test",
    )
    print("DeepSeek Turn 1:", {k: v for k, v in ds1.items() if k != "output"}, "| output:", repr(ds1.get("output")))
    assert ds1["success"], f"DeepSeek Turn 1 failed: {ds1}"
    assert Path(ds1["log_path"]).exists()

    ds2 = await tools["call_agent"](
        agent="deepseek",
        prompt="刚才我让你记住的项目暗号是什么？只回复暗号本身。",
        workdir=str(demo_workdir),
        mode="ask",
        session_id=ds1["session_id"],
        caller="acceptance_test",
    )
    print("DeepSeek Turn 2:", {k: v for k, v in ds2.items() if k != "output"}, "| output:", repr(ds2.get("output")))
    assert ds2["success"], f"DeepSeek Turn 2 failed: {ds2}"
    assert "HUB-DS-2026" in ds2["output"], f"DeepSeek session continuity failed: {ds2['output']}"

    print("\n=== 2. Testing REAL 3-AI meeting (codex + claude_code + deepseek) ===")
    res_3ai = await tools["discuss"](
        topic="我们正在做一个开源多 AI MCP 枢纽，未来给普通用户用时，配置 API Key 最顺手的方式是什么？请用 80 字以内给一个最务实的建议。",
        agents=["codex", "claude_code", "deepseek"],
        workdir=str(demo_workdir),
        mode="parallel",
        caller="acceptance_test",
    )
    print("3-AI discuss status:", {"success": res_3ai["success"], "status": res_3ai["status"], "failed": res_3ai["failed_agents"], "meeting_path": res_3ai["meeting_path"]})
    assert res_3ai["success"] and res_3ai["status"] == "ok", f"3-AI discuss not ok: {res_3ai}"
    assert len(res_3ai["rounds"][0]["responses"]) == 3
    for r in res_3ai["rounds"][0]["responses"]:
        assert r["success"] and r["output"], f"Participant failed: {r}"
        print(f"  - {r['agent']} ({r['duration_sec']}s): {r['output'].replace(chr(10), ' ')[:100]}")

    print("\n=== 3. Testing project_memory handoff bundle ===")
    mem = await tools["project_memory"](workdir=str(demo_workdir), action="read", recent_logs=5)
    assert mem["success"]
    assert len(mem["recent_logs"]) >= 2
    assert len(mem["recent_meetings"]) >= 1
    print("Handoff bundle OK! Logs:", len(mem["recent_logs"]), "Meetings:", len(mem["recent_meetings"]))

    print("\nALL REAL DEEPSEEK + 3-AI ACCEPTANCE TESTS PASSED!")


if __name__ == "__main__":
    asyncio.run(main())
