"""Future Mobile App NotificationChannel skeleton (FastAPI/WebSocket/Push ready)."""

from __future__ import annotations

import asyncio
import logging
from collections import deque
from typing import Any

from channels.base import NotificationChannel
from core.config import AppConfig
from core.controller import AppController
from core.events import AlertEvent

logger = logging.getLogger(__name__)


class MobileAppChannel(NotificationChannel):
    """Transport skeleton prepared for a future Mobile App client.

    Integration points for a future FastAPI + WebSocket / FCM/APNs adapter:
      - ``start()``: launch uvicorn/FastAPI server bound to ``mobile_channel.host:port``
        and authenticate clients against ``mobile_channel.api_secret``.
      - ``stop()``: gracefully close active WebSocket clients and stop the HTTP server.
      - ``send_alert()``: push serialized events to connected WebSocket clients / push service.
      - ``send_photo()``: stream or serve screenshots to authenticated mobile sessions.
      - ``handle_remote_command()``: route REST/WebSocket commands into ``AppController``.
    """

    name: str = "mobile_app"

    def __init__(self, config: AppConfig, controller: AppController) -> None:
        self._config = config
        self._controller = controller
        self._running = False
        self._recent_events: deque[dict[str, Any]] = deque(maxlen=50)
        self._latest_photo_caption: str = ""

    def get_recent_events(self) -> list[dict[str, Any]]:
        """Return buffered recent events (newest last) for mobile sync endpoints."""
        return list(self._recent_events)

    async def start(self) -> None:
        """Start the mobile transport if enabled; otherwise remain in standby."""
        mob_cfg = self._config.mobile_channel
        if not mob_cfg.enabled:
            logger.info("MobileAppChannel is disabled in config; standing by.")
            return
        self._running = True
        logger.info(
            "MobileAppChannel skeleton ready on %s:%s (transport server not yet attached).",
            mob_cfg.host,
            mob_cfg.port,
        )

    async def stop(self) -> None:
        """Stop the mobile transport and mark the channel inactive."""
        if not self._running:
            return
        self._running = False
        logger.info("MobileAppChannel stopped.")

    async def send_alert(self, event: AlertEvent) -> None:
        """Buffer an AlertEvent for future WebSocket/push delivery."""
        entry = {
            "source": event.source,
            "title": event.title,
            "message": event.message,
            "severity": str(event.severity),
            "timestamp": event.timestamp.isoformat(),
            "ai_note": event.ai_note,
            "metadata": dict(event.metadata),
        }
        self._recent_events.append(entry)
        if self._running:
            logger.debug("MobileAppChannel queued alert '%s'.", event.title)

    async def send_photo(self, image_bytes: bytes, caption: str = "") -> None:
        """Record photo metadata for future mobile binary/WebSocket streaming."""
        self._latest_photo_caption = caption
        if self._running:
            logger.debug(
                "MobileAppChannel received photo (%d bytes, caption=%r).",
                len(image_bytes),
                caption,
            )

    async def handle_remote_command(
        self,
        command: str,
        payload: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Delegate a mobile app command directly to the shared AppController."""
        args = payload or {}
        cmd = command.strip().lower()

        if cmd == "status":
            data = await asyncio.to_thread(self._controller.get_system_status)
            return {"ok": True, "command": cmd, "data": data}
        if cmd == "processes":
            limit = int(args.get("limit", 10))
            procs = await asyncio.to_thread(self._controller.get_top_processes, limit)
            return {"ok": True, "command": cmd, "data": procs}
        if cmd == "screenshot":
            raw = await asyncio.to_thread(self._controller.capture_screenshot_bytes)
            return {"ok": True, "command": cmd, "byte_length": len(raw)}
        if cmd == "toggle_watch":
            target = str(args.get("target", "all"))
            states = await asyncio.to_thread(self._controller.toggle_watch, target)
            return {"ok": True, "command": cmd, "states": states}
        if cmd == "lock":
            ok, message = await asyncio.to_thread(self._controller.lock_pc)
            return {"ok": ok, "command": cmd, "message": message}
        if cmd == "request_power":
            action = str(args.get("action", ""))
            token = self._controller.request_power_confirmation(action)
            return {"ok": True, "command": cmd, "action": action, "token": token}
        if cmd == "confirm_power":
            action = str(args.get("action", ""))
            token = str(args.get("token", ""))
            ok, message = await asyncio.to_thread(
                self._controller.confirm_power_action, action, token
            )
            return {"ok": ok, "command": cmd, "message": message}
        if cmd == "cancel_power":
            ok, message = await asyncio.to_thread(self._controller.cancel_power_action)
            return {"ok": ok, "command": cmd, "message": message}
        if cmd == "ai":
            prompt = str(args.get("prompt", "")).strip()
            if not prompt:
                return {"ok": False, "command": cmd, "message": "Prompt is required."}
            answer = await self._controller.ask_ai(prompt)
            return {"ok": True, "command": cmd, "answer": answer}
        if cmd == "cd":
            path = str(args.get("path", "")).strip()
            if not path:
                cwd = await asyncio.to_thread(self._controller.get_terminal_cwd)
                return {"ok": True, "command": cmd, "cwd": cwd}
            ok, detail = await asyncio.to_thread(self._controller.change_terminal_dir, path)
            cwd = detail if ok else await asyncio.to_thread(self._controller.get_terminal_cwd)
            return {"ok": ok, "command": cmd, "cwd": cwd, "message": detail}
        if cmd in {"cmd", "ps"}:
            shell_cmd = str(args.get("command", "")).strip()
            if not self._controller.is_terminal_enabled():
                return {"ok": False, "command": cmd, "message": "Remote terminal is disabled."}
            if not shell_cmd:
                return {"ok": False, "command": cmd, "message": "Command is required."}
            if self._controller.is_dangerous_terminal_command(shell_cmd):
                token = self._controller.request_command_confirmation(cmd, shell_cmd)
                return {
                    "ok": True,
                    "command": cmd,
                    "requires_confirmation": True,
                    "token": token,
                }
            res = await asyncio.to_thread(self._controller.run_terminal_command, shell_cmd, cmd)
            return self._terminal_payload(cmd, res)
        if cmd == "confirm_cmd":
            token = str(args.get("token", "")).strip()
            if not token:
                return {"ok": False, "command": cmd, "message": "Token is required."}
            res = await asyncio.to_thread(self._controller.confirm_terminal_command, token)
            if res is None:
                return {"ok": False, "command": cmd, "message": "Confirmation expired or invalid."}
            return self._terminal_payload(cmd, res)

        return {"ok": False, "command": cmd, "message": f"Unknown command: {command}"}

    @staticmethod
    def _terminal_payload(command: str, result: Any) -> dict[str, Any]:
        """Serialize a TerminalResult into a mobile-channel response dictionary."""
        return {
            "ok": result.ok,
            "command": command,
            "shell": result.shell,
            "cwd": result.cwd,
            "returncode": result.returncode,
            "output": result.output,
            "timed_out": result.timed_out,
        }
