"""PySide6 AI Destek (Dual-Mode: Easy Local 9B & Cloud Token) settings tab."""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable
from dataclasses import replace

from PySide6 import QtWidgets as qw
from PySide6.QtCore import QTimer, Signal

from ai.local_server import check_local_health, ensure_local_server_running, stop_local_server
from core.config import AIConfig
from core.state import RuntimeControllerProtocol

logger = logging.getLogger(__name__)
_MODES = (
    ("⚡ Easy — Yerel 9B AI (LOCALAI)", "easy"),
    ("☁️ Cloud — Bulut Modelleri (Token)", "cloud"),
    ("⚪ Kapalı", "off"),
)
_PROVIDERS = ("gemini", "openai", "openrouter", "custom")


def _lbl(text: str, name: str = "") -> qw.QLabel:
    lbl = qw.QLabel(text)
    if name:
        lbl.setObjectName(name)
    return lbl


def _card(title: str) -> tuple[qw.QFrame, qw.QVBoxLayout]:
    frame = qw.QFrame()
    frame.setObjectName("Card")
    box = qw.QVBoxLayout(frame)
    box.setContentsMargins(12, 10, 12, 10)
    box.setSpacing(6)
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


def _line(value: str, placeholder: str = "", password: bool = False) -> qw.QLineEdit:
    edit = qw.QLineEdit(value, placeholderText=placeholder)
    if password:
        edit.setEchoMode(qw.QLineEdit.EchoMode.Password)
    return edit


class AISupportTab(qw.QWidget):
    """Settings tab for Dual-Mode AI Support (Easy Local 9B & Cloud Token)."""

    _server_status_ready = Signal(bool, str)

    def __init__(self, runtime: RuntimeControllerProtocol) -> None:
        super().__init__()
        self._runtime = runtime
        cfg = self._runtime.get_config().ai
        outer = qw.QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        inner = qw.QWidget()
        col = qw.QVBoxLayout(inner)
        col.setSpacing(10)
        col.addWidget(self._build_mode_card(cfg))
        col.addWidget(self._build_easy_card(cfg))
        col.addWidget(self._build_cloud_card(cfg))
        self._save_banner = _lbl("", "SuccessBanner")
        self._save_banner.hide()
        col.addWidget(self._save_banner)
        col.addWidget(_btn("💾 AI Ayarlarını Kaydet ve Uygula", self._on_save, "PrimaryButton"))
        col.addStretch()
        scroll = qw.QScrollArea(widgetResizable=True)
        scroll.setFrameShape(qw.QFrame.Shape.NoFrame)
        scroll.setWidget(inner)
        outer.addWidget(scroll)
        self._server_status_ready.connect(self._on_server_status)
        self._check_local_server()

    def _build_mode_card(self, cfg: AIConfig) -> qw.QFrame:
        card, box = _card("AI Destek Modu")
        form = qw.QFormLayout()
        self._mode_combo = qw.QComboBox()
        for label, value in _MODES:
            self._mode_combo.addItem(label, value)
        self._mode_combo.setCurrentIndex(max(0, self._mode_combo.findData(cfg.mode)))
        form.addRow("Aktif Mod:", self._mode_combo)
        box.addLayout(form)
        self._allow_tools_cb = qw.QCheckBox("Sınırlı PC Araçlarına (Skills & Tools) İzin Ver")
        self._allow_tools_cb.setChecked(cfg.allow_tools)
        self._chat_mode_cb = qw.QCheckBox("Telegram AI Sohbet Modu (Düz Mesajları AI'a Gönder)")
        self._chat_mode_cb.setChecked(cfg.chat_mode)
        self._enrich_alerts_cb = qw.QCheckBox("Sistem Uyarılarını AI ile Zenginleştir")
        self._enrich_alerts_cb.setChecked(cfg.enrich_alerts)
        for cb in (self._allow_tools_cb, self._chat_mode_cb, self._enrich_alerts_cb):
            box.addWidget(cb)
        return card

    def _build_easy_card(self, cfg: AIConfig) -> qw.QFrame:
        card, box = _card("Easy Modu (Yerel 9B Sunucu)")
        self._local_status_lbl = _lbl("⚪ Sunucu Durumu Kontrol Ediliyor...", "MutedText")
        btn_start = _btn("🚀 9B Başlat", self._start_local_server, "AccentButton")
        btn_stop = _btn("🛑 Durdur", self._stop_local_server)
        btn_check = _btn("🔄 Kontrol Et", self._check_local_server)
        box.addLayout(_hbox(self._local_status_lbl, btn_start, btn_stop, btn_check, stretch=True))
        form = qw.QFormLayout()
        self._local_url_edit = _line(cfg.local_base_url, "http://127.0.0.1:1234/v1")
        form.addRow("Yerel API URL:", self._local_url_edit)
        self._local_dir_edit = _line(cfg.local_project_dir)
        dir_row = _hbox(self._local_dir_edit, _btn("Seç", self._browse_local_dir))
        dir_row.setStretch(0, 1)
        form.addRow("LOCALAI Klasörü:", dir_row)
        self._local_auto_cb = qw.QCheckBox("İstek Gelince Otomatik Başlat")
        self._local_auto_cb.setChecked(cfg.local_auto_start)
        form.addRow("", self._local_auto_cb)
        box.addLayout(form)
        return card

    def _build_cloud_card(self, cfg: AIConfig) -> qw.QFrame:
        card, box = _card("Cloud Modu (Token ile Bulut Modelleri)")
        form = qw.QFormLayout()
        self._cloud_provider_combo = qw.QComboBox()
        self._cloud_provider_combo.addItems(list(_PROVIDERS))
        idx = self._cloud_provider_combo.findText(cfg.cloud_provider)
        self._cloud_provider_combo.setCurrentIndex(max(0, idx))
        form.addRow("Sağlayıcı:", self._cloud_provider_combo)
        self._cloud_model_edit = _line(cfg.cloud_model, "gemini-2.5-flash veya gpt-4o-mini")
        form.addRow("Model Adı:", self._cloud_model_edit)
        self._cloud_url_edit = _line(cfg.cloud_base_url, "Opsiyonel — sadece Custom için")
        form.addRow("Özel Base URL:", self._cloud_url_edit)
        self._cloud_key_edit = _line(cfg.cloud_api_key, "API Token", password=True)
        self._btn_toggle_key = _btn("Göster", self._toggle_cloud_key)
        key_row = _hbox(self._cloud_key_edit, self._btn_toggle_key)
        key_row.setStretch(0, 1)
        form.addRow("API Token:", key_row)
        box.addLayout(form)
        return card

    def _browse_local_dir(self) -> None:
        folder = qw.QFileDialog.getExistingDirectory(self, "LOCALAI Klasörü Seç", self._local_dir_edit.text().strip())  # noqa: E501
        if folder:
            self._local_dir_edit.setText(folder)

    def _toggle_cloud_key(self) -> None:
        hidden = self._cloud_key_edit.echoMode() == qw.QLineEdit.EchoMode.Password
        self._cloud_key_edit.setEchoMode(qw.QLineEdit.EchoMode.Normal if hidden else qw.QLineEdit.EchoMode.Password)  # noqa: E501
        self._btn_toggle_key.setText("Gizle" if hidden else "Göster")

    def _draft_ai_config(self) -> AIConfig:
        prev = self._runtime.get_config().ai
        mode = str(self._mode_combo.currentData() or "easy")
        base_url = self._local_url_edit.text().strip().rstrip("/") or "http://127.0.0.1:1234/v1"
        health_url = prev.local_health_url
        if base_url != prev.local_base_url or not health_url:
            health_url = f"{base_url.removesuffix('/v1').rstrip('/')}/health"
        return replace(
            prev,
            enabled=mode != "off",
            mode=mode,
            allow_tools=self._allow_tools_cb.isChecked(),
            chat_mode=self._chat_mode_cb.isChecked(),
            enrich_alerts=self._enrich_alerts_cb.isChecked(),
            local_base_url=base_url,
            local_health_url=health_url,
            local_project_dir=self._local_dir_edit.text().strip(),
            local_auto_start=self._local_auto_cb.isChecked(),
            cloud_provider=self._cloud_provider_combo.currentText() or "gemini",
            cloud_model=self._cloud_model_edit.text().strip() or "gemini-2.5-flash",
            cloud_base_url=self._cloud_url_edit.text().strip().rstrip("/"),
            cloud_api_key=self._cloud_key_edit.text().strip(),
        )

    def _run_server_action(self, fn: Callable[[AIConfig], tuple[bool, str]]) -> None:
        ai_cfg = self._draft_ai_config()

        def worker() -> None:
            try:
                ok, detail = fn(ai_cfg)
            except Exception as exc:
                logger.exception("Local AI server action failed.")
                ok, detail = False, str(exc)
            self._server_status_ready.emit(ok, detail)

        threading.Thread(target=worker, daemon=True).start()

    def _check_local_server(self) -> None:
        self._run_server_action(lambda cfg: (check_local_health(cfg.local_health_url), ""))

    def _start_local_server(self) -> None:
        self._local_status_lbl.setText("⏳ 9B Sunucu Başlatılıyor...")
        self._run_server_action(ensure_local_server_running)

    def _stop_local_server(self) -> None:
        self._run_server_action(
            lambda cfg: (False if (r := stop_local_server())[0] else check_local_health(cfg.local_health_url), r[1])  # noqa: E501
        )

    def _on_server_status(self, active: bool, detail: str) -> None:
        base = "🟢 9B Sunucu Aktif" if active else "⚪ Sunucu Kapalı"
        self._local_status_lbl.setText(f"{base} — {detail}" if detail else base)

    def _on_save(self) -> None:
        updated = replace(self._runtime.get_config(), ai=self._draft_ai_config())
        threading.Thread(target=lambda: self._runtime.save_and_restart(updated), daemon=True).start()  # noqa: E501
        self._save_banner.setText("✅ AI ayarları kaydedildi, bot yeniden başlatılıyor...")
        self._save_banner.show()
        QTimer.singleShot(4000, self._save_banner.hide)
