"""Settings window + tray icon, in the cold monochrome identity."""
from __future__ import annotations

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QAction, QColor, QFont, QIcon, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (QApplication, QCheckBox, QComboBox, QFrame, QHBoxLayout, QLabel,
                               QMenu, QPushButton, QSlider, QSystemTrayIcon, QVBoxLayout, QWidget)

from . import __version__
from .settings import COLORS, MODES
from .state import LABELS, State

PALETTE = ("#E9ECEC", "#C9D2D4", "#8C9A9E", "#44545B", "#11171B")
STYLE = """
QWidget { background:#11171B; color:#E9ECEC; font-size:12px; }
QLabel#title { font-size:28px; font-weight:600; }
QLabel#sub { color:#8C9A9E; }
QLabel#tiny { color:#8C9A9E; font-size:9px; }
QLabel#status { border:1px solid #44545B; border-radius:4px; padding:10px 12px; }
QFrame#rule { background:#44545B; max-height:1px; min-height:1px; }
QPushButton { border:1px solid #44545B; border-radius:4px; padding:9px 14px; background:#11171B; }
QPushButton:hover { border-color:#8C9A9E; background:#1a2329; }
QPushButton:checked, QPushButton#primary { background:#E9ECEC; color:#11171B; border-color:#E9ECEC; }
QPushButton:checked:hover, QPushButton#primary:hover { background:#C9D2D4; }
QComboBox { border:1px solid #44545B; border-radius:4px; padding:6px 10px; }
QComboBox:hover { border-color:#8C9A9E; }
QComboBox QAbstractItemView { background:#11171B; border:1px solid #44545B; selection-background-color:#44545B; }
QSlider::groove:horizontal { height:2px; background:#44545B; }
QSlider::sub-page:horizontal { background:#8C9A9E; }
QSlider::handle:horizontal { background:#C9D2D4; width:12px; margin:-5px 0; border-radius:2px; }
QSlider::handle:horizontal:hover { background:#E9ECEC; }
QCheckBox::indicator { width:14px; height:14px; border:1px solid #44545B; border-radius:4px; }
QCheckBox::indicator:checked { background:#C9D2D4; }
"""
GLYPH = {State.TRACKING: "●", State.FALLBACK: "◐", State.OFF: "○", State.ERROR: "△",
         State.LOST: "◌", State.STARTING: "◌", State.CALIBRATING: "◌"}


def tray_icon() -> QIcon:
    pm = QPixmap(64, 64)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    p.setPen(QPen(QColor("#8C9A9E"), 3))
    p.drawLine(10, 18, 54, 18)
    p.drawLine(10, 46, 54, 46)
    p.setPen(Qt.NoPen)
    p.setBrush(QColor("#E9ECEC"))
    p.drawRoundedRect(QRectF(8, 26, 48, 12), 4, 4)
    p.end()
    return QIcon(pm)


def _section(text):
    box = QVBoxLayout()
    box.setSpacing(6)
    rule = QFrame()
    rule.setObjectName("rule")
    lab = QLabel(text)
    lab.setObjectName("tiny")
    box.addWidget(rule)
    box.addWidget(lab)
    return box


class SettingsWindow(QWidget):
    def __init__(self, controller):
        super().__init__()
        self.c = controller
        self.setWindowTitle("Line Highlighter")
        self.setMinimumWidth(460)
        self.setStyleSheet(STYLE)
        f = QFont()
        f.setLetterSpacing(QFont.AbsoluteSpacing, 1.0)
        self.setFont(f)

        root = QVBoxLayout(self)
        root.setContentsMargins(32, 28, 32, 24)
        root.setSpacing(12)
        title = QLabel("STAY ON THE LINE.")
        title.setObjectName("title")
        sub = QLabel("Highlights the line you are reading, in any app.")
        sub.setObjectName("sub")
        root.addWidget(title)
        root.addWidget(sub)

        self.status = QLabel()
        self.status.setObjectName("status")
        self.status.setWordWrap(True)
        self.status.setAccessibleName("Tracking status")
        root.addWidget(self.status)

        root.addLayout(_section("TRACKING"))
        row = QHBoxLayout()
        self.toggle = QPushButton("HIGHLIGHT ON")
        self.toggle.setCheckable(True)
        self.toggle.toggled.connect(lambda on: self.c.set_enabled(on))
        self.calibrate = QPushButton("CALIBRATE")
        self.calibrate.setObjectName("primary")
        self.calibrate.clicked.connect(lambda: self.c.calibrate())
        row.addWidget(self.toggle)
        row.addWidget(self.calibrate)
        root.addLayout(row)
        self.source = self._combo(root, "INPUT", [("Eye tracking (webcam)", "eyetrax"),
                                                  ("Mouse pointer (not eye tracking)", "mouse")], "source")

        root.addLayout(_section("HIGHLIGHT"))
        self.mode = self._combo(root, "MODE", [(m.title(), m) for m in MODES], "reading_mode")
        self.color = self._combo(root, "COLOUR", [(k, v) for k, v in COLORS.items()], "color")
        self.opacity = self._slider(root, "OPACITY", 5, 90, "opacity", 100, "{:.0f}%")
        self.thickness = self._slider(root, "THICKNESS", 0, 24, "thickness", 1, "{:.0f} pt")

        root.addLayout(_section("RESPONSE"))
        self.sens = self._slider(root, "SENSITIVITY  (steady <-> responsive)", 0, 100, "sensitivity", 100, "{:.0f}%")

        root.addLayout(_section("SYSTEM"))
        self.fallback = QCheckBox("Fall back to mouse if eye tracking is unavailable")
        self.fallback.toggled.connect(lambda v: self.c.update(auto_fallback=v))
        root.addWidget(self.fallback)
        reset = QPushButton("RESET SETTINGS")
        reset.clicked.connect(self._reset)
        root.addWidget(reset)
        foot = QLabel(f"v{__version__}  ·  Camera and screen images are processed on this device only.")
        foot.setObjectName("tiny")
        root.addWidget(foot)

        self.c.status_changed.connect(self.show_status)
        self.refresh()
        self.show_status(self.c.state, self.c.message)

    # -- builders ---------------------------------------------------------
    def _combo(self, root, label, items, field):
        row = QHBoxLayout()
        lab = QLabel(label)
        lab.setObjectName("tiny")
        cb = QComboBox()
        for text, value in items:
            cb.addItem(text, value)
        cb.setAccessibleName(label)
        cb.currentIndexChanged.connect(lambda _i, cb=cb: self.c.update(**{field: cb.currentData()}))
        row.addWidget(lab, 1)
        row.addWidget(cb, 3)
        root.addLayout(row)
        cb.field = field
        return cb

    def _slider(self, root, label, lo, hi, field, scale, fmt):
        row = QHBoxLayout()
        lab = QLabel(label)
        lab.setObjectName("tiny")
        sl = QSlider(Qt.Horizontal)
        sl.setRange(lo, hi)
        sl.setAccessibleName(label)
        val = QLabel()
        val.setMinimumWidth(48)
        val.setAlignment(Qt.AlignRight | Qt.AlignVCenter)

        def changed(v):
            val.setText(fmt.format(v))
            self.c.update(**{field: v / scale})
        sl.valueChanged.connect(changed)
        row.addWidget(lab, 2)
        row.addWidget(sl, 4)
        row.addWidget(val)
        root.addLayout(row)
        sl.field, sl.scale, sl.val, sl.fmt = field, scale, val, fmt
        return sl

    # -- state ------------------------------------------------------------
    def refresh(self):
        s = self.c.settings
        for w in (self.toggle, self.source, self.mode, self.color, self.opacity, self.thickness,
                  self.sens, self.fallback):
            w.blockSignals(True)
        self.toggle.setChecked(s.enabled)
        self.toggle.setText("HIGHLIGHT ON" if s.enabled else "HIGHLIGHT OFF")
        for cb in (self.source, self.mode, self.color):
            cb.setCurrentIndex(max(0, cb.findData(getattr(s, cb.field))))
        for sl in (self.opacity, self.thickness, self.sens):
            v = round(getattr(s, sl.field) * sl.scale)
            sl.setValue(v)
            sl.val.setText(sl.fmt.format(v))
        self.fallback.setChecked(s.auto_fallback)
        for w in (self.toggle, self.source, self.mode, self.color, self.opacity, self.thickness,
                  self.sens, self.fallback):
            w.blockSignals(False)

    def _reset(self):
        self.c.reset_settings()
        self.refresh()

    def show_status(self, state, message):
        self.status.setText(f"{GLYPH.get(state, '')}  {LABELS[state]}\n{message}".strip())
        self.toggle.setText("HIGHLIGHT ON" if self.c.settings.enabled else "HIGHLIGHT OFF")


class Tray:
    def __init__(self, controller, window):
        self.tray = QSystemTrayIcon(tray_icon())
        menu = QMenu()
        self.enable = QAction("Highlight on", checkable=True)
        self.enable.setChecked(controller.settings.enabled)
        self.enable.toggled.connect(lambda on: (controller.set_enabled(on), window.refresh()))
        menu.addAction(self.enable)
        menu.addAction("Settings...", lambda: (window.show(), window.raise_(), window.activateWindow()))
        menu.addAction("Calibrate...", controller.calibrate)
        menu.addSeparator()
        menu.addAction("Quit", QApplication.quit)
        self.menu = menu
        self.tray.setContextMenu(menu)
        self.tray.setToolTip("Line Highlighter")
        self.tray.show()
