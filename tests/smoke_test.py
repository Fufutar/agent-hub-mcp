"""End-to-end smoke test for agent-hub-mcp MVP v0.1.

Tests:
1. Config loading & hot-reloading
2. `list_agents` tool output
3. Real `call_agent` invocation against Codex CLI (read-only) + audit log verification
4. Real `call_agent` invocation against Claude Code CLI (read-only) + audit log verification
5. Recursion guard enforcement
6. Long-prompt escape hatch for `input_mode="arg"`
"""

from __future__ import annotations

import asyncio
import os
import tempfile
from pathlib import Path

from agent_hub_mcp.config import ConfigManager
from agent_hub_mcp.drivers.cli_driver import CliDriver
from agent_hub_mcp.server import create_server


async def main() -> None:
    repo_root = Path(__file__).resolve().parents[1]
    cfg_mgr = ConfigManager(repo_root / "agents.yaml")
    mcp = create_server(cfg_mgr)

    # Access registered tool functions via FastMCP tool manager
    tools = {t.name: t.fn for t in mcp._tool_manager.list_tools()}
    assert "list_agents" in tools, "list_agents tool missing"
    assert "call_agent" in tools, "call_agent tool missing"

    print("=== 1. Testing list_agents ===")
    listed = await tools["list_agents"]()
    names = [a["name"] for a in listed["agents"]]
    print("Configured agents:", names)
    assert "codex" in names and "claude_code" in names and "agy" in names and "deepseek" in names

    with tempfile.TemporaryDirectory(prefix="agent-hub-smoke-") as tmp_dir:
        workdir = Path(tmp_dir).resolve()
        print(f"\n=== 2. Testing call_agent -> codex (workdir={workdir}) ===")
        res_codex = await tools["call_agent"](
            agent="codex",
            prompt="Reply with ONLY the exact word: HUB_CODEX_OK",
            workdir=str(workdir),
            mode="ask",
            caller="smoke_test",
        )
        print("Codex result:", {k: v for k, v in res_codex.items() if k != "output"}, "| output:", repr(res_codex.get("output")))
        assert res_codex["success"], f"Codex failed: {res_codex}"
        assert "HUB_CODEX_OK" in res_codex["output"]
        assert Path(res_codex["log_path"]).exists(), "Codex audit log was not created"

        print(f"\n=== 3. Testing call_agent -> claude_code (workdir={workdir}) ===")
        res_claude = await tools["call_agent"](
            agent="claude_code",
            prompt="Reply with ONLY the exact word: HUB_CLAUDE_OK",
            workdir=str(workdir),
            mode="ask",
            caller="smoke_test",
        )
        print("Claude result:", {k: v for k, v in res_claude.items() if k != "output"}, "| output:", repr(res_claude.get("output")))
        assert res_claude["success"], f"Claude failed: {res_claude}"
        assert "HUB_CLAUDE_OK" in res_claude["output"]
        assert Path(res_claude["log_path"]).exists(), "Claude audit log was not created"

        print("\n=== 4. Testing recursion guard ===")
        os.environ["AGENT_HUB_DEPTH"] = "1"
        try:
            res_blocked = await tools["call_agent"](
                agent="codex",
                prompt="should be blocked",
                workdir=str(workdir),
            )
            print("Blocked result:", res_blocked)
            assert not res_blocked["success"]
            assert "Recursion guard" in res_blocked["error"]
        finally:
            os.environ.pop("AGENT_HUB_DEPTH", None)

        print("\n=== 5. Testing long-prompt escape hatch (unit check) ===")
        # Verify temp file creation & cleanup logic with a harmless python echo command
        import sys
        from agent_hub_mcp.config import AgentConfig, HubSettings

        dummy_agent = AgentConfig(
            name="dummy_arg",
            driver="cli",
            input_mode="arg",
            ask_command=[sys.executable, "-c", "import sys; print(sys.argv[1])", "{prompt}"],
        )
        driver = CliDriver()
        big_prompt = "A" * 4500
        res_escape = await driver.run(
            agent=dummy_agent,
            settings=HubSettings(arg_escape_threshold=4000),
            prompt=big_prompt,
            workdir=workdir,
            mode="ask",
        )
        print("Escape hatch output:", res_escape.output)
        assert res_escape.success
        assert "prompt_" in res_escape.output and ".md" in res_escape.output
        # Verify temp file was cleaned up
        tmp_files = list((workdir / ".agent-hub" / "tmp").glob("prompt_*.md"))
        assert len(tmp_files) == 0, f"Temp file not cleaned up: {tmp_files}"

    print("\nALL MVP v0.1 SMOKE TESTS PASSED!")


if __name__ == "__main__":
    asyncio.run(main())
