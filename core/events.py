"""Thread-safe EventBus decoupling background monitors from async channels and AI."""

from __future__ import annotations

import asyncio
import logging
import threading
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from ai.base import AIProvider

logger = logging.getLogger(__name__)


class AlertSeverity(StrEnum):
    """Severity level for monitoring events."""

    INFO = "info"
    WARNING = "warning"
    CRITICAL = "critical"


@dataclass(slots=True)
class AlertEvent:
    """Transport-agnostic event emitted by any monitor or system subsystem."""

    source: str
    title: str
    message: str
    severity: AlertSeverity = AlertSeverity.INFO
    metadata: dict[str, Any] = field(default_factory=dict)
    timestamp: datetime = field(default_factory=lambda: datetime.now(UTC))
    ai_note: str | None = None

    def format_text(self) -> str:
        """Render a clean human-readable representation for notifications."""
        icon = {
            AlertSeverity.INFO: "ℹ️",
            AlertSeverity.WARNING: "⚠️",
            AlertSeverity.CRITICAL: "🚨",
        }[self.severity]
        local_ts = self.timestamp.astimezone().strftime("%H:%M:%S")
        lines = [f"{icon} *{self.title}* (`{local_ts}`)", self.message]
        if self.ai_note:
            lines.append(f"\n🤖 *AI:* {self.ai_note}")
        return "\n".join(lines)


AsyncEventHandler = Callable[[AlertEvent], Awaitable[None]]


class EventBus:
    """Thread-safe publisher that dispatches events onto the asyncio event loop.

    Worker threads (psutil loops, watchdog observers) call ``publish_threadsafe(event)``.
    Registered async subscribers (Telegram channel, future Mobile App channel, webhooks)
    receive each event concurrently on the attached asyncio loop.
    """

    def __init__(self, ai_provider: AIProvider | None = None, enrich_with_ai: bool = False) -> None:
        self._loop: asyncio.AbstractEventLoop | None = None
        self._subscribers: list[AsyncEventHandler] = []
        self._lock = threading.Lock()
        self._ai_provider = ai_provider
        self._enrich_with_ai = enrich_with_ai

    def attach_loop(self, loop: asyncio.AbstractEventLoop) -> None:
        """Bind the running asyncio loop used for subscriber dispatch."""
        with self._lock:
            self._loop = loop

    def detach_loop(self) -> None:
        """Detach the asyncio loop during shutdown or restart."""
        with self._lock:
            self._loop = None

    def subscribe(self, handler: AsyncEventHandler) -> None:
        """Register an async subscriber to receive published events."""
        with self._lock:
            if handler not in self._subscribers:
                self._subscribers.append(handler)

    def unsubscribe(self, handler: AsyncEventHandler) -> None:
        """Remove a previously registered subscriber."""
        with self._lock:
            if handler in self._subscribers:
                self._subscribers.remove(handler)

    def set_ai_provider(self, provider: AIProvider | None, enrich: bool = False) -> None:
        """Update the optional AI provider used to enrich outgoing alerts."""
        with self._lock:
            self._ai_provider = provider
            self._enrich_with_ai = enrich

    def publish_threadsafe(self, event: AlertEvent) -> None:
        """Safely publish an event from any background thread."""
        with self._lock:
            loop = self._loop
        if loop is None or loop.is_closed():
            logger.debug("Dropping event '%s': asyncio loop is not active.", event.title)
            return
        try:
            asyncio.run_coroutine_threadsafe(self.publish(event), loop)
        except RuntimeError as exc:
            logger.warning("Failed to schedule event '%s': %s", event.title, exc)

    async def publish(self, event: AlertEvent) -> None:
        """Dispatch an event to all subscribers on the active asyncio loop."""
        with self._lock:
            subscribers = list(self._subscribers)
            ai_provider = self._ai_provider
            enrich = self._enrich_with_ai

        if enrich and ai_provider is not None and ai_provider.is_enabled:
            try:
                result = await ai_provider.analyze_event(event)
                if result and result.summary:
                    event.ai_note = result.summary
            except Exception:
                logger.exception("AI enrichment failed for event '%s'.", event.title)

        if not subscribers:
            return

        results = await asyncio.gather(
            *(sub(event) for sub in subscribers),
            return_exceptions=True,
        )
        for res in results:
            if isinstance(res, Exception):
                logger.error("Event subscriber error for '%s': %s", event.title, res)
