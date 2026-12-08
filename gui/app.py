"""PySide6 QApplication and QSystemTrayIcon entrypoint for EsliBot."""

from __future__ import annotations

import logging
import sys
import threading
import time

from PySide6.QtGui import QAction
from PySide6.QtWidgets import QApplication, QMenu, QSystemTrayIcon

from core.state import RuntimeControllerProtocol
from gui.bridge import RuntimeBridge
from gui.main_window import MainWindow
from gui.theme import DARK_STYLESHEET, create_qt_app_icon

logger = logging.getLogger(__name__)


def run_gui(runtime: RuntimeControllerProtocol, start_minimized: bool = False) -> int:
    """Launch the PySide6 desktop window, system tray icon, and background runtime."""
    app = QApplication(sys.argv)
    app.setApplicationName("EsliBot")
    app.setQuitOnLastWindowClosed(False)
    app.setStyleSheet(DARK_STYLESHEET)

    icon = create_qt_app_icon()
    app.setWindowIcon(icon)

    bridge = RuntimeBridge()
    runtime.set_status_listener(bridge.emit_status)
    runtime.set_alert_listener(bridge.emit_alert)
    runtime.set_paired_listener(bridge.emit_paired)

    tray = QSystemTrayIcon(icon, app)
    tray.setToolTip("EsliBot Monitor")

    def _tray_notify(title: str, message: str) -> None:
        tray.showMessage(title, message, QSystemTrayIcon.MessageIcon.Information, 3000)

    window = MainWindow(runtime=runtime, bridge=bridge, tray_notify=_tray_notify)

    def _show_window() -> None:
        window.showNormal()
        window.raise_()
        window.activateWindow()

    def _toggle_window() -> None:
        if window.isVisible() and not window.isMinimized():
            window.hide()
        else:
            _show_window()

    last_trigger = 0.0

    def _on_tray_activated(reason: QSystemTrayIcon.ActivationReason) -> None:
        nonlocal last_trigger
        now = time.monotonic()
        if reason == QSystemTrayIcon.ActivationReason.Trigger:
            last_trigger = now
            _toggle_window()
        elif reason == QSystemTrayIcon.ActivationReason.DoubleClick:
            # Windows emits Trigger immediately before DoubleClick; avoid double-toggling.
            if now - last_trigger > 0.4:
                _toggle_window()
            else:
                _show_window()

    def _restart_runtime() -> None:
        threading.Thread(target=runtime.restart, daemon=True).start()

    def _exit_app() -> None:
        window.prepare_for_exit()
        tray.hide()
        runtime.set_status_listener(None)
        runtime.set_alert_listener(None)
        runtime.set_paired_listener(None)
        try:
            runtime.stop()
        except Exception:
            logger.exception("Error stopping runtime during exit.")
        app.quit()

    menu = QMenu()
    act_open = QAction("Paneli Aç", menu)
    act_open.triggered.connect(_show_window)
    act_restart = QAction("Botu Yeniden Başlat", menu)
    act_restart.triggered.connect(_restart_runtime)
    act_exit = QAction("Çıkış", menu)
    act_exit.triggered.connect(_exit_app)
    menu.addAction(act_open)
    menu.addAction(act_restart)
    menu.addSeparator()
    menu.addAction(act_exit)

    tray.setContextMenu(menu)
    tray.activated.connect(_on_tray_activated)
    tray.show()

    threading.Thread(target=runtime.start, daemon=True).start()

    if not start_minimized:
        _show_window()

    return app.exec()
