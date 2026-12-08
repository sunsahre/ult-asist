"""Default no-op AIProvider and factory for EsliBot's Dual-Mode AI engine."""

from __future__ import annotations

import logging
from typing import Any

from ai.base import AIAnalysisResult, AIProvider
from ai.providers import CloudTokenAIProvider, LocalEasyAIProvider
from core.config import AIConfig
from core.events import AlertEvent

logger = logging.getLogger(__name__)


class NullAIProvider(AIProvider):
    """Safe default provider when AI integration is disabled."""

    name = "null"
    mode = "off"

    @property
    def is_enabled(self) -> bool:
        return False

    async def analyze_event(self, event: AlertEvent) -> AIAnalysisResult | None:
        return None

    async def ask(self, prompt: str, context: dict[str, Any] | None = None) -> str:
        del prompt, context
        return (
            "AI entegrasyonu şu an kapalı. "
            "config.json içinde ai.enabled=true ve mode ('easy' veya 'cloud') ayarlayın."
        )


def create_ai_provider(config: AIConfig) -> AIProvider:
    """Factory returning LocalEasyAIProvider, CloudTokenAIProvider, or NullAIProvider."""
    if not config.enabled or config.mode == "off":
        return NullAIProvider()
    if config.mode == "easy":
        return LocalEasyAIProvider(config)
    if config.mode == "cloud":
        return CloudTokenAIProvider(config)

    logger.warning("Unknown AI mode '%s'; falling back to NullAIProvider.", config.mode)
    return NullAIProvider()
