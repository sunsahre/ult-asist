"""Safe CMD & PowerShell remote execution with timeout and destructive-command guard."""

from __future__ import annotations

import logging
import re
import secrets
import subprocess
import threading
import time
from dataclasses import dataclass
from pathlib import Path

logger = logging.getLogger(__name__)

_DANGEROUS_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"(?i)(^|[;&|\s])(del|erase|rmdir|rd|rm|remove-item|ri)\b"),
    re.compile(r"(?i)(^|[;&|\s])(format|diskpart|bcdedit|cipher|vssadmin)\b"),
    re.compile(r"(?i)(^|[;&|\s])(shutdown|restart-computer|stop-computer|logoff)\b"),
    re.compile(r"(?i)(^|[;&|\s])(reg\s+delete|taskkill|stop-process|net\s+user)\b"),
    re.compile(r"(?i)(^|[;&|\s])(takeown|icacls|set-executionpolicy)\b"),
)


@dataclass(slots=True)
class TerminalResult:
    """Structured output returned by TerminalRunner.run."""

    ok: bool
    shell: str
    command: str
    cwd: str
    returncode: int
    output: str
    timed_out: bool = False


def is_dangerous_command(command: str) -> bool:
    """Return True if a command matches high-risk/destructive Windows patterns."""
    return any(pattern.search(command) for pattern in _DANGEROUS_PATTERNS)


class CommandConfirmationStore:
    """Thread-safe one-time token store for confirming dangerous remote shell commands."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._pending: dict[str, tuple[str, str, float]] = {}

    def create_token(self, shell: str, command: str, ttl_seconds: float = 60.0) -> str:
        """Create a short-lived token bound to ``(shell, command)``."""
        now = time.monotonic()
        token = secrets.token_urlsafe(6)
        with self._lock:
            self._prune(now)
            self._pending[token] = (shell, command, now + ttl_seconds)
        return token

    def consume_token(self, token: str) -> tuple[str, str] | None:
        """Validate and consume a token, returning ``(shell, command)`` or ``None``."""
        now = time.monotonic()
        with self._lock:
            self._prune(now)
            entry = self._pending.pop(token, None)
            if entry is None:
                return None
            shell, command, expires_at = entry
            if now > expires_at:
                return None
            return shell, command

    def _prune(self, now: float) -> None:
        expired = [tok for tok, (_, _, exp) in self._pending.items() if now > exp]
        for tok in expired:
            del self._pending[tok]


class TerminalRunner:
    """Executes CMD or PowerShell commands in a tracked working directory safely."""

    def __init__(self, initial_dir: Path | None = None) -> None:
        self._lock = threading.Lock()
        self._cwd = (initial_dir or Path.home()).resolve()

    def get_cwd(self) -> str:
        """Return the active working directory path."""
        with self._lock:
            return str(self._cwd)

    def change_dir(self, target: str) -> tuple[bool, str]:
        """Update the active working directory, resolving relative and ``~`` paths."""
        raw = target.strip()
        if not raw:
            return True, self.get_cwd()
        with self._lock:
            candidate = Path(raw).expanduser()
            resolved = (
                candidate.resolve()
                if candidate.is_absolute()
                else (self._cwd / candidate).resolve()
            )
            if not resolved.exists() or not resolved.is_dir():
                return False, f"Directory not found: {resolved}"
            self._cwd = resolved
            return True, str(self._cwd)

    def run(self, command: str, shell: str = "cmd", timeout: int = 30) -> TerminalResult:
        """Execute a CMD or PowerShell command without spawning a visible console window."""
        cleaned = command.strip()
        cwd = self.get_cwd()
        if not cleaned:
            return TerminalResult(False, shell, cleaned, cwd, -1, "Empty command.")

        args = (
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", cleaned]
            if shell == "ps"
            else ["cmd.exe", "/c", cleaned]
        )
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        logger.info("Executing remote %s command in %s: %s", shell, cwd, cleaned)

        try:
            proc = subprocess.run(
                args,
                cwd=cwd,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=max(1, timeout),
                check=False,
                creationflags=creationflags,
            )
            combined = "\n".join(p for p in (proc.stdout.strip(), proc.stderr.strip()) if p)
            return TerminalResult(
                ok=proc.returncode == 0,
                shell=shell,
                command=cleaned,
                cwd=cwd,
                returncode=proc.returncode,
                output=combined or "(no output)",
            )
        except subprocess.TimeoutExpired as exc:
            parts: list[str] = []
            for stream in (exc.stdout, exc.stderr):
                if isinstance(stream, bytes):
                    text = stream.decode("utf-8", errors="replace").strip()
                elif isinstance(stream, str):
                    text = stream.strip()
                else:
                    text = ""
                if text:
                    parts.append(text)
            partial = "\n".join(parts)
            msg = f"Command timed out after {timeout}s."
            if partial:
                msg = f"{msg}\n\n{partial}"
            return TerminalResult(False, shell, cleaned, cwd, -1, msg, timed_out=True)
        except OSError as exc:
            return TerminalResult(False, shell, cleaned, cwd, -1, f"Execution error: {exc}")
