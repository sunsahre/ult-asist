"""Thread-safe Qt signal bridge forwarding runtime callbacks onto the GUI thread."""

from __future__ import annotations

from PySide6.QtCore import QObject, Signal

from core.events import AlertEvent
from core.state import RuntimeStatus


class RuntimeBridge(QObject):
    """Bridges background runtime callbacks onto Qt's main event loop."""

    status_changed = Signal(object)
    alert_received = Signal(object)
    # Use object so 64-bit Telegram chat IDs never overflow C++ 32-bit int.
    paired = Signal(object)

    def emit_status(self, status: RuntimeStatus) -> None:
        """Emit a RuntimeStatus snapshot safely from any thread."""
        self.status_changed.emit(status)

    def emit_alert(self, event: AlertEvent) -> None:
        """Emit an AlertEvent safely from any thread."""
        self.alert_received.emit(event)

    def emit_paired(self, chat_id: int) -> None:
        """Emit the newly paired Telegram chat ID safely from any thread."""
        self.paired.emit(int(chat_id))
