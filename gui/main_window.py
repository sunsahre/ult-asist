"""Main PySide6 desktop control window for EsliBot."""

from __future__ import annotations

import logging
import os
import sys
import threading
from collections.abc import Callable
from dataclasses import replace

from PySide6 import QtWidgets as qw
from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QCloseEvent, QShowEvent

from core.autostart import is_autostart_enabled, set_autostart
from core.config import AppConfig
from core.events import AlertEvent
from core.state import BotState, RuntimeControllerProtocol, RuntimeStatus
from gui.ai_tab import AISupportTab
from gui.bridge import RuntimeBridge
from gui.theme import STATUS_STYLES

logger = logging.getLogger(__name__)
_MONS = (("system", "Sistem İzleyici"), ("folder", "Klasör İzleyici"), ("process", "Süreç İzleyici"))  # noqa: E501
_METRICS = (("cpu", "CPU Kullanımı"), ("ram", "RAM Kullanımı"), ("disk", "Disk Kullanımı"))


def _lbl(text: str, name: str = "") -> qw.QLabel:
    lbl = qw.QLabel(text)
    if name:
        lbl.setObjectName(name)
    return lbl


def _card(title: str = "") -> tuple[qw.QFrame, qw.QVBoxLayout]:
    frame = qw.QFrame()
    frame.setObjectName("Card")
    box = qw.QVBoxLayout(frame)
    box.setContentsMargins(12, 10, 12, 10)
    box.setSpacing(6)
    if title:
        box.addWidget(_lbl(title, "SectionTitle"))
    return frame, box


def _btn(text: str, slot: Callable[[], object], name: str = "") -> qw.QPushButton:
    btn = qw.QPushButton(text)
    if name:
        btn.setObjectName(name)
    btn.clicked.connect(slot)
    return btn


def _hbox(*widgets: qw.QWidget, stretch: bool = False) -> qw.QHBoxLayout:
    row = qw.QHBoxLayout()
    for w in widgets:
        row.addWidget(w)
    if stretch:
        row.addStretch()
    return row


class MainWindow(qw.QMainWindow):
    """Three-tab EsliBot desktop control center with non-blocking runtime controls."""

    def __init__(
        self,
        runtime: RuntimeControllerProtocol,
        bridge: RuntimeBridge,
        tray_notify: Callable[[str, str], None] | None = None,
    ) -> None:
        super().__init__()
        self._runtime, self._bridge, self._tray_notify = runtime, bridge, tray_notify
        self._force_quit = self._tray_notified = False
        self._active_code = ""
        self.setWindowTitle("EsliBot — PC Kontrol Merkezi")
        self.setMinimumSize(760, 540)
        root = qw.QWidget()
        layout = qw.QVBoxLayout(root)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(10)
        layout.addWidget(self._build_header())
        tabs = qw.QTabWidget()
        tabs.addTab(self._build_dashboard_tab(), "Kontrol Paneli")
        tabs.addTab(self._build_settings_tab(), "Ayarlar")
        self._ai_tab = AISupportTab(self._runtime)
        tabs.addTab(self._ai_tab, "AI Destek")
        tabs.addTab(self._build_events_tab(), "Canlı Olaylar")
        layout.addWidget(tabs, 1)
        self.setCentralWidget(root)
        self._bridge.status_changed.connect(self._on_status_changed)
        self._bridge.alert_received.connect(self._on_alert_received)
        self._bridge.paired.connect(self._on_paired)
        self._timer = QTimer(self)
        self._timer.setInterval(2000)
        self._timer.timeout.connect(self._refresh_telemetry)
        self._timer.start()
        self._on_status_changed(self._runtime.get_status())
        self._refresh_telemetry()

    def _build_header(self) -> qw.QFrame:
        bar = qw.QFrame()
        bar.setObjectName("HeaderBar")
        row = qw.QHBoxLayout(bar)
        row.setContentsMargins(14, 10, 14, 10)
        info = qw.QVBoxLayout()
        self._status_pill = qw.QLabel("● Başlatılıyor...")
        self._status_detail = _lbl("Hazırlanıyor...", "MutedText")
        info.addLayout(_hbox(_lbl("EsliBot", "AppTitle"), self._status_pill, stretch=True))
        info.addWidget(self._status_detail)
        row.addLayout(info, 1)
        self._btn_start = _btn("Başlat", lambda: self._run_async(self._runtime.start), "PrimaryButton")  # noqa: E501
        self._btn_stop = _btn("Durdur", lambda: self._run_async(self._runtime.stop))
        row.addWidget(self._btn_start)
        row.addWidget(self._btn_stop)
        row.addWidget(_btn("Yeniden Başlat", lambda: self._run_async(self._runtime.restart)))
        return bar

    def _build_dashboard_tab(self) -> qw.QWidget:
        page = qw.QWidget()
        col, m_row = qw.QVBoxLayout(page), qw.QHBoxLayout()
        col.setSpacing(10)
        self._metrics: dict[str, tuple[qw.QProgressBar, qw.QLabel]] = {}
        for key, title in _METRICS:
            card, box = _card(title)
            val, bar = _lbl("—", "MutedText"), qw.QProgressBar()
            bar.setRange(0, 100)
            bar.setTextVisible(False)
            box.addWidget(val)
            box.addWidget(bar)
            m_row.addWidget(card, 1)
            self._metrics[key] = (bar, val)
        col.addLayout(m_row)
        mon_card, mon_box = _card("Aktif İzleyiciler")
        self._mon_checks: dict[str, qw.QCheckBox] = {}
        for name, label in _MONS:
            cb = qw.QCheckBox(label)
            cb.clicked.connect(lambda _=False, target=name: self._on_toggle_monitor(target))
            self._mon_checks[name] = cb
        mon_box.addLayout(_hbox(*self._mon_checks.values(), stretch=True))
        col.addWidget(mon_card)
        pair_card, pair_box = _card("Telegram Eşleştirme")
        self._paired_lbl = _lbl("Henüz Telegram hesabı bağlanmadı.", "MutedText")
        self._code_lbl = _lbl("------", "PairingCode")
        self._code_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._btn_copy = _btn("Kodu Kopyala (/pair)", self._on_copy_code)
        self._btn_copy.setEnabled(False)
        self._countdown_lbl = _lbl("Kod üretmek için düğmeye tıklayın.", "MutedText")
        pair_box.addWidget(self._paired_lbl)
        pair_box.addLayout(_hbox(self._code_lbl, _btn("Eşleştirme Kodu Üret", self._on_generate_code, "AccentButton"), self._btn_copy, stretch=True))  # noqa: E501
        pair_box.addWidget(self._countdown_lbl)
        col.addWidget(pair_card)
        col.addStretch()
        return page

    def _build_settings_tab(self) -> qw.QWidget:
        cfg = self._runtime.get_config()
        inner = qw.QWidget()
        col, (f_card, f_box), form = qw.QVBoxLayout(inner), _card(), qw.QFormLayout()
        col.setSpacing(10)
        self._token_edit = qw.QLineEdit(cfg.bot_token if cfg.has_bot_token() else "")
        self._token_edit.setPlaceholderText("123456:ABC-DEF...")
        self._token_edit.setEchoMode(qw.QLineEdit.EchoMode.Password)
        self._btn_tok = _btn("Göster", self._toggle_token)
        tok_row = _hbox(self._token_edit, self._btn_tok)
        tok_row.setStretch(0, 1)
        form.addRow("Bot Token:", tok_row)
        self._chat_edit = qw.QLineEdit(str(cfg.authorized_chat_id or ""))
        self._chat_edit.setPlaceholderText("Opsiyonel — /pair ile otomatik dolar")
        form.addRow("Yetkili Chat ID:", self._chat_edit)
        self._cpu_spin, self._ram_spin = qw.QSpinBox(), qw.QSpinBox()
        for sp, val in ((self._cpu_spin, cfg.cpu_threshold), (self._ram_spin, cfg.ram_threshold)):
            sp.setRange(10, 100)
            sp.setSuffix(" %")
            sp.setValue(max(10, min(100, int(round(val)))))
        form.addRow("Eşik Değerleri:", _hbox(qw.QLabel("CPU:"), self._cpu_spin, qw.QLabel("RAM:"), self._ram_spin, stretch=True))  # noqa: E501
        self._term_cb = qw.QCheckBox("Uzak Terminal (/cmd, /ps) Etkin")
        self._term_cb.setChecked(cfg.enable_remote_terminal)
        self._auto_cb = qw.QCheckBox("Windows ile Otomatik Başlat")
        self._auto_cb.setChecked(is_autostart_enabled())
        form.addRow("", self._term_cb)
        form.addRow("", self._auto_cb)
        f_box.addLayout(form)
        col.addWidget(f_card)
        f_frame, self._folders_lw = self._make_list("İzlenen Klasörler", "Klasör Ekle", cfg.watched_folders, self._add_folder)  # noqa: E501
        p_frame, self._procs_lw = self._make_list("İzlenen Süreçler", "Uygulama Ekle", cfg.watched_processes, self._add_process)  # noqa: E501
        col.addLayout(_hbox(f_frame, p_frame))
        self._save_banner = _lbl("", "SuccessBanner")
        self._save_banner.hide()
        col.addWidget(self._save_banner)
        col.addWidget(_btn("💾 Kaydet ve Botu Yeniden Başlat", self._on_save_settings, "PrimaryButton"))  # noqa: E501
        scroll = qw.QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(qw.QFrame.Shape.NoFrame)
        scroll.setWidget(inner)
        return scroll

    def _make_list(
        self, title: str, add_lbl: str, items: list[str], on_add: Callable[[], None]
    ) -> tuple[qw.QFrame, qw.QListWidget]:
        card, box = _card(title)
        lw = qw.QListWidget()
        lw.setMaximumHeight(100)
        lw.addItems(items)
        box.addWidget(lw)
        box.addLayout(_hbox(_btn(add_lbl, on_add), _btn("Sil", lambda: [lw.takeItem(lw.row(i)) for i in lw.selectedItems()])))  # noqa: E501
        return card, lw

    def _build_events_tab(self) -> qw.QWidget:
        page = qw.QWidget()
        col = qw.QVBoxLayout(page)
        self._events_log = qw.QPlainTextEdit(readOnly=True, maximumBlockCount=300)
        col.addWidget(self._events_log, 1)
        col.addLayout(_hbox(_btn("Veri Klasörünü Aç", self._open_data_dir), _btn("Temizle", self._events_log.clear), stretch=True))  # noqa: E501
        return page

    def _run_async(self, fn: Callable[[], None]) -> None:
        threading.Thread(target=lambda: self._safe_call(fn), daemon=True).start()

    @staticmethod
    def _safe_call(fn: Callable[[], None]) -> None:
        try:
            fn()
        except Exception:
            logger.exception("GUI async runtime call failed.")

    def _on_status_changed(self, status: RuntimeStatus) -> None:
        text, bg, fg = STATUS_STYLES.get(status.state, STATUS_STYLES[BotState.STOPPED])
        self._status_pill.setText(text)
        self._status_pill.setStyleSheet(f"background:{bg}; color:{fg}; border-radius:10px; padding:4px 10px; font-weight:600;")  # noqa: E501
        self._status_detail.setText(status.detail or "")
        self._btn_start.setEnabled(status.state in (BotState.STOPPED, BotState.ERROR, BotState.UNCONFIGURED))  # noqa: E501
        self._btn_stop.setEnabled(status.state != BotState.STOPPED)
        cid = status.authorized_chat_id
        self._paired_lbl.setText(f"✅ Bağlı Chat ID: {cid}" if cid else "Henüz Telegram hesabı bağlanmadı.")  # noqa: E501
        self._sync_monitors(status.monitor_states)

    def _sync_monitors(self, states: dict[str, bool]) -> None:
        for name, enabled in states.items():
            if name in self._mon_checks:
                self._mon_checks[name].setChecked(bool(enabled))

    def _on_alert_received(self, event: AlertEvent) -> None:
        ts = event.timestamp.astimezone().strftime("%H:%M:%S")
        self._events_log.appendPlainText(f"[{ts}] [{event.severity.upper()}] {event.title} — {event.message}")  # noqa: E501

    def _on_paired(self, chat_id: int) -> None:
        self._paired_lbl.setText(f"✅ Bağlı Chat ID: {chat_id}")
        self._chat_edit.setText(str(chat_id))
        self._set_pairing_ui("", "Eşleştirme tamamlandı!")

    def _set_pairing_ui(self, code: str, info_text: str) -> None:
        self._active_code = code
        self._code_lbl.setText(code or "------")
        self._btn_copy.setEnabled(bool(code))
        self._countdown_lbl.setText(info_text)

    def _refresh_telemetry(self) -> None:
        if not self.isVisible():
            return
        snap = self._runtime.get_system_snapshot()
        if snap:
            cpu, ram, disk = float(snap.get("cpu_percent", 0.0)), float(snap.get("ram_percent", 0.0)), float(snap.get("disk_percent", 0.0))  # noqa: E501
            for key, pct, txt in (
                ("cpu", cpu, f"%{cpu:.1f}"),
                ("ram", ram, f"%{ram:.1f} ({snap.get('ram_used_gb', 0)}/{snap.get('ram_total_gb', 0)} GB)"),  # noqa: E501
                ("disk", disk, f"%{disk:.1f} ({snap.get('disk_drive', '')} {snap.get('disk_used_gb', 0)}/{snap.get('disk_total_gb', 0)} GB)"),  # noqa: E501
            ):
                bar, lbl = self._metrics[key]
                bar.setValue(max(0, min(100, int(round(pct)))))
                lbl.setText(txt)
            if isinstance(snap.get("monitors"), dict):
                self._sync_monitors(snap["monitors"])
        active = self._runtime.get_active_pairing_code()
        if active is not None:
            self._set_pairing_ui(active[0], f"Kalan süre: {max(0, int(active[1]))} sn — /pair {active[0]}")  # noqa: E501
        elif self._active_code:
            self._set_pairing_ui("", "Kod süresi doldu. Yeni kod üretebilirsiniz.")

    def _on_toggle_monitor(self, target: str) -> None:
        self._sync_monitors(self._runtime.toggle_monitor(target))

    def _on_generate_code(self) -> None:
        code, rem = self._runtime.generate_pairing_code()
        self._set_pairing_ui(code, f"Kalan süre: {max(0, int(rem))} sn — /pair {code}")

    def _on_copy_code(self) -> None:
        cb = qw.QApplication.clipboard()
        if cb is not None and self._active_code:
            cb.setText(f"/pair {self._active_code}")
            self._countdown_lbl.setText(f"Kopyalandı: /pair {self._active_code}")

    def _toggle_token(self) -> None:
        hidden = self._token_edit.echoMode() == qw.QLineEdit.EchoMode.Password
        self._token_edit.setEchoMode(qw.QLineEdit.EchoMode.Normal if hidden else qw.QLineEdit.EchoMode.Password)  # noqa: E501
        self._btn_tok.setText("Gizle" if hidden else "Göster")

    def _add_folder(self) -> None:
        folder = qw.QFileDialog.getExistingDirectory(self, "İzlenecek Klasör Seç")
        if folder and not self._folders_lw.findItems(folder, Qt.MatchFlag.MatchExactly):
            self._folders_lw.addItem(folder)

    def _add_process(self) -> None:
        name, ok = qw.QInputDialog.getText(self, "Uygulama Ekle", "Süreç adı (örn. chrome.exe):")
        cleaned = name.strip()
        if ok and cleaned and not self._procs_lw.findItems(cleaned, Qt.MatchFlag.MatchExactly):
            self._procs_lw.addItem(cleaned)

    def _on_save_settings(self) -> None:
        try:
            chat_id = int(self._chat_edit.text().strip() or "0")
        except ValueError:
            chat_id = 0
        updated = replace(
            self._runtime.get_config(),
            bot_token=self._token_edit.text().strip() or AppConfig.bot_token,
            authorized_chat_id=chat_id,
            cpu_threshold=float(self._cpu_spin.value()),
            ram_threshold=float(self._ram_spin.value()),
            enable_remote_terminal=self._term_cb.isChecked(),
            watched_folders=[self._folders_lw.item(i).text() for i in range(self._folders_lw.count())],  # noqa: E501
            watched_processes=[self._procs_lw.item(i).text() for i in range(self._procs_lw.count())],  # noqa: E501
        )
        ok_auto, auto_msg = set_autostart(self._auto_cb.isChecked())
        self._run_async(lambda: self._runtime.save_and_restart(updated))
        note = "" if ok_auto else f" ({auto_msg})"
        self._save_banner.setText(f"✅ Ayarlar kaydedildi, bot yeniden başlatılıyor...{note}")
        self._save_banner.show()
        QTimer.singleShot(4000, self._save_banner.hide)

    def _open_data_dir(self) -> None:
        if sys.platform == "win32":
            os.startfile(str(self._runtime.config_path.parent))  # type: ignore[attr-defined]

    def prepare_for_exit(self) -> None:
        """Allow closeEvent to terminate the window cleanly on application exit."""
        self._force_quit = True

    def showEvent(self, event: QShowEvent) -> None:
        super().showEvent(event)
        self._refresh_telemetry()

    def closeEvent(self, event: QCloseEvent) -> None:
        if not self._force_quit:
            event.ignore()
            self.hide()
            if not self._tray_notified and self._tray_notify is not None:
                self._tray_notified = True
                self._tray_notify("EsliBot", "EsliBot arka planda çalışmaya devam ediyor.")
            return
        self._timer.stop()
        super().closeEvent(event)
