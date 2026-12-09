"""Verification suite for Codex audit fixes:
1. Strict absolute `workdir` enforcement
2. Accurate `discuss` status (`ok` / `partial` / `failed`) & Round 2 skip on <2 survivors
3. Live Codex CLI multi-turn `session_id` resume
4. Live Claude Code `--strict-mcp-config` (HTTP recursion isolation)
"""

from __future__ import annotations

import asyncio
import sys
import tempfile
from pathlib import Path

from agent_hub_mcp.config import AgentConfig, ConfigManager, HubConfig, HubSettings
from agent_hub_mcp.discuss import run_discussion
from agent_hub_mcp.drivers import CliDriver, DriverRegistry
from agent_hub_mcp.server import create_server


async def main() -> None:
    repo_root = Path(__file__).resolve().parents[1]
    cfg_mgr = ConfigManager(repo_root / "agents.yaml")
    mcp = create_server(cfg_mgr)
    tools = {t.name: t.fn for t in mcp._tool_manager.list_tools()}

    print("=== 1. Testing strict absolute workdir validation ===")
    rel_res = await tools["call_agent"](
        agent="codex",
        prompt="hi",
        workdir=".",
    )
    print("Relative workdir result:", rel_res)
    assert not rel_res["success"] and "absolute path" in rel_res["error"]

    rel_mem = await tools["project_memory"](workdir="tests", action="read")
    assert not rel_mem["success"] and "absolute path" in rel_mem["error"]
    print("Relative workdir strictly rejected OK!")

    print("\n=== 2. Testing discuss status: failed & partial ===")
    with tempfile.TemporaryDirectory(prefix="agent-hub-audit-") as tmp_dir:
        workdir = Path(tmp_dir).resolve()
        reg = DriverRegistry()
        reg.register("cli", CliDriver())

        ok_agent = AgentConfig(
            name="ok_bot",
            driver="cli",
            input_mode="stdin",
            ask_command=[sys.executable, "-c", "print('VALID_OPINION')"],
        )
        bad_agent_1 = AgentConfig(
            name="bad_bot_1",
            driver="cli",
            input_mode="stdin",
            ask_command=[sys.executable, "-c", "import sys; sys.exit(2)"],
        )
        bad_agent_2 = AgentConfig(
            name="bad_bot_2",
            driver="cli",
            input_mode="stdin",
            ask_command=[sys.executable, "-c", "import sys; sys.exit(3)"],
        )
        test_cfg = HubConfig(
            settings=HubSettings(),
            agents={"ok_bot": ok_agent, "bad_bot_1": bad_agent_1, "bad_bot_2": bad_agent_2},
        )

        # Case A: All fail -> success=False, status='failed'
        all_fail = await run_discussion(
            registry=reg,
            cfg=test_cfg,
            topic="All fail test",
            agents=["bad_bot_1", "bad_bot_2"],
            workdir=workdir,
            mode="debate",
        )
        print("All-fail discuss:", {"success": all_fail["success"], "status": all_fail["status"], "rounds": len(all_fail["rounds"]), "failed": len(all_fail["failed_agents"])})
        assert all_fail["success"] is False
        assert all_fail["status"] == "failed"
        assert len(all_fail["rounds"]) == 1
        assert len(all_fail["failed_agents"]) == 2

        # Case B: Partial (1 ok, 1 fail) in debate -> status='partial', Round 2 skipped
        partial = await run_discussion(
            registry=reg,
            cfg=test_cfg,
            topic="Partial test",
            agents=["ok_bot", "bad_bot_1"],
            workdir=workdir,
            mode="debate",
        )
        print("Partial discuss:", {"success": partial["success"], "status": partial["status"], "rounds": len(partial["rounds"]), "warning": partial["warning"]})
        assert partial["success"] is True
        assert partial["status"] == "partial"
        assert len(partial["rounds"]) == 1
        assert partial["warning"] is not None

        print("\n=== 3. Testing live Claude Code with --strict-mcp-config ===")
        res_claude = await tools["call_agent"](
            agent="claude_code",
            prompt="Reply with ONLY the word: STRICT_MCP_OK",
            workdir=str(workdir),
            mode="ask",
            caller="audit_test",
        )
        print("Claude strict-mcp result:", {"success": res_claude["success"], "output": res_claude.get("output"), "duration": res_claude.get("duration_sec")})
        assert res_claude["success"] and "STRICT_MCP_OK" in res_claude["output"]

        print("\n=== 4. Testing live Codex CLI 2-turn session_id resume ===")
        turn1 = await tools["call_agent"](
            agent="codex",
            prompt="Remember this secret code for our next message: NEON-7749. Reply with ONLY: STORED",
            workdir=str(workdir),
            mode="ask",
            caller="audit_test",
        )
        print("Codex Turn 1:", {"success": turn1["success"], "session_id": turn1.get("session_id"), "output": turn1.get("output")})
        assert turn1["success"] and turn1.get("session_id"), f"Turn 1 failed or missing session_id: {turn1}"

        turn2 = await tools["call_agent"](
            agent="codex",
            prompt="What was the secret code I just asked you to remember? Reply with ONLY the code.",
            workdir=str(workdir),
            mode="ask",
            session_id=turn1["session_id"],
            caller="audit_test",
        )
        print("Codex Turn 2 (resumed):", {"success": turn2["success"], "session_id": turn2.get("session_id"), "output": turn2.get("output")})
        assert turn2["success"], f"Turn 2 resume failed: {turn2}"
        assert "NEON-7749" in turn2["output"], f"Codex did not remember secret across resume: {turn2['output']}"

    print("\nALL AUDIT FIX VERIFICATION TESTS PASSED!")


if __name__ == "__main__":
    asyncio.run(main())
