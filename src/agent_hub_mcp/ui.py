"""Lightweight local Web UI backend (Starlette + Uvicorn) for managing agents.yaml, .env, and viewing .agent-hub/."""

from __future__ import annotations

import asyncio
import json
import os
import socket
import sys
import tempfile
import threading
import time
import urllib.request
from importlib import resources
from pathlib import Path
from typing import Any

import yaml
from filelock import FileLock
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import HTMLResponse, JSONResponse
from starlette.routing import Route

from . import __version__
from .config import ConfigManager
from .memory import (
    ensure_hub_dirs,
    extract_log_metadata,
    list_project_logs,
    load_recent_projects,
    read_agent_session,
    read_project_memory,
    record_recent_project,
    resolve_workdir,
)


def _mask_secret(value: str) -> str:
    if not value:
        return ""
    if len(value) <= 8:
        return "*" * len(value)
    return f"{value[:4]}...{value[-4:]}"


def _read_env_dict(env_path: Path) -> dict[str, str]:
    result: dict[str, str] = {}
    if not env_path.exists():
        return result
    for line in env_path.read_text(encoding="utf-8", errors="replace").splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            continue
        k, v = stripped.split("=", 1)
        result[k.strip()] = v.strip().strip('"').strip("'")
    return result


def _upsert_env_key(env_path: Path, key: str, value: str) -> None:
    env_path.parent.mkdir(parents=True, exist_ok=True)
    lock = FileLock(str(env_path) + ".lock", timeout=15)
    with lock:
        lines = env_path.read_text(encoding="utf-8", errors="replace").splitlines() if env_path.exists() else []
        updated = False
        new_lines: list[str] = []
        for line in lines:
            stripped = line.strip()
            if stripped and not stripped.startswith("#") and "=" in stripped:
                k = stripped.split("=", 1)[0].strip()
                if k == key:
                    new_lines.append(f"{key}={value}")
                    updated = True
                    continue
            new_lines.append(line)
        if not updated:
            new_lines.append(f"{key}={value}")
        env_path.write_text("\n".join(new_lines) + "\n", encoding="utf-8")
    os.environ[key] = value


def _load_raw_yaml(config_path: Path) -> dict[str, Any]:
    if not config_path.exists():
        return {"settings": {}, "agents": {}}
    return yaml.safe_load(config_path.read_text(encoding="utf-8")) or {"settings": {}, "agents": {}}


def _save_raw_yaml(config_path: Path, data: dict[str, Any]) -> None:
    lock = FileLock(str(config_path) + ".lock", timeout=15)
    with lock:
        text = yaml.safe_dump(data, allow_unicode=True, sort_keys=False, width=120)
        config_path.write_text(text, encoding="utf-8")


def _sync_codex_timeout(timeout_sec: int) -> bool:
    """If ~/.codex/config.toml has [mcp_servers.agent-hub], sync its tool_timeout_sec."""
    import re
    import tomllib

    cfg_path = Path.home() / ".codex" / "config.toml"
    if not cfg_path.exists():
        return False
    lock = FileLock(str(cfg_path) + ".lock", timeout=10)
    with lock:
        text = cfg_path.read_text(encoding="utf-8")
        section_re = re.compile(r"(?ms)(^\[mcp_servers\.agent-hub\]\s*\r?\n)(.*?)(?=^\[|\Z)")
        m = section_re.search(text)
        if not m:
            return False
        header, body = m.group(1), m.group(2)
        if re.search(r"(?m)^tool_timeout_sec\s*=", body):
            new_body = re.sub(r"(?m)^tool_timeout_sec\s*=\s*\d+", f"tool_timeout_sec = {timeout_sec}", body)
        else:
            new_body = body.rstrip() + f"\ntool_timeout_sec = {timeout_sec}\n\n"
        new_text = text[: m.start()] + header + new_body + text[m.end() :]
        tomllib.loads(new_text)  # validate TOML before writing
        cfg_path.write_text(new_text, encoding="utf-8")
    return True


def create_ui_app(
    config_manager: ConfigManager,
    *,
    on_shutdown_request: Any = None,
) -> Starlette:
    _registry_box: list[Any] = []

    def _get_registry() -> Any:
        if not _registry_box:
            from .drivers import AnthropicApiDriver, CliDriver, DriverRegistry, OpenAIApiDriver

            reg = DriverRegistry()
            reg.register("cli", CliDriver())
            reg.register("openai_api", OpenAIApiDriver())
            reg.register("anthropic_api", AnthropicApiDriver())
            _registry_box.append(reg)
        return _registry_box[0]

    async def index(_request: Request) -> HTMLResponse:
        html_file = resources.files("agent_hub_mcp").joinpath("templates/ui.html")
        return HTMLResponse(html_file.read_text(encoding="utf-8"))

    async def health(_request: Request) -> JSONResponse:
        return JSONResponse(
            {
                "ok": True,
                "app": "agent-hub-ui",
                "version": __version__,
                "config_path": str(config_manager.config_path),
            }
        )

    async def get_config(_request: Request) -> JSONResponse:
        cfg = config_manager.config
        env_path = config_manager.env_path or (config_manager.config_path.parent / ".env")
        env_map = _read_env_dict(env_path)

        agents_out: list[dict[str, Any]] = []
        for name, a in cfg.agents.items():
            key_val = env_map.get(a.api_key_env, "") or os.environ.get(a.api_key_env, "") if a.api_key_env else ""
            agents_out.append(
                {
                    "name": name,
                    "driver": a.driver,
                    "description": a.description,
                    "cost_tier": a.cost_tier,
                    "best_for": a.best_for,
                    "max_concurrency": a.max_concurrency,
                    "timeout_seconds": a.timeout_seconds,
                    "input_mode": a.input_mode,
                    "ask_command": a.ask_command,
                    "edit_command": a.edit_command,
                    "resume_ask_command": a.resume_ask_command,
                    "resume_edit_command": a.resume_edit_command,
                    "model_flag": a.model_flag,
                    "effort_flag": a.effort_flag,
                    "base_url": a.base_url,
                    "base_url_env": a.base_url_env,
                    "api_key_env": a.api_key_env,
                    "has_api_key": bool(key_val),
                    "masked_api_key": _mask_secret(key_val),
                    "model": a.model,
                    "available_models": a.available_models,
                    "default_effort": a.default_effort,
                    "effort_options": a.effort_options,
                }
            )
        demo_ws = config_manager.config_path.parent / "tests" / "demo_workspace"
        return JSONResponse(
            {
                "config_path": str(config_manager.config_path),
                "env_path": str(env_path),
                "default_workdir": str(demo_ws.resolve()) if demo_ws.exists() else str(config_manager.config_path.parent),
                "settings": {
                    "default_timeout_seconds": cfg.settings.default_timeout_seconds,
                    "default_recent_logs": cfg.settings.default_recent_logs,
                    "arg_escape_threshold": cfg.settings.arg_escape_threshold,
                },
                "agents": agents_out,
            }
        )

    async def save_settings(request: Request) -> JSONResponse:
        body: dict[str, Any] = await request.json()
        timeout_sec = int(body.get("default_timeout_seconds", 300))
        if timeout_sec < 30 or timeout_sec > 3600:
            return JSONResponse(
                {"ok": False, "error": "超时时间需在 30 ~ 3600 秒之间。"},
                status_code=400,
            )
        raw = _load_raw_yaml(config_manager.config_path)
        raw.setdefault("settings", {})["default_timeout_seconds"] = timeout_sec
        _save_raw_yaml(config_manager.config_path, raw)
        config_manager.reload(force=True)

        codex_synced = False
        try:
            codex_synced = _sync_codex_timeout(timeout_sec)
        except Exception:
            codex_synced = False

        return JSONResponse(
            {
                "ok": True,
                "default_timeout_seconds": timeout_sec,
                "codex_synced": codex_synced,
            }
        )

    async def save_agent(request: Request) -> JSONResponse:
        name = request.path_params["name"].strip()
        if not name:
            return JSONResponse({"ok": False, "error": "Agent name is required."}, status_code=400)

        body: dict[str, Any] = await request.json()
        driver = str(body.get("driver", "openai_api")).strip()
        entry: dict[str, Any] = {
            "driver": driver,
            "description": str(body.get("description", "")).strip(),
            "cost_tier": str(body.get("cost_tier", "medium")).strip() or "medium",
            "best_for": [s.strip() for s in (body.get("best_for") or []) if str(s).strip()],
            "max_concurrency": max(1, int(body.get("max_concurrency", 2))),
        }
        if body.get("model"):
            entry["model"] = str(body["model"]).strip()
        if body.get("available_models"):
            entry["available_models"] = [str(m).strip() for m in body["available_models"] if str(m).strip()]
        if body.get("default_effort"):
            entry["default_effort"] = str(body["default_effort"]).strip()
        if body.get("effort_options"):
            entry["effort_options"] = [str(e).strip() for e in body["effort_options"] if str(e).strip()]

        if driver == "cli":
            entry["input_mode"] = str(body.get("input_mode", "stdin")).strip() or "stdin"
            entry["ask_command"] = [str(x) for x in (body.get("ask_command") or []) if str(x)]
            if body.get("edit_command"):
                entry["edit_command"] = [str(x) for x in body["edit_command"] if str(x)]
            if body.get("resume_ask_command"):
                entry["resume_ask_command"] = [str(x) for x in body["resume_ask_command"] if str(x)]
            if body.get("resume_edit_command"):
                entry["resume_edit_command"] = [str(x) for x in body["resume_edit_command"] if str(x)]
            if body.get("model_flag"):
                entry["model_flag"] = [str(x) for x in body["model_flag"] if str(x)]
            if body.get("effort_flag"):
                entry["effort_flag"] = [str(x) for x in body["effort_flag"] if str(x)]
        else:
            if body.get("base_url"):
                entry["base_url"] = str(body["base_url"]).strip()
            if body.get("base_url_env"):
                entry["base_url_env"] = str(body["base_url_env"]).strip()
            api_key_env = str(body.get("api_key_env", "")).strip() or f"{name.upper()}_API_KEY"
            entry["api_key_env"] = api_key_env

            new_api_key = str(body.get("api_key", "")).strip()
            if new_api_key:
                env_path = config_manager.env_path or (config_manager.config_path.parent / ".env")
                _upsert_env_key(env_path, api_key_env, new_api_key)

        raw = _load_raw_yaml(config_manager.config_path)
        raw.setdefault("agents", {})[name] = entry
        _save_raw_yaml(config_manager.config_path, raw)
        config_manager.reload(force=True)
        return JSONResponse({"ok": True, "name": name})

    async def delete_agent(request: Request) -> JSONResponse:
        name = request.path_params["name"].strip()
        raw = _load_raw_yaml(config_manager.config_path)
        agents = raw.get("agents") or {}
        if name not in agents:
            return JSONResponse({"ok": False, "error": f"Agent '{name}' not found."}, status_code=404)
        del agents[name]
        _save_raw_yaml(config_manager.config_path, raw)
        config_manager.reload(force=True)
        return JSONResponse({"ok": True, "deleted": name})

    async def fetch_models(request: Request) -> JSONResponse:
        body: dict[str, Any] = await request.json()
        base_url = str(body.get("base_url", "")).strip().rstrip("/")
        api_key = str(body.get("api_key", "")).strip()
        api_key_env = str(body.get("api_key_env", "")).strip()

        if not api_key and api_key_env:
            env_path = config_manager.env_path or (config_manager.config_path.parent / ".env")
            env_map = _read_env_dict(env_path)
            api_key = env_map.get(api_key_env, "") or os.environ.get(api_key_env, "")

        if not base_url:
            return JSONResponse({"ok": False, "error": "请先填写 API 请求地址 (base_url)"}, status_code=400)
        if not api_key:
            return JSONResponse({"ok": False, "error": "请先填写 API Key（或先在 .env 中配置）"}, status_code=400)

        url = f"{base_url}/models" if base_url.endswith("/v1") else f"{base_url}/v1/models"
        import httpx

        try:
            async with httpx.AsyncClient(timeout=20) as client:
                resp = await client.get(url, headers={"Authorization": f"Bearer {api_key}"})
                if resp.status_code == 404 and not base_url.endswith("/v1"):
                    resp = await client.get(f"{base_url}/models", headers={"Authorization": f"Bearer {api_key}"})
                resp.raise_for_status()
                data = resp.json()
        except Exception as exc:
            return JSONResponse({"ok": False, "error": f"拉取模型失败: {exc}"}, status_code=502)

        models = sorted({str(item["id"]) for item in (data.get("data") or []) if isinstance(item, dict) and item.get("id")})
        return JSONResponse({"ok": True, "models": models})

    async def test_agent(request: Request) -> JSONResponse:
        body: dict[str, Any] = await request.json()
        name = str(body.get("name", "")).strip()
        cfg = config_manager.reload(force=True)
        if name not in cfg.agents:
            return JSONResponse({"ok": False, "error": f"请先保存成员 '{name}' 再测试。"}, status_code=404)

        agent_cfg = cfg.agents[name]
        start = time.monotonic()
        with tempfile.TemporaryDirectory(prefix="agent-hub-ui-test-") as tmp:
            res = await _get_registry().execute(
                agent=agent_cfg,
                settings=cfg.settings,
                prompt="Reply with ONLY the word: OK",
                workdir=Path(tmp).resolve(),
                mode="ask",
                model=body.get("model") or None,
                effort=body.get("effort") or None,
            )
        duration = round(time.monotonic() - start, 2)
        return JSONResponse(
            {
                "ok": res.success,
                "duration_sec": duration,
                "actual_model": res.actual_model or "(cli default)",
                "output": res.output[:300],
                "error": res.error,
            }
        )

    async def recent_projects(_request: Request) -> JSONResponse:
        items = load_recent_projects(limit=20)
        demo_ws = config_manager.config_path.parent / "tests" / "demo_workspace"
        if demo_ws.exists():
            demo_str = str(demo_ws.resolve())
            if not any(x.lower() == demo_str.lower() for x in items):
                items.append(demo_str)
        return JSONResponse({"ok": True, "projects": items})

    async def browse_folder(request: Request) -> JSONResponse:
        initial_dir = ""
        try:
            body = await request.json()
            initial_dir = str(body.get("initial_dir", "")).strip()
        except Exception:
            pass

        script = (
            "import sys, tkinter as tk; from tkinter import filedialog; "
            "r = tk.Tk(); r.withdraw(); r.attributes('-topmost', True); "
            "init = sys.argv[1] if len(sys.argv) > 1 and sys.argv[1] else None; "
            "p = filedialog.askdirectory(title='选择项目根目录', initialdir=init); "
            "print(p or '')"
        )
        try:
            proc = await asyncio.create_subprocess_exec(
                sys.executable,
                "-c",
                script,
                initial_dir,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            stdout_raw, stderr_raw = await asyncio.wait_for(proc.communicate(), timeout=120)
        except Exception as exc:
            return JSONResponse({"ok": False, "error": f"打开文件夹选择器失败: {exc}"}, status_code=500)

        if proc.returncode != 0:
            err = stderr_raw.decode("utf-8", errors="replace").strip()
            return JSONResponse({"ok": False, "error": f"文件夹选择器报错: {err}"}, status_code=500)

        chosen = stdout_raw.decode("utf-8", errors="replace").strip()
        if not chosen:
            return JSONResponse({"ok": True, "canceled": True, "path": ""})

        resolved = str(Path(chosen).resolve())
        record_recent_project(Path(resolved))
        return JSONResponse({"ok": True, "canceled": False, "path": resolved})

    async def workspace_memory(request: Request) -> JSONResponse:
        workdir_str = request.query_params.get("workdir", "").strip()
        try:
            workdir = resolve_workdir(workdir_str)
        except ValueError as exc:
            return JSONResponse({"ok": False, "error": str(exc)}, status_code=400)

        mem = read_project_memory(workdir, recent_logs=20)
        listed = list_project_logs(workdir, limit=50)
        return JSONResponse(
            {
                "ok": True,
                "workdir": str(workdir),
                "context": mem["context"],
                "meetings": listed["meetings"],
                "logs": listed["logs"],
            }
        )

    async def workspace_file(request: Request) -> JSONResponse:
        workdir_str = request.query_params.get("workdir", "").strip()
        kind = request.query_params.get("kind", "").strip()
        filename = request.query_params.get("file", "").strip()
        try:
            workdir = resolve_workdir(workdir_str)
        except ValueError as exc:
            return JSONResponse({"ok": False, "error": str(exc)}, status_code=400)

        dirs = ensure_hub_dirs(workdir)
        if kind == "context":
            target = dirs["root"] / "CONTEXT.md"
            content = target.read_text(encoding="utf-8", errors="replace") if target.exists() else "(尚未创建 CONTEXT.md)"
            return JSONResponse({"ok": True, "title": "CONTEXT.md", "content": content})

        if kind not in ("meetings", "logs") or not filename:
            return JSONResponse({"ok": False, "error": "Invalid kind or filename."}, status_code=400)

        base_dir = dirs[kind].resolve()
        target = (base_dir / filename).resolve()
        try:
            target.relative_to(base_dir)
        except ValueError:
            return JSONResponse({"ok": False, "error": "Path traversal blocked."}, status_code=403)
        if not target.exists():
            return JSONResponse({"ok": False, "error": "File not found."}, status_code=404)

        content = target.read_text(encoding="utf-8", errors="replace")
        meta = extract_log_metadata(content) if kind == "logs" else {"agent": "", "session_id": ""}
        sid = meta["session_id"]
        target_agent = meta["agent"]
        resume_cmd = ""
        if sid:
            if target_agent == "codex":
                resume_cmd = f"codex resume {sid}"
            elif target_agent == "claude_code":
                resume_cmd = f"claude --resume {sid}"
            elif target_agent == "agy":
                resume_cmd = f"agy --resume {sid}"

        return JSONResponse(
            {
                "ok": True,
                "title": target.name,
                "path": str(target),
                "content": content,
                "session_id": sid,
                "target_agent": target_agent,
                "resume_cmd": resume_cmd,
            }
        )

    async def read_session_api(request: Request) -> JSONResponse:
        sid = request.query_params.get("session_id", "").strip()
        agent = request.query_params.get("agent", "").strip() or None
        workdir_str = request.query_params.get("workdir", "").strip()
        last_n = int(request.query_params.get("last_n", "30") or "30")

        wd: Path | None = None
        if workdir_str:
            try:
                wd = resolve_workdir(workdir_str)
            except ValueError:
                wd = None

        data = read_agent_session(session_id=sid, workdir=wd, agent=agent, last_n=last_n)
        status = 200 if data.get("ok") else 404
        return JSONResponse(data, status_code=status)

    async def shutdown_server(_request: Request) -> JSONResponse:
        if callable(on_shutdown_request):
            threading.Timer(0.2, on_shutdown_request).start()
        else:
            threading.Timer(0.2, lambda: os._exit(0)).start()
        return JSONResponse({"ok": True, "message": "Agent Hub UI server stopping..."})

    return Starlette(
        routes=[
            Route("/", index),
            Route("/api/health", health),
            Route("/api/config", get_config),
            Route("/api/settings", save_settings, methods=["POST"]),
            Route("/api/agents/{name}", save_agent, methods=["POST"]),
            Route("/api/agents/{name}", delete_agent, methods=["DELETE"]),
            Route("/api/fetch-models", fetch_models, methods=["POST"]),
            Route("/api/test-agent", test_agent, methods=["POST"]),
            Route("/api/recent-projects", recent_projects),
            Route("/api/browse-folder", browse_folder, methods=["POST"]),
            Route("/api/workspace/memory", workspace_memory),
            Route("/api/workspace/file", workspace_file),
            Route("/api/session/read", read_session_api),
            Route("/api/shutdown", shutdown_server, methods=["POST"]),
        ]
    )


def _is_port_open(host: str, port: int) -> bool:
    try:
        with socket.create_connection((host, port), timeout=0.35):
            return True
    except OSError:
        return False


def _probe_agent_hub_health(host: str, port: int, timeout: float = 0.6) -> bool:
    """Verify http://host:port/api/health responds with app == 'agent-hub-ui' (bypassing proxies)."""
    url = f"http://{host}:{port}/api/health"
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(url, timeout=timeout) as resp:
            if resp.status != 200:
                return False
            data = json.loads(resp.read().decode("utf-8", errors="replace"))
            return data.get("app") == "agent-hub-ui"
    except Exception:
        return False


def run_ui_server(
    config_manager: ConfigManager,
    *,
    host: str = "127.0.0.1",
    port: int = 8766,
    open_browser: bool = True,
    log_path: Path | None = None,
    windowless: bool = False,
) -> None:
    import webbrowser
    import uvicorn

    t0 = time.monotonic()
    url = f"http://{host}:{port}"

    # Fast path: reuse an already-healthy instance
    if _probe_agent_hub_health(host, port):
        if open_browser:
            webbrowser.open(url)
        return

    lock_dir = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "agent-hub"
    lock_dir.mkdir(parents=True, exist_ok=True)
    startup_lock = FileLock(str(lock_dir / f"ui_{port}.lock"), timeout=10)

    server_ref: list[Any] = []

    def _trigger_exit() -> None:
        if server_ref:
            server_ref[0].should_exit = True

    with startup_lock:
        # Re-check after acquiring lock (handles rapid double-clicks)
        if _probe_agent_hub_health(host, port):
            if open_browser:
                webbrowser.open(url)
            return

        if _is_port_open(host, port):
            raise RuntimeError(
                f"端口 {port} 已被其他程序占用，无法启动 Agent Hub UI。请关闭占用端口的程序或换一个端口（--port）。"
            )

        app = create_ui_app(config_manager, on_shutdown_request=_trigger_exit)
        uv_config = uvicorn.Config(
            app,
            host=host,
            port=port,
            log_level="warning",
            use_colors=False,
        )
        server = uvicorn.Server(uv_config)
        server_ref.append(server)

        def _open_when_ready() -> None:
            deadline = time.monotonic() + 15.0
            while time.monotonic() < deadline:
                if server.started and _probe_agent_hub_health(host, port, timeout=0.4):
                    elapsed = time.monotonic() - t0
                    print(f"[agent-hub-mcp] UI ready at {url} in {elapsed:.2f}s", flush=True)
                    if open_browser:
                        webbrowser.open(url)
                    return
                if server.should_exit:
                    return
                time.sleep(0.05)
            print(f"[agent-hub-mcp] UI startup timed out after 15s at {url}", file=sys.stderr, flush=True)

        threading.Thread(target=_open_when_ready, daemon=True).start()

        # Release startup lock once Uvicorn begins serving so subsequent double-clicks don't block
        # Note: FileLock is released right before server.run() starts; inside _open_when_ready we wait for server.started.
        pass

    print(
        f"[agent-hub-mcp] Starting Local UI at {url} (config: {config_manager.config_path}, "
        f"init: {time.monotonic() - t0:.2f}s)",
        flush=True,
    )
    server.run()
