"""Windows power management actions and two-step confirmation token store."""

from __future__ import annotations

import ctypes
import secrets
import subprocess
import threading
import time


def _run_shutdown_command(args: list[str], success_message: str) -> tuple[bool, str]:
    """Execute Windows shutdown.exe with the given flags without flashing a console."""
    creation_flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        proc = subprocess.run(
            ["shutdown", *args],
            capture_output=True,
            text=True,
            check=False,
            creationflags=creation_flags,
        )
    except OSError as exc:
        return False, f"Failed to run shutdown command: {exc}"

    if proc.returncode == 0:
        return True, success_message

    detail = (proc.stderr or proc.stdout or f"exit code {proc.returncode}").strip()
    return False, detail


def lock_workstation() -> tuple[bool, str]:
    """Lock the active Windows workstation session via user32.LockWorkStation."""
    windll = getattr(ctypes, "windll", None)
    if windll is None:
        return False, "Workstation locking is only supported on Windows."

    result = windll.user32.LockWorkStation()
    if result:
        return True, "Workstation locked."
    return False, "Failed to lock workstation."


def restart_pc(delay_seconds: int = 5) -> tuple[bool, str]:
    """Schedule a Windows restart after ``delay_seconds``."""
    delay = max(0, delay_seconds)
    return _run_shutdown_command(
        ["/r", "/t", str(delay)],
        f"PC restart scheduled in {delay}s.",
    )


def shutdown_pc(delay_seconds: int = 5) -> tuple[bool, str]:
    """Schedule a Windows shutdown after ``delay_seconds``."""
    delay = max(0, delay_seconds)
    return _run_shutdown_command(
        ["/s", "/t", str(delay)],
        f"PC shutdown scheduled in {delay}s.",
    )


def cancel_scheduled_power() -> tuple[bool, str]:
    """Abort a pending scheduled Windows restart or shutdown."""
    return _run_shutdown_command(["/a"], "Scheduled power action cancelled.")


class PowerConfirmationStore:
    """Thread-safe one-time token store for destructive power actions."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        # Maps token -> (action_name, expiry_monotonic_timestamp).
        self._tokens: dict[str, tuple[str, float]] = {}

    def _prune_expired(self, now: float) -> None:
        """Remove all expired tokens; caller must hold ``self._lock``."""
        expired = [tok for tok, (_, exp) in self._tokens.items() if exp <= now]
        for tok in expired:
            del self._tokens[tok]

    def create_token(self, action: str, ttl_seconds: float = 60.0) -> str:
        """Create a short-lived confirmation token bound to ``action``."""
        now = time.monotonic()
        token = secrets.token_urlsafe(6)
        expires_at = now + max(0.0, ttl_seconds)
        with self._lock:
            self._prune_expired(now)
            self._tokens[token] = (action, expires_at)
        return token

    def consume_token(self, action: str, token: str) -> bool:
        """Verify and consume a one-time confirmation token for ``action``."""
        now = time.monotonic()
        with self._lock:
            self._prune_expired(now)
            entry = self._tokens.get(token)
            if entry is None:
                return False
            stored_action, _ = entry
            if stored_action != action:
                return False
            del self._tokens[token]
            return True
