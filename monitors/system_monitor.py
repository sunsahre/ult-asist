"""Background CPU and RAM threshold monitor using psutil."""

from __future__ import annotations

import logging
import threading
import time

import psutil

from core.config import AppConfig
from core.events import AlertEvent, AlertSeverity, EventBus
from monitors.base import BaseMonitor

logger = logging.getLogger(__name__)


class SystemMonitor(BaseMonitor):
    """Polls CPU and memory usage and publishes threshold alerts with cooldowns."""

    name: str = "system"

    def __init__(self, config: AppConfig, event_bus: EventBus) -> None:
        super().__init__(enabled=True)
        self._config = config
        self._event_bus = event_bus
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._lifecycle_lock = threading.Lock()
        self._last_alert: dict[str, float] = {}

    def start(self) -> None:
        """Start the background system polling thread (idempotent)."""
        with self._lifecycle_lock:
            if self._thread is not None and self._thread.is_alive():
                return
            self._stop_event.clear()
            self._thread = threading.Thread(
                target=self._run,
                name="eslibot-system-monitor",
                daemon=True,
            )
            self._thread.start()

    def stop(self) -> None:
        """Signal the polling thread to stop and wait up to 5 seconds."""
        with self._lifecycle_lock:
            thread = self._thread
            if thread is None:
                return
            self._stop_event.set()
        thread.join(timeout=5.0)
        with self._lifecycle_lock:
            if self._thread is thread and not thread.is_alive():
                self._thread = None

    def _run(self) -> None:
        """Main polling loop executing in a daemon thread."""
        while not self._stop_event.is_set():
            try:
                # cpu_percent(interval=1.0) blocks ~1s to measure utilization accurately.
                cpu_val = float(psutil.cpu_percent(interval=1.0))
                ram_val = float(psutil.virtual_memory().percent)

                if self.enabled and not self._stop_event.is_set():
                    self._check_metric("cpu", "CPU", cpu_val, self._config.cpu_threshold)
                    self._check_metric("ram", "RAM", ram_val, self._config.ram_threshold)
            except Exception:
                logger.exception("Error while sampling system metrics.")

            sleep_seconds = max(0.5, self._config.monitor_interval_seconds - 1.0)
            if self._stop_event.wait(timeout=sleep_seconds):
                break

    def _check_metric(
        self,
        key: str,
        label: str,
        value: float,
        threshold: float,
    ) -> None:
        """Emit an AlertEvent if metric exceeds threshold and cooldown has elapsed."""
        if value < threshold:
            return

        now = time.monotonic()
        last_sent = self._last_alert.get(key)
        if last_sent is not None and (now - last_sent) < self._config.alert_cooldown_seconds:
            return

        self._last_alert[key] = now
        severity = AlertSeverity.CRITICAL if value >= 95.0 else AlertSeverity.WARNING
        event = AlertEvent(
            source=self.name,
            title=f"High {label} Usage",
            message=f"{label} usage is at {value:.1f}% (threshold: {threshold:.1f}%).",
            severity=severity,
            metadata={
                "metric": key,
                "value": round(value, 1),
                "threshold": threshold,
            },
        )
        self._event_bus.publish_threadsafe(event)
