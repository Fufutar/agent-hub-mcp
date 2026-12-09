"""Configuration models and mtime-based hot-reloading for agents.yaml."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml
from dotenv import load_dotenv


@dataclass
class HubSettings:
    default_timeout_seconds: int = 300
    recursion_guard_env: str = "AGENT_HUB_DEPTH"
    max_depth: int = 1
    default_recent_logs: int = 5
    arg_escape_threshold: int = 4000


@dataclass
class AgentConfig:
    name: str
    driver: str  # "cli" | "openai_api" | "anthropic_api"
    description: str = ""
    cost_tier: str = "medium"
    best_for: list[str] = field(default_factory=list)
    max_concurrency: int = 2
    timeout_seconds: int | None = None

    # CLI driver fields
    input_mode: str = "stdin"  # "stdin" | "arg"
    ask_command: list[str] = field(default_factory=list)
    edit_command: list[str] = field(default_factory=list)
    resume_ask_command: list[str] = field(default_factory=list)
    resume_edit_command: list[str] = field(default_factory=list)
    model_flag: list[str] = field(default_factory=list)
    effort_flag: list[str] = field(default_factory=list)
    env: dict[str, str] = field(default_factory=dict)

    # API driver fields
    base_url: str = ""
    base_url_env: str = ""
    api_key_env: str = ""
    model: str = ""
    available_models: list[str] = field(default_factory=list)
    default_effort: str = ""
    effort_options: list[str] = field(default_factory=list)

    @property
    def supports_edit(self) -> bool:
        return self.driver == "cli" and bool(self.edit_command)

    @property
    def supports_effort(self) -> bool:
        return bool(self.effort_flag) or bool(self.effort_options) or self.driver == "openai_api"

    def resolve_base_url(self) -> str:
        if self.base_url:
            return self.base_url.rstrip("/")
        if self.base_url_env:
            return os.environ.get(self.base_url_env, "").rstrip("/")
        return ""

    def resolve_api_key(self) -> str:
        if self.api_key_env:
            return os.environ.get(self.api_key_env, "")
        return ""


@dataclass
class HubConfig:
    settings: HubSettings = field(default_factory=HubSettings)
    agents: dict[str, AgentConfig] = field(default_factory=dict)


class ConfigManager:
    """Loads agents.yaml + optional .env and hot-reloads whenever the YAML changes."""

    def __init__(self, config_path: str | Path, env_path: str | Path | None = None) -> None:
        self.config_path = Path(config_path).expanduser().resolve()
        if env_path is not None:
            self.env_path: Path | None = Path(env_path).expanduser().resolve()
        else:
            self.env_path = self.config_path.parent / ".env"

        self._last_mtime: float = -1.0
        self._last_env_mtime: float = -1.0
        self._config: HubConfig = HubConfig()
        self.reload(force=True)

    def _reload_env_if_needed(self) -> None:
        if self.env_path and self.env_path.exists():
            mtime = self.env_path.stat().st_mtime
            if mtime != self._last_env_mtime:
                load_dotenv(self.env_path, override=False)
                self._last_env_mtime = mtime

    def reload(self, force: bool = False) -> HubConfig:
        self._reload_env_if_needed()

        if not self.config_path.exists():
            raise FileNotFoundError(
                f"Config file not found: {self.config_path}. "
                "Copy agents.example.yaml to agents.yaml and customize it."
            )

        mtime = self.config_path.stat().st_mtime
        if not force and mtime == self._last_mtime:
            return self._config

        raw_text = self.config_path.read_text(encoding="utf-8")
        data: dict[str, Any] = yaml.safe_load(raw_text) or {}

        raw_settings = data.get("settings") or {}
        settings = HubSettings(
            default_timeout_seconds=int(raw_settings.get("default_timeout_seconds", 300)),
            recursion_guard_env=str(raw_settings.get("recursion_guard_env", "AGENT_HUB_DEPTH")),
            max_depth=int(raw_settings.get("max_depth", 1)),
            default_recent_logs=int(raw_settings.get("default_recent_logs", 5)),
            arg_escape_threshold=int(raw_settings.get("arg_escape_threshold", 4000)),
        )

        agents: dict[str, AgentConfig] = {}
        raw_agents = data.get("agents") or {}
        for name, cfg in raw_agents.items():
            if not isinstance(cfg, dict):
                continue
            agents[name] = AgentConfig(
                name=name,
                driver=str(cfg.get("driver", "cli")),
                description=str(cfg.get("description", "")),
                cost_tier=str(cfg.get("cost_tier", "medium")),
                best_for=list(cfg.get("best_for") or []),
                max_concurrency=max(1, int(cfg.get("max_concurrency", 2))),
                timeout_seconds=(
                    int(cfg["timeout_seconds"]) if cfg.get("timeout_seconds") is not None else None
                ),
                input_mode=str(cfg.get("input_mode", "stdin")),
                ask_command=list(cfg.get("ask_command") or []),
                edit_command=list(cfg.get("edit_command") or []),
                resume_ask_command=list(cfg.get("resume_ask_command") or []),
                resume_edit_command=list(cfg.get("resume_edit_command") or []),
                model_flag=list(cfg.get("model_flag") or []),
                effort_flag=list(cfg.get("effort_flag") or []),
                env={str(k): str(v) for k, v in (cfg.get("env") or {}).items()},
                base_url=str(cfg.get("base_url", "")),
                base_url_env=str(cfg.get("base_url_env", "")),
                api_key_env=str(cfg.get("api_key_env", "")),
                model=str(cfg.get("model", "")),
                available_models=list(cfg.get("available_models") or []),
                default_effort=str(cfg.get("default_effort", "")),
                effort_options=list(cfg.get("effort_options") or []),
            )

        self._config = HubConfig(settings=settings, agents=agents)
        self._last_mtime = mtime
        return self._config

    @property
    def config(self) -> HubConfig:
        return self.reload(force=False)
