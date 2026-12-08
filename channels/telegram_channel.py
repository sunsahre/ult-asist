"""Telegram NotificationChannel implementation using python-telegram-bot v20+."""

from __future__ import annotations

import io
import logging
from collections.abc import Callable
from typing import Any

from telegram.constants import ParseMode
from telegram.error import TelegramError
from telegram.ext import Application

from channels.base import NotificationChannel
from core.bot_handler import BotHandler
from core.config import AppConfig
from core.controller import AppController
from core.events import AlertEvent
from core.state import BotState

logger = logging.getLogger(__name__)


class TelegramChannel(NotificationChannel):
    """Receives authorized Telegram commands and delivers monitoring alerts."""

    name: str = "telegram"

    def __init__(
        self,
        config: AppConfig,
        controller: AppController,
        on_status_change: Callable[[BotState, str], None] | None = None,
    ) -> None:
        self._config = config
        self._controller = controller
        self._on_status_change = on_status_change
        self._app: Application[Any, Any, Any, Any, Any, Any] | None = None

    def _notify_status(self, state: BotState, detail: str) -> None:
        if self._on_status_change is not None:
            self._on_status_change(state, detail)

    async def start(self) -> None:
        """Initialize the Telegram Application and start async long-polling."""
        if not self._config.has_bot_token():
            self._notify_status(BotState.UNCONFIGURED, "Bot token girilmedi")
            logger.warning("Telegram bot_token not configured; Telegram channel idle.")
            return

        app = Application.builder().token(self._config.bot_token).build()
        BotHandler(self._config, self._controller).register(app)

        try:
            await app.initialize()
            await app.start()
            if app.updater is not None:
                await app.updater.start_polling(drop_pending_updates=True)
            self._app = app
        except Exception as exc:
            logger.exception("Failed to start Telegram channel.")
            await self._cleanup_app(app)
            self._app = None
            self._notify_status(BotState.ERROR, f"Bağlantı hatası: {str(exc)[:120]}")
            return

        if self._config.authorized_chat_id == 0:
            self._notify_status(BotState.PAIRING, "Eşleştirme bekleniyor (/pair <kod>)")
            logger.info("Telegram channel started in pairing mode (chat_id=0).")
            return

        self._notify_status(BotState.ONLINE, "Telegram bağlı")
        logger.info("Telegram channel started (chat_id=%s).", self._config.authorized_chat_id)
        try:
            await app.bot.send_message(
                chat_id=self._config.authorized_chat_id,
                text="🟢 EsliBot is online.",
            )
        except Exception as exc:
            logger.warning("Could not send startup greeting to Telegram: %s", exc)

    async def stop(self) -> None:
        """Gracefully stop polling, shut down the Application, and clear state."""
        app = self._app
        self._app = None
        try:
            if app is not None:
                await self._cleanup_app(app)
        finally:
            self._notify_status(BotState.STOPPED, "Durduruldu")
            logger.info("Telegram channel stopped.")

    @staticmethod
    async def _cleanup_app(app: Application[Any, Any, Any, Any, Any, Any]) -> None:
        """Best-effort shutdown of updater and Application without masking errors."""
        try:
            if app.updater is not None and app.updater.running:
                await app.updater.stop()
        except Exception:
            logger.debug("Ignoring updater stop error during cleanup.", exc_info=True)
        try:
            if app.running:
                await app.stop()
        except Exception:
            logger.debug("Ignoring app stop error during cleanup.", exc_info=True)
        try:
            await app.shutdown()
        except Exception:
            logger.debug("Ignoring app shutdown error during cleanup.", exc_info=True)

    async def send_alert(self, event: AlertEvent) -> None:
        """Send an AlertEvent to the authorized Telegram chat with plain-text fallback."""
        if self._app is None or not self._config.is_telegram_configured():
            return

        text = event.format_text()
        chat_id = self._config.authorized_chat_id
        try:
            await self._app.bot.send_message(
                chat_id=chat_id,
                text=text,
                parse_mode=ParseMode.MARKDOWN,
            )
        except TelegramError:
            await self._app.bot.send_message(
                chat_id=chat_id,
                text=text,
                parse_mode=None,
            )

    async def send_photo(self, image_bytes: bytes, caption: str = "") -> None:
        """Send an in-memory PNG/JPEG image to the authorized Telegram chat."""
        if self._app is None or not self._config.is_telegram_configured():
            return
        await self._app.bot.send_photo(
            chat_id=self._config.authorized_chat_id,
            photo=io.BytesIO(image_bytes),
            caption=caption,
        )
