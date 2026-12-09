"""Generic Anthropic-compatible HTTP API driver (official Claude & relay endpoints)."""

from __future__ import annotations

import uuid
from pathlib import Path

import httpx

from ..config import AgentConfig, HubSettings
from ..memory import append_session_messages, load_session_messages
from .base import AgentResult, BaseDriver


class AnthropicApiDriver(BaseDriver):
    async def run(
        self,
        *,
        agent: AgentConfig,
        settings: HubSettings,
        prompt: str,
        workdir: Path,
        mode: str = "ask",
        model: str | None = None,
        effort: str | None = None,
        session_id: str | None = None,
    ) -> AgentResult:
        if mode == "edit":
            return AgentResult(
                output="",
                actual_model=model or agent.model,
                success=False,
                error=(
                    f"Agent '{agent.name}' uses the `anthropic_api` driver and cannot directly edit files. "
                    "Use mode='ask' or delegate editing to a CLI agent."
                ),
            )

        base_url = agent.resolve_base_url() or "https://api.anthropic.com"
        api_key = agent.resolve_api_key()
        actual_model = model or agent.model

        if not api_key:
            return AgentResult(
                output="",
                actual_model=actual_model,
                success=False,
                error=(
                    f"API key not found for agent '{agent.name}'. "
                    f"Please set environment variable `{agent.api_key_env}` (or add it to .env)."
                ),
            )
        if not actual_model:
            return AgentResult(
                output="",
                actual_model="",
                success=False,
                error=f"No model specified for agent '{agent.name}'.",
            )

        active_session_id = session_id or f"{agent.name}_{uuid.uuid4().hex[:8]}"
        history = load_session_messages(workdir, active_session_id) if session_id else []
        messages = history + [{"role": "user", "content": prompt}]

        # Handle base URLs with or without trailing /v1
        if base_url.endswith("/v1"):
            url = f"{base_url}/messages"
        else:
            url = f"{base_url}/v1/messages"

        headers = {
            "x-api-key": api_key,
            "anthropic-version": "2023-06-01",
            "Content-Type": "application/json",
        }
        payload = {
            "model": actual_model,
            "max_tokens": 4096,
            "messages": messages,
        }

        timeout = agent.timeout_seconds or settings.default_timeout_seconds
        try:
            async with httpx.AsyncClient(timeout=timeout) as client:
                resp = await client.post(url, headers=headers, json=payload)
                resp.raise_for_status()
                data = resp.json()
        except httpx.HTTPStatusError as exc:
            body = exc.response.text[:1000]
            return AgentResult(
                output="",
                actual_model=actual_model,
                session_id=active_session_id,
                success=False,
                error=f"HTTP {exc.response.status_code} from {url}: {body}",
            )
        except Exception as exc:
            return AgentResult(
                output="",
                actual_model=actual_model,
                session_id=active_session_id,
                success=False,
                error=f"Request to {url} failed: {exc}",
            )

        content_blocks = data.get("content") or []
        text_parts = [
            str(block.get("text", ""))
            for block in content_blocks
            if isinstance(block, dict) and block.get("type") == "text"
        ]
        output_text = "\n".join(part for part in text_parts if part).strip()

        append_session_messages(
            workdir,
            active_session_id,
            [
                {"role": "user", "content": prompt},
                {"role": "assistant", "content": output_text},
            ],
        )

        return AgentResult(
            output=output_text,
            actual_model=actual_model,
            session_id=active_session_id,
            success=True,
        )
