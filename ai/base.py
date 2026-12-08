"""Abstract AIProvider contracts for Easy (Local 9B) and Cloud (Token) agent modes."""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

from core.events import AlertEvent


@dataclass(slots=True)
class AIAnalysisResult:
    """Structured output returned when enriching monitoring alerts."""

    summary: str
    suggested_action: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class PendingCommandApproval:
    """Represents a risky command the AI requested that awaits user confirmation."""

    token: str
    shell: str
    command: str


@dataclass(slots=True)
class AgentResponse:
    """Structured result returned by an AI agent run (text + tools + media + approvals)."""

    text: str
    mode: str
    model: str
    tools_used: list[str] = field(default_factory=list)
    media_actions: list[str] = field(default_factory=list)
    pending_approvals: list[PendingCommandApproval] = field(default_factory=list)


ToolCallback = Callable[[str, dict[str, Any]], Awaitable[dict[str, Any]]]


class AIProvider(ABC):
    """Contract implemented by Local Easy (9B), Cloud (Token), and Null providers."""

    name: str = "base"
    mode: str = "off"

    @property
    @abstractmethod
    def is_enabled(self) -> bool:
        """Return True if this provider is active and ready to process requests."""

    @property
    def model_label(self) -> str:
        """Human-readable active model description."""
        return self.name

    @abstractmethod
    async def analyze_event(self, event: AlertEvent) -> AIAnalysisResult | None:
        """Optionally analyze an AlertEvent and return a concise insight."""

    @abstractmethod
    async def ask(self, prompt: str, context: dict[str, Any] | None = None) -> str:
        """Answer a user question using optional live PC telemetry context."""

    async def run_agent(
        self,
        prompt: str,
        system_prompt: str,
        tool_executor: ToolCallback | None = None,
        max_steps: int = 4,
    ) -> AgentResponse:
        """Run a multi-step tool-calling agent loop (defaults to plain ask)."""
        del system_prompt, tool_executor, max_steps
        answer = await self.ask(prompt)
        return AgentResponse(text=answer, mode=self.mode, model=self.model_label)
