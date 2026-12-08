"""Base monitor interface and lifecycle manager for all background watchers."""

from __future__ import annotations

import logging
import threading
from abc import ABC, abstractmethod

logger = logging.getLogger(__name__)


class BaseMonitor(ABC):
    """Abstract base class for pluggable background monitors."""

    name: str = "monitor"

    def __init__(self, enabled: bool = True) -> None:
        self._enabled = enabled
        self._state_lock = threading.Lock()

    @property
    def enabled(self) -> bool:
        """Whether this monitor actively emits alerts."""
        with self._state_lock:
            return self._enabled

    def set_enabled(self, value: bool) -> None:
        """Pause or resume alerting/watching without tearing down the app."""
        with self._state_lock:
            self._enabled = value
        logger.info("Monitor '%s' enabled=%s", self.name, value)

    @abstractmethod
    def start(self) -> None:
        """Start background monitoring resources (thread / observer)."""

    @abstractmethod
    def stop(self) -> None:
        """Stop background monitoring resources gracefully."""


class MonitorManager:
    """Manages registration, start/stop lifecycle, and toggling of all monitors."""

    def __init__(self) -> None:
        self._monitors: dict[str, BaseMonitor] = {}
        self._lock = threading.Lock()

    def register(self, monitor: BaseMonitor) -> None:
        """Register a monitor instance by its unique name."""
        with self._lock:
            self._monitors[monitor.name] = monitor

    def start_all(self) -> None:
        """Start every registered monitor safely."""
        with self._lock:
            monitors = list(self._monitors.values())
        for monitor in monitors:
            try:
                monitor.start()
                logger.info("Started monitor: %s", monitor.name)
            except Exception:
                logger.exception("Failed to start monitor: %s", monitor.name)

    def stop_all(self) -> None:
        """Stop every registered monitor safely."""
        with self._lock:
            monitors = list(self._monitors.values())
        for monitor in monitors:
            try:
                monitor.stop()
                logger.info("Stopped monitor: %s", monitor.name)
            except Exception:
                logger.exception("Failed to stop monitor: %s", monitor.name)

    def toggle_watch(self, target: str = "all") -> dict[str, bool]:
        """Toggle one monitor by name or all monitors ('all'). Returns new states."""
        with self._lock:
            targets = (
                list(self._monitors.values())
                if target == "all"
                else ([self._monitors[target]] if target in self._monitors else [])
            )
            if not targets:
                return self.get_states()
            # When toggling 'all', disable all if any is enabled; otherwise enable all.
            if target == "all":
                next_state = not any(m.enabled for m in targets)
                for m in targets:
                    m.set_enabled(next_state)
            else:
                for m in targets:
                    m.set_enabled(not m.enabled)
            return {name: m.enabled for name, m in self._monitors.items()}

    def get_states(self) -> dict[str, bool]:
        """Return mapping of monitor name -> enabled state."""
        with self._lock:
            return {name: m.enabled for name, m in self._monitors.items()}
