"""Windows system tray controller with in-memory icon rendering."""

from __future__ import annotations

import logging
import os
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pystray
from PIL import Image, ImageDraw

logger = logging.getLogger(__name__)


def _create_tray_image() -> Image.Image:
    """Render a crisp 64x64 RGBA dark-teal rounded badge with a monitor/shield emblem."""
    img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    # Dark teal/blue rounded badge background and subtle bright border.
    draw.rounded_rectangle(
        [(4, 4), (60, 60)],
        radius=14,
        fill=(15, 76, 92, 255),
        outline=(56, 178, 198, 255),
        width=2,
    )

    white = (255, 255, 255, 255)
    # Monitor frame and stand.
    draw.rounded_rectangle([(14, 15), (50, 41)], radius=4, outline=white, width=3)
    draw.rectangle([(29, 41), (35, 47)], fill=white)
    draw.rounded_rectangle([(22, 47), (42, 50)], radius=1, fill=white)

    # Shield emblem centered inside the monitor screen.
    shield_points = [(32, 20), (39, 23), (38, 31), (32, 36), (26, 31), (25, 23)]
    draw.polygon(shield_points, fill=white)
    return img


class TrayIconController:
    """Manages the Windows system tray icon and menu callbacks."""

    def __init__(
        self,
        config_path: Path,
        on_restart: Callable[[], None],
        on_exit: Callable[[], None],
        title: str = "EsliBot Monitor",
    ) -> None:
        self._config_path = config_path
        self._on_restart = on_restart
        self._on_exit = on_exit
        self._title = title
        self._lock = threading.Lock()
        self._icon: Any = None

    def _handle_open_config(
        self,
        icon: Any,
        item: Any,
    ) -> None:
        """Open the configuration file with the default Windows handler."""
        del icon, item
        startfile = getattr(os, "startfile", None)
        if startfile is None:
            logger.warning("os.startfile is unavailable on this platform.")
            return
        try:
            startfile(str(self._config_path))
        except Exception:
            logger.exception("Failed to open config file: %s", self._config_path)

    def _run_restart_callback(self) -> None:
        """Invoke the restart callback safely from a background thread."""
        try:
            self._on_restart()
        except Exception:
            logger.exception("Unhandled error during tray restart callback.")

    def _handle_restart(
        self,
        icon: Any,
        item: Any,
    ) -> None:
        """Trigger bot restart on a daemon thread so the tray UI stays responsive."""
        del icon, item
        threading.Thread(
            target=self._run_restart_callback,
            name="tray-restart",
            daemon=True,
        ).start()

    def _handle_exit(
        self,
        icon: Any,
        item: Any,
    ) -> None:
        """Invoke exit cleanup safely and stop the tray icon event loop."""
        del item
        try:
            self._on_exit()
        except Exception:
            logger.exception("Unhandled error during tray exit callback.")
        finally:
            icon.stop()

    def run(self) -> None:
        """Create and run the tray icon loop (blocking; call on the main thread)."""
        menu = pystray.Menu(
            pystray.MenuItem("Open Config", self._handle_open_config),
            pystray.MenuItem("Restart Bot", self._handle_restart),
            pystray.MenuItem("Exit", self._handle_exit),
        )
        icon = pystray.Icon(
            name="EsliBot",
            icon=_create_tray_image(),
            title=self._title,
            menu=menu,
        )
        with self._lock:
            self._icon = icon
        try:
            icon.run()
        finally:
            with self._lock:
                self._icon = None

    def stop(self) -> None:
        """Stop the running tray icon if active."""
        with self._lock:
            icon = self._icon
        if icon is not None:
            try:
                icon.stop()
            except Exception:
                logger.exception("Failed to stop tray icon cleanly.")
