"""Base driver interface and per-agent concurrency semaphore registry."""

from __future__ import annotations

import asyncio
from abc import ABC, abstractmethod
from dataclasses import dataclass
from pathlib import Path

from ..config import AgentConfig, HubSettings


@dataclass
class AgentResult:
    output: str
    actual_model: str = ""
    session_id: str | None = None
    stderr: str = ""
    success: bool = True
    error: str | None = None


class BaseDriver(ABC):
    @abstractmethod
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
        """Execute a single prompt against this backend."""


class DriverRegistry:
    """Manages drivers and per-agent asyncio.Semaphores for rate-limit safety."""

    def __init__(self) -> None:
        self._drivers: dict[str, BaseDriver] = {}
        self._semaphores: dict[str, tuple[int, asyncio.Semaphore]] = {}
        self._in_flight: dict[str, int] = {}

    def register(self, driver_name: str, driver: BaseDriver) -> None:
        self._drivers[driver_name] = driver

    def get_driver(self, driver_name: str) -> BaseDriver:
        if driver_name not in self._drivers:
            raise ValueError(f"Unsupported driver: '{driver_name}'. Available: {list(self._drivers)}")
        return self._drivers[driver_name]

    def get_semaphore(self, agent: AgentConfig) -> asyncio.Semaphore:
        current = self._semaphores.get(agent.name)
        if current is None or current[0] != agent.max_concurrency:
            sem = asyncio.Semaphore(agent.max_concurrency)
            self._semaphores[agent.name] = (agent.max_concurrency, sem)
            return sem
        return current[1]

    def in_flight_count(self, agent_name: str) -> int:
        return self._in_flight.get(agent_name, 0)

    async def execute(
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
        driver = self.get_driver(agent.driver)
        sem = self.get_semaphore(agent)
        self._in_flight[agent.name] = self._in_flight.get(agent.name, 0) + 1
        try:
            async with sem:
                return await driver.run(
                    agent=agent,
                    settings=settings,
                    prompt=prompt,
                    workdir=workdir,
                    mode=mode,
                    model=model,
                    effort=effort,
                    session_id=session_id,
                )
        finally:
            self._in_flight[agent.name] = max(0, self._in_flight.get(agent.name, 1) - 1)
