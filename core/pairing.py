"""One-time 6-digit pairing code manager for zero-config Telegram authorization."""

from __future__ import annotations

import secrets
import threading
import time


class PairingManager:
    """Thread-safe one-time pairing code store for binding an authorized Telegram chat."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._code: str | None = None
        self._expires_at: float = 0.0

    def generate_code(self, ttl_seconds: float = 300.0) -> tuple[str, float]:
        """Create a fresh 6-digit pairing code valid for ``ttl_seconds``."""
        code = f"{secrets.randbelow(1_000_000):06d}"
        with self._lock:
            self._code = code
            self._expires_at = time.monotonic() + ttl_seconds
        return code, ttl_seconds

    def get_active_code(self) -> tuple[str, float] | None:
        """Return ``(code, remaining_seconds)`` if a valid code exists, else ``None``."""
        with self._lock:
            if self._code is None:
                return None
            remaining = self._expires_at - time.monotonic()
            if remaining <= 0:
                self._code = None
                self._expires_at = 0.0
                return None
            return self._code, remaining

    def is_pairing_active(self) -> bool:
        """Return True while an unexpired pairing code is awaiting confirmation."""
        return self.get_active_code() is not None

    def cancel(self) -> None:
        """Invalidate any pending pairing code."""
        with self._lock:
            self._code = None
            self._expires_at = 0.0

    def verify_and_consume(self, submitted_code: str) -> bool:
        """Validate ``submitted_code`` in constant time and consume it on match."""
        cleaned = submitted_code.strip()
        if not cleaned:
            return False
        with self._lock:
            if self._code is None or time.monotonic() > self._expires_at:
                self._code = None
                self._expires_at = 0.0
                return False
            if secrets.compare_digest(self._code, cleaned):
                self._code = None
                self._expires_at = 0.0
                return True
            return False
