"""CLI entrypoint for dual-mode (Streamable HTTP + stdio) agent-hub-mcp and `init` wizard."""

from __future__ import annotations

import argparse
import shutil
import sys
from importlib import resources
from pathlib import Path

from . import __version__
from .config import ConfigManager


def _default_config_path() -> Path:
    cwd_cfg = Path.cwd() / "agents.yaml"
    if cwd_cfg.exists():
        return cwd_cfg
    home_cfg = Path.home() / ".agent-hub" / "agents.yaml"
    if home_cfg.exists():
        return home_cfg
    repo_cfg = Path(__file__).resolve().parents[2] / "agents.yaml"
    if repo_cfg.exists():
        return repo_cfg
    return cwd_cfg


def _run_init(target_dir: Path, force: bool = False) -> int:
    target_dir = target_dir.expanduser().resolve()
    target_dir.mkdir(parents=True, exist_ok=True)

    templates_pkg = resources.files("agent_hub_mcp").joinpath("templates")
    copies = [
        ("agents.example.yaml", target_dir / "agents.yaml"),
        (".env.example", target_dir / ".env"),
    ]

    for src_name, dest in copies:
        if dest.exists() and not force:
            print(f"[skip] {dest} already exists (use --force to overwrite)")
            continue
        with resources.as_file(templates_pkg.joinpath(src_name)) as src_path:
            shutil.copyfile(src_path, dest)
        print(f"[created] {dest}")

    exe_hint = shutil.which("agent-hub-mcp") or "agent-hub-mcp"
    cfg_path = target_dir / "agents.yaml"
    print("\n=== Next Steps ===")
    print(f"1. Edit {target_dir / '.env'} to add API keys you use (e.g., DEEPSEEK_API_KEY).")
    print(f"2. Edit {cfg_path} to enable/disable agents or add new models (hot-reloaded).")
    print("\n3. Mount into your AI clients (choose HTTP single-server OR stdio mode):")
    print("   [Mode A: Streamable HTTP - recommended for multi-window concurrency]")
    print(f'     Start server:  "{exe_hint}" --transport http --port 8765 --config "{cfg_path}"')
    print("     Mount AGY:     agy mcp add --type http agent-hub http://127.0.0.1:8765/mcp")
    print("     Mount Codex:   codex mcp add agent-hub --url http://127.0.0.1:8765/mcp")
    print("     Mount Claude:  claude mcp add --transport http --scope user agent-hub http://127.0.0.1:8765/mcp")
    print("\n   [Mode B: stdio - zero background process]")
    print(f'     Mount AGY:     agy mcp add agent-hub "{exe_hint}" -- --transport stdio --config "{cfg_path}"')
    print(f'     Mount Codex:   codex mcp add agent-hub -- "{exe_hint}" --transport stdio --config "{cfg_path}"')
    print(f'     Mount Claude:  claude mcp add --scope user agent-hub -- "{exe_hint}" --transport stdio --config "{cfg_path}"')
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="agent-hub-mcp",
        description="Local dual-mode (Streamable HTTP + stdio) multi-agent MCP hub.",
    )
    parser.add_argument("--version", action="version", version=f"agent-hub-mcp {__version__}")
    parser.add_argument(
        "--transport",
        choices=["stdio", "http"],
        default="stdio",
        help="MCP transport mode: 'stdio' (default) or 'http' (Streamable HTTP single server).",
    )
    parser.add_argument(
        "--host",
        default="127.0.0.1",
        help="Host to bind in HTTP mode (default: 127.0.0.1).",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=8765,
        help="Port to bind in HTTP mode (default: 8765).",
    )
    parser.add_argument(
        "--config",
        type=str,
        default=None,
        help="Path to agents.yaml (default: ./agents.yaml or ~/.agent-hub/agents.yaml).",
    )
    parser.add_argument(
        "--env-file",
        type=str,
        default=None,
        help="Optional path to .env file for API keys.",
    )
    return parser


def main(argv: list[str] | None = None) -> None:
    raw_argv = list(sys.argv[1:] if argv is None else argv)

    # Lightweight subcommand dispatch for `agent-hub-mcp ui` (avoids importing heavy MCP SDK)
    if raw_argv and raw_argv[0] == "ui":
        import os
        import traceback

        ui_parser = argparse.ArgumentParser(
            prog="agent-hub-mcp ui",
            description="Launch the local Web configuration & meeting viewer UI.",
        )
        ui_parser.add_argument("--host", default="127.0.0.1", help="Host to bind (default: 127.0.0.1).")
        ui_parser.add_argument("--port", type=int, default=8766, help="Port to bind (default: 8766).")
        ui_parser.add_argument("--config", type=str, default=None, help="Path to agents.yaml.")
        ui_parser.add_argument("--env-file", type=str, default=None, help="Optional path to .env file.")
        ui_parser.add_argument("--no-browser", action="store_true", help="Do not auto-open the browser.")
        ui_args = ui_parser.parse_args(raw_argv[1:])

        log_path = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "agent-hub" / "ui.log"
        windowless = sys.stdout is None or sys.stderr is None
        if windowless:
            log_path.parent.mkdir(parents=True, exist_ok=True)
            log_fh = open(log_path, "a", encoding="utf-8", buffering=1)
            if sys.stdout is None:
                sys.stdout = log_fh
            if sys.stderr is None:
                sys.stderr = log_fh

        def _notify_error(msg: str) -> None:
            print(f"[agent-hub-mcp] Error: {msg}", file=sys.stderr, flush=True)
            if windowless and os.name == "nt":
                try:
                    import ctypes
                    ctypes.windll.user32.MessageBoxW(
                        0,
                        f"{msg}\n\n日志文件：{log_path}",
                        "Agent Hub MCP 启动失败",
                        0x10,
                    )
                except Exception:
                    pass

        try:
            from .ui import run_ui_server

            config_path = Path(ui_args.config) if ui_args.config else _default_config_path()
            config_manager = ConfigManager(config_path=config_path, env_path=ui_args.env_file)
            run_ui_server(
                config_manager,
                host=ui_args.host,
                port=ui_args.port,
                open_browser=not ui_args.no_browser,
                log_path=log_path,
                windowless=windowless,
            )
        except Exception as exc:
            traceback.print_exc(file=sys.stderr)
            _notify_error(str(exc))
            sys.exit(1)
        return

    # Lightweight subcommand dispatch for `agent-hub-mcp init`
    if raw_argv and raw_argv[0] == "init":
        init_parser = argparse.ArgumentParser(
            prog="agent-hub-mcp init",
            description="Initialize agents.yaml and .env templates.",
        )
        init_parser.add_argument(
            "--dir",
            type=str,
            default=str(Path.cwd()),
            help="Target directory for agents.yaml and .env (default: current directory).",
        )
        init_parser.add_argument(
            "--force",
            action="store_true",
            help="Overwrite existing agents.yaml / .env files.",
        )
        init_args = init_parser.parse_args(raw_argv[1:])
        sys.exit(_run_init(Path(init_args.dir), force=init_args.force))

    parser = build_parser()
    args = parser.parse_args(raw_argv)

    config_path = Path(args.config) if args.config else _default_config_path()
    try:
        config_manager = ConfigManager(config_path=config_path, env_path=args.env_file)
    except FileNotFoundError as exc:
        print(f"[agent-hub-mcp] Error: {exc}", file=sys.stderr)
        print("[agent-hub-mcp] Tip: run `agent-hub-mcp init` to generate starter configs.", file=sys.stderr)
        sys.exit(1)

    from .server import create_server

    mcp = create_server(config_manager)

    if args.transport == "http":
        print(
            f"[agent-hub-mcp] Starting Streamable HTTP server at http://{args.host}:{args.port}/mcp "
            f"(config: {config_manager.config_path})",
            file=sys.stderr,
            flush=True,
        )
        mcp.run(transport="streamable-http", host=args.host, port=args.port)
    else:
        mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
