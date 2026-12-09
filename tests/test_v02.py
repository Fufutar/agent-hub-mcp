"""End-to-end verification for agent-hub-mcp MVP v0.2 (discuss + project_memory + anthropic_api)."""

from __future__ import annotations

import asyncio
from pathlib import Path

from agent_hub_mcp.config import AgentConfig, ConfigManager, HubSettings
from agent_hub_mcp.drivers import AnthropicApiDriver
from agent_hub_mcp.server import create_server


async def main() -> None:
    repo_root = Path(__file__).resolve().parents[1]
    cfg_mgr = ConfigManager(repo_root / "agents.yaml")
    mcp = create_server(cfg_mgr)

    tools = {t.name: t.fn for t in mcp._tool_manager.list_tools()}
    print("=== 1. Registered MCP tools ===")
    print(sorted(tools.keys()))
    assert set(tools.keys()) == {"list_agents", "call_agent", "discuss", "project_memory"}

    # Use a dedicated demo project directory inside tests/demo_workspace so user can inspect the meeting file!
    demo_workdir = (repo_root / "tests" / "demo_workspace").resolve()
    demo_workdir.mkdir(parents=True, exist_ok=True)
    sample_file = demo_workdir / "notes.txt"
    sample_file.write_text("项目目标：实现一个教学用五级流水线 RISC-V CPU，要求支持标准 RV32I 指令集。\n", encoding="utf-8")

    print(f"\n=== 2. Testing discuss (2-round debate: codex vs claude_code) in {demo_workdir} ===")
    res_discuss = await tools["discuss"](
        topic="RISC-V 五级流水线中，Load-Use 数据冒险应该如何处理最稳妥？请控制在 120 字以内。",
        agents=["codex", "claude_code"],
        workdir=str(demo_workdir),
        mode="debate",
        context_files=["notes.txt"],
        caller="agy",
    )
    assert res_discuss["success"], f"discuss failed: {res_discuss}"
    assert len(res_discuss["rounds"]) == 2, f"Expected 2 rounds, got {len(res_discuss['rounds'])}"
    meeting_path = Path(res_discuss["meeting_path"])
    assert meeting_path.exists(), f"Meeting file missing: {meeting_path}"
    print("Meeting saved at:", meeting_path)
    for r in res_discuss["rounds"]:
        print(f"  Round {r['round']} ({r['title']}):")
        for resp in r["responses"]:
            preview = resp["output"].replace("\n", " ")[:90]
            print(f"    - {resp['agent']} ({resp['duration_sec']}s, ok={resp['success']}): {preview}...")

    print("\n=== 3. Testing project_memory (update_context -> read -> list_logs) ===")
    res_upd = await tools["project_memory"](
        workdir=str(demo_workdir),
        action="update_context",
        content="# RISC-V 课设共享黑板\n\n- 已决定：采用硬件 Hazard Detection Unit (1 周期 Stall) + EX/MEM & MEM/WB Forwarding。\n- 下一步：编写 `hazard_unit.v` 与仿真测试。",
    )
    assert res_upd["success"]

    res_read = await tools["project_memory"](workdir=str(demo_workdir), action="read", recent_logs=3)
    assert res_read["success"]
    assert "RISC-V 课设共享黑板" in res_read["context"]
    assert len(res_read["recent_meetings"]) >= 1
    print("Handoff bundle read OK! Recent meetings:", [m["file"] for m in res_read["recent_meetings"]])

    res_list = await tools["project_memory"](workdir=str(demo_workdir), action="list_logs")
    assert res_list["success"]
    assert len(res_list["meetings"]) >= 1

    print("\n=== 4. Testing anthropic_api driver graceful missing-key handling ===")
    anth_driver = AnthropicApiDriver()
    anth_res = await anth_driver.run(
        agent=AgentConfig(
            name="claude_api",
            driver="anthropic_api",
            api_key_env="NON_EXISTENT_CLAUDE_KEY_FOR_TEST",
            model="claude-sonnet-4-20250514",
        ),
        settings=HubSettings(),
        prompt="hi",
        workdir=demo_workdir,
    )
    assert not anth_res.success and "API key not found" in (anth_res.error or "")
    print("Anthropic driver missing-key check OK:", anth_res.error)

    print("\nALL MVP v0.2 VERIFICATION TESTS PASSED!")


if __name__ == "__main__":
    asyncio.run(main())
