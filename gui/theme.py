"""Commercial dark theme stylesheet, status badge palette, and painted app icon."""

from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap

from core.state import BotState

DARK_STYLESHEET = """
QMainWindow, QWidget {
    background-color: #0f172a;
    color: #e2e8f0;
    font-family: "Segoe UI", sans-serif;
    font-size: 13px;
}
QFrame#Card, QFrame#HeaderBar {
    background-color: #1e293b;
    border: 1px solid #334155;
    border-radius: 8px;
}
QLabel#AppTitle {
    font-size: 18px;
    font-weight: 700;
    color: #f8fafc;
    background: transparent;
}
QLabel#SectionTitle {
    font-size: 14px;
    font-weight: 600;
    color: #f1f5f9;
    background: transparent;
}
QLabel#MutedText {
    color: #94a3b8;
    font-size: 12px;
    background: transparent;
}
QLabel#PairingCode {
    font-family: "Consolas", "Cascadia Mono", monospace;
    font-size: 26px;
    font-weight: 700;
    letter-spacing: 4px;
    color: #10b981;
    background-color: #0f172a;
    border: 1px solid #334155;
    border-radius: 8px;
    padding: 8px 16px;
}
QLabel#SuccessBanner {
    background-color: #064e3b;
    color: #6ee7b7;
    border: 1px solid #10b981;
    border-radius: 8px;
    padding: 8px 12px;
    font-weight: 600;
}
QTabWidget::pane {
    background-color: #0f172a;
    border: 1px solid #334155;
    border-radius: 8px;
    padding: 8px;
}
QTabBar::tab {
    background-color: #1e293b;
    color: #94a3b8;
    border: 1px solid #334155;
    border-bottom: none;
    border-top-left-radius: 8px;
    border-top-right-radius: 8px;
    padding: 8px 18px;
    margin-right: 4px;
    font-weight: 600;
}
QTabBar::tab:selected {
    background-color: #334155;
    color: #f8fafc;
}
QTabBar::tab:hover:!selected {
    color: #e2e8f0;
}
QPushButton {
    background-color: #334155;
    color: #f1f5f9;
    border: 1px solid #475569;
    border-radius: 8px;
    padding: 7px 14px;
    font-weight: 600;
}
QPushButton:hover {
    background-color: #475569;
}
QPushButton:disabled {
    background-color: #1e293b;
    color: #64748b;
    border-color: #334155;
}
QPushButton#PrimaryButton {
    background-color: #3b82f6;
    color: #ffffff;
    border: 1px solid #2563eb;
}
QPushButton#PrimaryButton:hover {
    background-color: #2563eb;
}
QPushButton#AccentButton {
    background-color: #10b981;
    color: #06281e;
    border: 1px solid #059669;
}
QPushButton#AccentButton:hover {
    background-color: #34d399;
}
QLineEdit, QSpinBox, QListWidget, QPlainTextEdit {
    background-color: #0f172a;
    color: #f1f5f9;
    border: 1px solid #334155;
    border-radius: 8px;
    padding: 6px 10px;
}
QLineEdit:focus, QSpinBox:focus, QListWidget:focus, QPlainTextEdit:focus {
    border-color: #3b82f6;
}
QProgressBar {
    background-color: #0f172a;
    border: 1px solid #334155;
    border-radius: 6px;
    height: 12px;
    text-align: center;
}
QProgressBar::chunk {
    background-color: #10b981;
    border-radius: 5px;
}
QCheckBox {
    spacing: 8px;
    background: transparent;
}
QCheckBox::indicator {
    width: 16px;
    height: 16px;
    border-radius: 4px;
    border: 1px solid #475569;
    background-color: #0f172a;
}
QCheckBox::indicator:checked {
    background-color: #10b981;
    border-color: #10b981;
}
"""

STATUS_STYLES: dict[BotState, tuple[str, str, str]] = {
    BotState.ONLINE: ("● Bot Aktif — Telegram Bağlı", "#064e3b", "#6ee7b7"),
    BotState.PAIRING: ("● Eşleştirme Bekliyor", "#78350f", "#fcd34d"),
    BotState.STARTING: ("● Başlatılıyor...", "#1e3a8a", "#93c5fd"),
    BotState.UNCONFIGURED: ("● Token Girilmedi", "#334155", "#cbd5e1"),
    BotState.ERROR: ("● Bağlantı Hatası", "#7f1d1d", "#fca5a5"),
    BotState.STOPPED: ("● Durduruldu", "#1e293b", "#94a3b8"),
}


def create_qt_app_icon() -> QIcon:
    """Paint a crisp 64x64 shield/monitor EsliBot icon without external assets."""
    pixmap = QPixmap(64, 64)
    pixmap.fill(Qt.GlobalColor.transparent)

    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

    shield = QPainterPath()
    shield.moveTo(32, 4)
    shield.lineTo(56, 14)
    shield.quadTo(56, 42, 32, 60)
    shield.quadTo(8, 42, 8, 14)
    shield.closeSubpath()

    grad = QLinearGradient(QPointF(8, 4), QPointF(56, 60))
    grad.setColorAt(0.0, QColor("#3b82f6"))
    grad.setColorAt(1.0, QColor("#0f172a"))
    painter.fillPath(shield, grad)
    painter.setPen(QPen(QColor("#93c5fd"), 2.0))
    painter.drawPath(shield)

    # Inner monitor screen + emerald pulse line
    screen = QRectF(18, 20, 28, 18)
    painter.setBrush(QColor("#0f172a"))
    painter.setPen(QPen(QColor("#e2e8f0"), 1.8))
    painter.drawRoundedRect(screen, 3.0, 3.0)

    pulse = QPainterPath()
    pulse.moveTo(21, 30)
    pulse.lineTo(26, 30)
    pulse.lineTo(29, 24)
    pulse.lineTo(34, 34)
    pulse.lineTo(37, 28)
    pulse.lineTo(43, 28)
    painter.setPen(QPen(QColor("#10b981"), 2.2))
    painter.drawPath(pulse)

    painter.setPen(QPen(QColor("#cbd5e1"), 2.2))
    painter.drawLine(32, 38, 32, 43)
    painter.drawLine(25, 44, 39, 44)
    painter.end()

    return QIcon(pixmap)
