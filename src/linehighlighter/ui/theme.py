"""Visual identity: the cold monochrome palette from the original app."""
from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPen, QPixmap

INK, MIST, SILVER, SLATE, NIGHT = "#E9ECEC", "#C9D2D4", "#8C9A9E", "#44545B", "#11171B"
OK, WARN, BAD = "#7FD1A6", "#F2C46D", "#F08A7E"

STYLE = f"""
QWidget {{ background:{NIGHT}; color:{INK}; font-size:13px; }}
QLabel {{ background:transparent; }}
QLabel#title {{ font-size:26px; font-weight:600; letter-spacing:1px; }}
QLabel#sub, QLabel#muted {{ color:{SILVER}; }}
QLabel#tiny {{ color:{SILVER}; font-size:10px; letter-spacing:1px; }}
QLabel#state {{ font-size:22px; font-weight:600; }}
QLabel#cardValue {{ font-size:15px; font-weight:600; }}
QFrame#card {{ border:1px solid {SLATE}; border-radius:8px; background:#151d22; }}
QFrame#rule {{ background:{SLATE}; max-height:1px; min-height:1px; }}
QPushButton {{ border:1px solid {SLATE}; border-radius:6px; padding:8px 14px; background:{NIGHT}; }}
QPushButton:hover {{ border-color:{SILVER}; background:#1a2329; }}
QPushButton:disabled {{ color:{SLATE}; border-color:#2a353b; }}
QPushButton#primary {{ background:{INK}; color:{NIGHT}; border-color:{INK}; font-size:17px;
                      font-weight:600; padding:14px; border-radius:8px; }}
QPushButton#primary:hover {{ background:{MIST}; }}
QPushButton#primary:disabled {{ background:{SLATE}; color:{SILVER}; border-color:{SLATE}; }}
QPushButton#danger {{ font-size:17px; font-weight:600; padding:14px; border-radius:8px; }}
QPushButton:checked {{ background:{MIST}; color:{NIGHT}; border-color:{MIST}; }}
QComboBox {{ border:1px solid {SLATE}; border-radius:6px; padding:6px 10px; }}
QComboBox:hover {{ border-color:{SILVER}; }}
QComboBox QAbstractItemView {{ background:{NIGHT}; border:1px solid {SLATE}; selection-background-color:{SLATE}; }}
QSlider::groove:horizontal {{ height:2px; background:{SLATE}; }}
QSlider::sub-page:horizontal {{ background:{SILVER}; }}
QSlider::handle:horizontal {{ background:{MIST}; width:14px; margin:-6px 0; border-radius:7px; }}
QCheckBox::indicator {{ width:16px; height:16px; border:1px solid {SLATE}; border-radius:4px; }}
QCheckBox::indicator:checked {{ background:{MIST}; }}
QProgressBar {{ border:1px solid {SLATE}; border-radius:4px; background:{NIGHT}; height:8px; text-align:center; }}
QProgressBar::chunk {{ background:{SILVER}; border-radius:3px; }}
QTabWidget::pane {{ border:1px solid {SLATE}; border-radius:6px; top:-1px; }}
QTabBar::tab {{ padding:8px 16px; color:{SILVER}; border:none; }}
QTabBar::tab:selected {{ color:{INK}; border-bottom:2px solid {INK}; }}
QToolTip {{ background:{NIGHT}; color:{INK}; border:1px solid {SLATE}; }}
"""


def app_icon(size=256) -> QIcon:
    pm = QPixmap(size, size)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    s = size / 64
    p.setBrush(QColor(NIGHT))
    p.setPen(Qt.NoPen)
    p.drawRoundedRect(QRectF(2 * s, 2 * s, 60 * s, 60 * s), 14 * s, 14 * s)
    p.setPen(QPen(QColor(SILVER), 3 * s, Qt.SolidLine, Qt.RoundCap))
    p.drawLine(int(14 * s), int(19 * s), int(50 * s), int(19 * s))
    p.drawLine(int(14 * s), int(45 * s), int(42 * s), int(45 * s))
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(INK))
    p.drawRoundedRect(QRectF(10 * s, 26 * s, 44 * s, 12 * s), 4 * s, 4 * s)
    p.end()
    return QIcon(pm)


def tray_icon() -> QIcon:
    pm = QPixmap(64, 64)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    p.setPen(QPen(QColor(SILVER), 4))
    p.drawLine(10, 16, 54, 16)
    p.drawLine(10, 48, 54, 48)
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(INK))
    p.drawRoundedRect(QRectF(6, 25, 52, 14), 4, 4)
    p.end()
    return QIcon(pm)
