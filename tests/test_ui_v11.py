"""Verification suite for v1.1:
1. Web UI HTML & /api/config (masked API key security check)
2. Live /api/fetch-models against DeepSeek API
3. Agent save -> hot-reload -> delete round-trip (including default_effort)
4. Workspace memory & meeting viewer APIs
"""

from __future__ import annotations

import asyncio
from pathlib import Path

import httpx

from agent_hub_mcp.config import ConfigManager
from agent_hub_mcp.ui import create_ui_app


async def main() -> None:
    repo_root = Path(__file__).resolve().parents[1]
    cfg_mgr = ConfigManager(repo_root / "agents.yaml")
    app = create_ui_app(cfg_mgr)

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://127.0.0.1:8766") as client:
        print("=== 1. GET / (HTML UI) ===")
        r_html = await client.get("/")
        assert r_html.status_code == 200 and "Agent Hub MCP" in r_html.text

        print("=== 2. GET /api/config (masked key check) ===")
        r_cfg = await client.get("/api/config")
        assert r_cfg.status_code == 200
        cfg_data = r_cfg.json()
        ds = next(a for a in cfg_data["agents"] if a["name"] == "deepseek")
        print("DeepSeek UI entry:", {"has_api_key": ds["has_api_key"], "masked_api_key": ds["masked_api_key"], "model": ds["model"]})
        assert ds["has_api_key"] is True
        assert "..." in ds["masked_api_key"] and len(ds["masked_api_key"]) < 15

        print("=== 3. POST /api/fetch-models (live DeepSeek /v1/models) ===")
        r_models = await client.post(
            "/api/fetch-models",
            json={"base_url": ds["base_url"], "api_key_env": ds["api_key_env"]},
        )
        m_data = r_models.json()
        print("Fetched DeepSeek models:", m_data)
        assert r_models.status_code == 200 and m_data["ok"] and len(m_data["models"]) >= 1

        print("=== 4. Save & Delete round-trip with default_effort ===")
        r_save = await client.post(
            "/api/agents/temp_glm_test",
            json={
                "driver": "openai_api",
                "description": "Temp test agent",
                "cost_tier": "cheap",
                "max_concurrency": 3,
                "base_url": "https://open.bigmodel.cn/api/paas/v4",
                "api_key_env": "TEMP_GLM_KEY",
                "model": "glm-4-plus",
                "default_effort": "high",
            },
        )
        assert r_save.status_code == 200 and r_save.json()["ok"]
        assert cfg_mgr.config.agents["temp_glm_test"].default_effort == "high"

        r_del = await client.delete("/api/agents/temp_glm_test")
        assert r_del.status_code == 200 and r_del.json()["ok"]
        assert "temp_glm_test" not in cfg_mgr.config.agents
        print("Save + default_effort + Delete round-trip OK!")

        print("=== 5. Workspace memory & meeting viewer API ===")
        demo_ws = str((repo_root / "tests" / "demo_workspace").resolve())
        r_mem = await client.get("/api/workspace/memory", params={"workdir": demo_ws})
        mem_data = r_mem.json()
        assert r_mem.status_code == 200 and mem_data["ok"]
        assert len(mem_data["meetings"]) >= 1
        first_meeting = mem_data["meetings"][0]["file"]
        r_doc = await client.get(
            "/api/workspace/file",
            params={"workdir": demo_ws, "kind": "meetings", "file": first_meeting},
        )
        doc_data = r_doc.json()
        assert r_doc.status_code == 200 and doc_data["ok"] and "会议纪要" in doc_data["content"]
        print("Loaded meeting in UI viewer OK:", first_meeting)

    print("\nALL v1.1 WEB UI & EFFORT TESTS PASSED!")


if __name__ == "__main__":
    asyncio.run(main())
