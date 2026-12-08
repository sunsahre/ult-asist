"""Abstract interface for remote control & alert transport channels."""

from __future__ import annotations

from abc import ABC, abstractmethod

from core.events import AlertEvent


class NotificationChannel(ABC):
    """Contract implemented by Telegram and future Mobile App / Web channels."""

    name: str = "channel"

    @abstractmethod
    async def start(self) -> None:
        """Start receiving remote commands and prepare alert delivery."""

    @abstractmethod
    async def stop(self) -> None:
        """Gracefully stop polling/servers and release connections."""

    @abstractmethod
    async def send_alert(self, event: AlertEvent) -> None:
        """Deliver a monitoring AlertEvent to the authorized user."""

    @abstractmethod
    async def send_photo(self, image_bytes: bytes, caption: str = "") -> None:
        """Deliver an in-memory PNG/JPEG image (e.g., screenshot) to the user."""
