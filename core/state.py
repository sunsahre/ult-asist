"""Shared runtime state models and protocol decoupling main.py from gui/."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path
from typing import Any, Protocol

from core.config import AppConfig
from core.events import AlertEvent


class BotState(StrEnum):
    """High-level lifecycle status displayed in the desktop GUI badge."""

    STOPPED = "stopped"
    STARTING = "starting"
    UNCONFIGURED = "unconfigured"
    PAIRING = "pairing"
    ONLINE = "online"
    ERROR = "error"


@dataclass(slots=True)
class RuntimeStatus:
    """Snapshot of the active EsliBot runtime state."""

    state: BotState = BotState.STOPPED
    detail: str = "Durduruldu"
    authorized_chat_id: int = 0
    monitor_states: dict[str, bool] = field(default_factory=dict)


class RuntimeControllerProtocol(Protocol):
    """Interface exposed by EsliBotRuntime to the PySide6 GUI."""

    @property
    def config_path(self) -> Path: ...

    def get_config(self) -> AppConfig: ...

    def save_and_restart(self, config: AppConfig) -> None: ...

    def start(self) -> None: ...

    def stop(self) -> None: ...

    def restart(self) -> None: ...

    def get_status(self) -> RuntimeStatus: ...

    def get_system_snapshot(self) -> dict[str, Any]: ...

    def toggle_monitor(self, target: str) -> dict[str, bool]: ...

    def generate_pairing_code(self, ttl_seconds: float = 300.0) -> tuple[str, float]: ...

    def get_active_pairing_code(self) -> tuple[str, float] | None: ...

    def set_status_listener(self, callback: Callable[[RuntimeStatus], None] | None) -> None: ...

    def set_alert_listener(self, callback: Callable[[AlertEvent], None] | None) -> None: ...

    def set_paired_listener(self, callback: Callable[[int], None] | None) -> None: ...
