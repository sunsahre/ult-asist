"""Background process lifecycle watcher using psutil."""

from __future__ import annotations

import logging
import threading

import psutil

from core.config import AppConfig
from core.events import AlertEvent, AlertSeverity, EventBus
from monitors.base import BaseMonitor

logger = logging.getLogger(__name__)


def _normalize_proc_name(name: str) -> str:
    """Normalize a process name to lowercase without trailing .exe for matching."""
    lowered = name.strip().lower()
    return lowered[:-4] if lowered.endswith(".exe") else lowered


class ProcessWatcher(BaseMonitor):
    """Detects when configured processes start or close."""

    name: str = "process"

    def __init__(self, config: AppConfig, event_bus: EventBus) -> None:
        super().__init__(enabled=True)
        self._config = config
        self._event_bus = event_bus
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._lifecycle_lock = threading.Lock()
        self._previous_running: set[str] = set()
        self._initialized = False

    def start(self) -> None:
        """Start the background process scanning thread (idempotent)."""
        with self._lifecycle_lock:
            if self._thread is not None and self._thread.is_alive():
                return
            self._stop_event.clear()
            self._initialized = False
            self._previous_running = set()
            self._thread = threading.Thread(
                target=self._run,
                name="eslibot-process-watcher",
                daemon=True,
            )
            self._thread.start()

    def stop(self) -> None:
        """Signal the process scanning thread to stop and wait up to 5 seconds."""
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
                self._scan_once()
            except Exception:
                logger.exception("Error while scanning running processes.")

            sleep_seconds = max(0.5, self._config.monitor_interval_seconds)
            if self._stop_event.wait(timeout=sleep_seconds):
                break

    def _build_targets(self) -> dict[str, str]:
        """Return mapping of normalized process stem -> configured display name."""
        targets: dict[str, str] = {}
        for raw in self._config.watched_processes:
            display = raw.strip()
            if not display:
                continue
            stem = _normalize_proc_name(display)
            if stem and stem not in targets:
                targets[stem] = display
        return targets

    def _scan_once(self) -> None:
        """Scan running processes and emit start/close diffs after initial baseline."""
        targets = self._build_targets()
        if not targets:
            self._previous_running = set()
            self._initialized = True
            return

        current_running: set[str] = set()
        for proc in psutil.process_iter(["name"]):
            try:
                proc_name = proc.info.get("name")
            except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
                continue
            if not proc_name:
                continue
            stem = _normalize_proc_name(proc_name)
            if stem in targets:
                current_running.add(stem)

        if not self._initialized:
            # Record baseline silently so startup does not spam alerts.
            self._previous_running = current_running
            self._initialized = True
            return

        if self.enabled:
            for stem in sorted(current_running - self._previous_running):
                display = targets[stem]
                self._emit_process_event(display, "Started")
            for stem in sorted(self._previous_running - current_running):
                display = targets[stem]
                self._emit_process_event(display, "Closed")

        # Always keep baseline current so resuming does not fire stale diffs.
        self._previous_running = current_running

    def _emit_process_event(self, display_name: str, state: str) -> None:
        """Publish a process start/close AlertEvent."""
        event = AlertEvent(
            source=self.name,
            title=f"Process {state}: {display_name}",
            message=f"Watched process '{display_name}' has {state.lower()}.",
            severity=AlertSeverity.INFO,
            metadata={
                "process": display_name,
                "state": state.lower(),
            },
        )
        self._event_bus.publish_threadsafe(event)
