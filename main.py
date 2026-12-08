"""EsliBot entry point: orchestrates asyncio channels, monitors, pairing, and PySide6 GUI."""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import logging
import sys
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any

from ai.null_provider import create_ai_provider
from channels.base import NotificationChannel
from channels.mobile_channel import MobileAppChannel
from channels.telegram_channel import TelegramChannel
from core.config import (
    AppConfig,
    get_config_path,
    load_config,
    save_config,
    setup_logging,
)
from core.controller import AppController
from core.events import AlertEvent, EventBus
from core.pairing import PairingManager
from core.state import BotState, RuntimeStatus
from core.tray_icon import TrayIconController
from monitors.base import MonitorManager
from monitors.folder_watcher import FolderWatcher
from monitors.process_watcher import ProcessWatcher
from monitors.system_monitor import SystemMonitor

logger = logging.getLogger("eslibot.main")


class EsliBotRuntime:
    """Manages lifecycle of EventBus, monitors, pairing, and async transport channels."""

    def __init__(self, config_path: Path | None = None) -> None:
        self._config_path = get_config_path(config_path)
        self._lifecycle_lock = threading.Lock()
        self._listener_lock = threading.Lock()
        self._config: AppConfig = load_config(self._config_path)
        self._pairing = PairingManager()

        self._loop: asyncio.AbstractEventLoop | None = None
        self._async_stop_event: asyncio.Event | None = None
        self._async_ready = threading.Event()
        self._async_thread: threading.Thread | None = None

        self._monitor_manager: MonitorManager | None = None
        self._controller: AppController | None = None
        self._event_bus: EventBus | None = None
        self._channels: list[NotificationChannel] = []
        self._running = False

        self._state: BotState = BotState.STOPPED
        self._detail: str = "Durduruldu"
        self._status_listener: Callable[[RuntimeStatus], None] | None = None
        self._alert_listener: Callable[[AlertEvent], None] | None = None
        self._paired_listener: Callable[[int], None] | None = None

    @property
    def config_path(self) -> Path:
        """Active config.json path (%APPDATA%\\EsliBot or workspace)."""
        return self._config_path

    def get_config(self) -> AppConfig:
        """Return a fresh snapshot of config.json from disk."""
        self._config = load_config(self._config_path)
        return self._config

    def save_and_restart(self, config: AppConfig) -> None:
        """Persist updated settings and restart channels/monitors seamlessly."""
        save_config(config, self._config_path)
        self._config = config
        self.restart()

    def set_status_listener(self, callback: Callable[[RuntimeStatus], None] | None) -> None:
        with self._listener_lock:
            self._status_listener = callback

    def set_alert_listener(self, callback: Callable[[AlertEvent], None] | None) -> None:
        with self._listener_lock:
            self._alert_listener = callback

    def set_paired_listener(self, callback: Callable[[int], None] | None) -> None:
        with self._listener_lock:
            self._paired_listener = callback

    def get_status(self) -> RuntimeStatus:
        """Return current runtime status snapshot for GUI/tray display."""
        states = self._monitor_manager.get_states() if self._monitor_manager is not None else {}
        return RuntimeStatus(
            state=self._state,
            detail=self._detail,
            authorized_chat_id=self._config.authorized_chat_id,
            monitor_states=states,
        )

    def get_system_snapshot(self) -> dict[str, Any]:
        """Return live CPU/RAM/Disk/monitor telemetry via AppController."""
        ctrl = self._controller
        if ctrl is not None:
            return ctrl.get_system_status()
        # Fallback before runtime starts so dashboard stays responsive.
        fallback = AppController(
            self._config,
            MonitorManager(),
            create_ai_provider(self._config.ai),
            pairing_manager=self._pairing,
            config_path=self._config_path,
        )
        return fallback.get_system_status()

    def toggle_monitor(self, target: str) -> dict[str, bool]:
        """Toggle one monitor or all monitors and emit refreshed status."""
        if self._monitor_manager is None:
            return {}
        states = self._monitor_manager.toggle_watch(target)
        self._emit_status(self._state, self._detail)
        return states

    def generate_pairing_code(self, ttl_seconds: float = 300.0) -> tuple[str, float]:
        """Generate a 6-digit one-time pairing code for `/pair <code>`."""
        return self._pairing.generate_code(ttl_seconds=ttl_seconds)

    def get_active_pairing_code(self) -> tuple[str, float] | None:
        """Return active `(code, remaining_seconds)` if pairing is open."""
        return self._pairing.get_active_code()

    def start(self) -> None:
        """Load config and start async channels + background monitor threads."""
        with self._lifecycle_lock:
            if self._running:
                return

            config = load_config(self._config_path)
            self._config = config
            setup_logging(config.log_level)
            self._emit_status(BotState.STARTING, "Başlatılıyor...")
            logger.info("Starting EsliBot runtime (config=%s)...", self._config_path)

            self._build_components(config)
            self._start_async_thread()
            if self._monitor_manager is not None:
                self._monitor_manager.start_all()

            self._running = True
            self._emit_status(self._state, self._detail)
            logger.info("EsliBot runtime started.")

    def stop(self) -> None:
        """Gracefully stop background monitors and asyncio transport channels."""
        with self._lifecycle_lock:
            if not self._running:
                self._emit_status(BotState.STOPPED, "Durduruldu")
                return

            logger.info("Stopping EsliBot runtime...")
            if self._monitor_manager is not None:
                self._monitor_manager.stop_all()

            self._stop_async_thread()

            self._monitor_manager = None
            self._controller = None
            self._event_bus = None
            self._channels = []
            self._running = False
            self._emit_status(BotState.STOPPED, "Durduruldu")
            logger.info("EsliBot runtime stopped cleanly.")

    def restart(self) -> None:
        """Reload config.json and restart channels & monitors without closing GUI/tray."""
        logger.info("Restart requested.")
        self.stop()
        try:
            self.start()
        except Exception as exc:
            logger.exception("Failed to restart EsliBot runtime.")
            self._emit_status(BotState.ERROR, f"Başlatma hatası: {exc}")

    def _emit_status(self, state: BotState, detail: str) -> None:
        self._state = state
        self._detail = detail
        with self._listener_lock:
            cb = self._status_listener
        if cb is not None:
            try:
                cb(self.get_status())
            except Exception:
                logger.exception("Status listener failed.")

    def _handle_paired(self, chat_id: int) -> None:
        self._config.authorized_chat_id = chat_id
        self._emit_status(BotState.ONLINE, f"Telegram bağlı (Chat ID: {chat_id})")
        with self._listener_lock:
            cb = self._paired_listener
        if cb is not None:
            try:
                cb(chat_id)
            except Exception:
                logger.exception("Paired listener failed.")

    async def _forward_alert_to_gui(self, event: AlertEvent) -> None:
        with self._listener_lock:
            cb = self._alert_listener
        if cb is not None:
            try:
                cb(event)
            except Exception:
                logger.exception("Alert listener failed.")

    def _build_components(self, config: AppConfig) -> None:
        ai_provider = create_ai_provider(config.ai)
        event_bus = EventBus(ai_provider=ai_provider, enrich_with_ai=config.ai.enrich_alerts)

        monitor_manager = MonitorManager()
        monitor_manager.register(SystemMonitor(config, event_bus))
        monitor_manager.register(FolderWatcher(config, event_bus))
        monitor_manager.register(ProcessWatcher(config, event_bus))

        controller = AppController(
            config=config,
            monitor_manager=monitor_manager,
            ai_provider=ai_provider,
            pairing_manager=self._pairing,
            config_path=self._config_path,
            on_paired=self._handle_paired,
        )

        channels: list[NotificationChannel] = [
            TelegramChannel(config, controller, on_status_change=self._emit_status),
            MobileAppChannel(config, controller),
        ]
        for channel in channels:
            event_bus.subscribe(channel.send_alert)
        event_bus.subscribe(self._forward_alert_to_gui)

        self._event_bus = event_bus
        self._monitor_manager = monitor_manager
        self._controller = controller
        self._channels = channels

    def _start_async_thread(self) -> None:
        self._async_ready.clear()
        self._async_thread = threading.Thread(
            target=self._run_async_loop,
            name="EsliBotAsyncLoop",
            daemon=True,
        )
        self._async_thread.start()
        if not self._async_ready.wait(timeout=15.0):
            logger.warning("Timed out waiting for asyncio loop startup.")

    def _run_async_loop(self) -> None:
        loop: asyncio.AbstractEventLoop | None = None
        try:
            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)
            stop_event = asyncio.Event()
            self._loop = loop
            self._async_stop_event = stop_event

            if self._event_bus is not None:
                self._event_bus.attach_loop(loop)

            async def _serve() -> None:
                for channel in self._channels:
                    try:
                        await channel.start()
                    except Exception:
                        logger.exception("Channel '%s' failed to start.", channel.name)
                self._async_ready.set()
                await stop_event.wait()
                for channel in reversed(self._channels):
                    try:
                        await channel.stop()
                    except Exception:
                        logger.exception("Channel '%s' failed to stop cleanly.", channel.name)

            loop.run_until_complete(_serve())
        except Exception as exc:
            logger.exception("Unhandled error in asyncio runtime thread.")
            self._emit_status(BotState.ERROR, f"Runtime hatası: {exc}")
        finally:
            self._async_ready.set()
            if self._event_bus is not None:
                self._event_bus.detach_loop()
            if loop is not None:
                pending = asyncio.all_tasks(loop)
                for task in pending:
                    task.cancel()
                if pending:
                    loop.run_until_complete(asyncio.gather(*pending, return_exceptions=True))
                loop.close()
            self._loop = None
            self._async_stop_event = None

    def _stop_async_thread(self) -> None:
        loop = self._loop
        stop_event = self._async_stop_event
        if loop is not None and stop_event is not None and not loop.is_closed():
            with contextlib.suppress(RuntimeError):
                loop.call_soon_threadsafe(stop_event.set)
        if self._async_thread is not None and self._async_thread.is_alive():
            self._async_thread.join(timeout=10.0)
        self._async_thread = None


def _run_headless(runtime: EsliBotRuntime) -> int:
    """Fallback tray-only mode using pystray when launched with --headless."""
    tray = TrayIconController(
        config_path=runtime.config_path,
        on_restart=runtime.restart,
        on_exit=runtime.stop,
    )
    try:
        runtime.start()
        tray.run()
    except KeyboardInterrupt:
        logger.info("KeyboardInterrupt received; shutting down.")
    finally:
        tray.stop()
        runtime.stop()
    return 0


def main(argv: list[str] | None = None) -> int:
    """Application entry point: launches PySide6 Control Center (or --headless tray)."""
    parser = argparse.ArgumentParser(description="EsliBot Windows PC Monitor & Remote Control")
    parser.add_argument(
        "--minimized",
        action="store_true",
        help="Start minimized to the Windows system tray.",
    )
    parser.add_argument(
        "--headless",
        action="store_true",
        help="Run tray-only mode without the PySide6 desktop GUI.",
    )
    args = parser.parse_args(argv)

    config_path = get_config_path()
    cfg = load_config(config_path)
    setup_logging(cfg.log_level)

    runtime = EsliBotRuntime(config_path)

    if args.headless:
        return _run_headless(runtime)

    try:
        from gui.app import run_gui
    except ImportError:
        logger.warning("PySide6 is not installed; falling back to headless tray mode.")
        return _run_headless(runtime)

    return run_gui(runtime, start_minimized=args.minimized)


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
