"""Windows Auto-Start management via HKCU Registry (no admin rights required)."""

from __future__ import annotations

import contextlib
import logging
import sys
from pathlib import Path

from core.config import APP_NAME, get_app_dir

logger = logging.getLogger(__name__)

_RUN_SUBKEY = r"Software\Microsoft\Windows\CurrentVersion\Run"


def get_startup_command() -> str:
    """Build the command registered in HKCU Run to launch EsliBot minimized in tray."""
    if getattr(sys, "frozen", False):
        return f'"{Path(sys.executable).resolve()}" --minimized'

    exe = Path(sys.executable).resolve()
    pythonw = exe.with_name("pythonw.exe")
    runner = pythonw if pythonw.exists() else exe
    entry = get_app_dir() / "main.py"
    return f'"{runner}" "{entry}" --minimized'


def is_autostart_enabled() -> bool:
    """Return True if EsliBot is registered in HKCU Windows Run."""
    if sys.platform != "win32":
        return False
    try:
        import winreg

        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _RUN_SUBKEY, 0, winreg.KEY_READ) as key:
            value, _ = winreg.QueryValueEx(key, APP_NAME)
            return bool(value)
    except FileNotFoundError:
        return False
    except OSError as exc:
        logger.warning("Failed to query Windows autostart registry: %s", exc)
        return False


def set_autostart(enabled: bool) -> tuple[bool, str]:
    """Enable or disable Windows Auto-Start for the current user."""
    if sys.platform != "win32":
        return False, "Auto-start is only supported on Windows."

    try:
        import winreg

        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER, _RUN_SUBKEY, 0, winreg.KEY_SET_VALUE
        ) as key:
            if enabled:
                cmd = get_startup_command()
                winreg.SetValueEx(key, APP_NAME, 0, winreg.REG_SZ, cmd)
                logger.info("Enabled Windows autostart: %s", cmd)
                return True, "Windows ile otomatik başlatma etkinleştirildi."
            with contextlib.suppress(FileNotFoundError):
                winreg.DeleteValue(key, APP_NAME)
            logger.info("Disabled Windows autostart.")
            return True, "Windows ile otomatik başlatma kapatıldı."
    except OSError as exc:
        logger.exception("Failed to update Windows autostart registry.")
        return False, f"Otomatik başlatma güncellenemedi: {exc}"
