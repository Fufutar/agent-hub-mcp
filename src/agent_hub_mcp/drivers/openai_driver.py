"""Generic OpenAI-compatible HTTP API driver (DeepSeek, GLM, Qwen, Ollama, relays)."""

from __future__ import annotations

import uuid
from pathlib import Path

import httpx

from ..config import AgentConfig, HubSettings
from ..memory import append_session_messages, load_session_messages
from .base import AgentResult, BaseDriver


class OpenAIApiDriver(BaseDriver):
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
                    f"Agent '{agent.name}' uses the `openai_api` driver and cannot directly edit files. "
                    "Use mode='ask' or delegate editing to a CLI agent."
                ),
            )

        base_url = agent.resolve_base_url()
        api_key = agent.resolve_api_key()
        actual_model = model or agent.model

        if not base_url:
            return AgentResult(
                output="",
                actual_model=actual_model,
                success=False,
                error=f"Agent '{agent.name}' is missing `base_url` or `base_url_env`.",
            )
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

        url = f"{base_url}/chat/completions"
        headers = {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        }
        effective_effort = effort or agent.default_effort or None
        payload: dict[str, object] = {
            "model": actual_model,
            "messages": messages,
        }
        if effective_effort:
            payload["reasoning_effort"] = effective_effort

        timeout = agent.timeout_seconds or settings.default_timeout_seconds
        try:
            async with httpx.AsyncClient(timeout=timeout) as client:
                resp = await client.post(url, headers=headers, json=payload)
                if (
                    resp.status_code == 400
                    and "reasoning_effort" in payload
                    and "reasoning_effort" in resp.text.lower()
                ):
                    payload.pop("reasoning_effort", None)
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

        choices = data.get("choices") or []
        if not choices:
            return AgentResult(
                output="",
                actual_model=actual_model,
                session_id=active_session_id,
                success=False,
                error=f"Empty choices returned by {url}: {data}",
            )

        msg = choices[0].get("message") or {}
        content = msg.get("content") or ""
        reasoning = msg.get("reasoning_content")
        output_text = content.strip()
        if reasoning and not output_text:
            output_text = str(reasoning).strip()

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
