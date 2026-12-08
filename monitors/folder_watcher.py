"""Filesystem folder watcher powered by watchdog."""

from __future__ import annotations

import logging
import os
import threading
import time
from pathlib import Path

from watchdog.events import FileSystemEvent, FileSystemEventHandler
from watchdog.observers import Observer
from watchdog.observers.api import BaseObserver

from core.config import AppConfig
from core.events import AlertEvent, AlertSeverity, EventBus
from monitors.base import BaseMonitor

logger = logging.getLogger(__name__)

_MODIFY_DEBOUNCE_SECONDS = 2.0


class _FolderEventHandler(FileSystemEventHandler):
    """Handles file creation and modification events with per-path debounce."""

    def __init__(self, watcher: FolderWatcher) -> None:
        super().__init__()
        self._watcher = watcher
        self._last_modified: dict[str, float] = {}
        self._lock = threading.Lock()

    def on_created(self, event: FileSystemEvent) -> None:
        if event.is_directory:
            return
        src_path = os.fsdecode(event.src_path)
        self._watcher.emit_file_event(src_path, "created")

    def on_modified(self, event: FileSystemEvent) -> None:
        if event.is_directory:
            return
        src_path = os.fsdecode(event.src_path)
        now = time.monotonic()
        with self._lock:
            last = self._last_modified.get(src_path)
            if last is not None and (now - last) < _MODIFY_DEBOUNCE_SECONDS:
                return
            # Bound cache growth on busy folders by pruning expired timestamps.
            if len(self._last_modified) > 512:
                cutoff = now - _MODIFY_DEBOUNCE_SECONDS
                self._last_modified = {
                    k: ts for k, ts in self._last_modified.items() if ts >= cutoff
                }
            self._last_modified[src_path] = now
        self._watcher.emit_file_event(src_path, "modified")


class FolderWatcher(BaseMonitor):
    """Watches configured directories for newly created or modified files."""

    name: str = "folder"

    def __init__(self, config: AppConfig, event_bus: EventBus) -> None:
        super().__init__(enabled=True)
        self._config = config
        self._event_bus = event_bus
        self._observer: BaseObserver | None = None
        self._lifecycle_lock = threading.Lock()

    def start(self) -> None:
        """Start watching all existing directories in config.watched_folders."""
        with self._lifecycle_lock:
            if self._observer is not None and self._observer.is_alive():
                return

            observer = Observer()
            handler = _FolderEventHandler(self)
            scheduled = 0

            for raw_folder in self._config.watched_folders:
                folder_path = Path(raw_folder).expanduser()
                if not folder_path.exists() or not folder_path.is_dir():
                    logger.warning("Skipping non-existent watched folder: %s", raw_folder)
                    continue
                observer.schedule(handler, str(folder_path), recursive=False)
                scheduled += 1
                logger.debug("Scheduled folder watch: %s", folder_path)

            observer.start()
            self._observer = observer
            logger.debug("FolderWatcher started (%d folder(s) scheduled).", scheduled)

    def stop(self) -> None:
        """Stop and join the watchdog observer if it was started."""
        with self._lifecycle_lock:
            observer = self._observer
            self._observer = None
        if observer is not None:
            observer.stop()
            observer.join(timeout=5.0)

    def emit_file_event(self, src_path: str, event_type: str) -> None:
        """Publish an AlertEvent for a file event when the monitor is enabled."""
        if not self.enabled:
            return
        file_name = Path(src_path).name or src_path
        action_label = "Created" if event_type == "created" else "Modified"
        event = AlertEvent(
            source=self.name,
            title=f"File {action_label}",
            message=f"{file_name} ({src_path})",
            severity=AlertSeverity.INFO,
            metadata={
                "path": src_path,
                "event_type": event_type,
            },
        )
        self._event_bus.publish_threadsafe(event)
