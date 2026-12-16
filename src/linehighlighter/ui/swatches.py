"""A row of round colour buttons for picking the highlight colour in one click."""
from __future__ import annotations

from PySide6.QtCore import QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QAbstractButton, QColorDialog, QHBoxLayout, QWidget

from . import theme

SIZE = 28


class _Swatch(QAbstractButton):
    def __init__(self, color: str | None, name: str, parent=None):
        super().__init__(parent)
        self.color = color                  # None = the "custom colour" button
        self.selected = False
        self.setToolTip(name)
        self.setAccessibleName(f"Highlight colour: {name}")
        self.setCursor(Qt.PointingHandCursor)
        self.setFixedSize(QSize(SIZE + 8, SIZE + 8))

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        c = QRectF(4, 4, SIZE, SIZE)
        if self.selected:                   # outer ring marks the current colour
            p.setPen(QPen(QColor(theme.INK), 2))
            p.setBrush(Qt.NoBrush)
            p.drawEllipse(c.adjusted(-3, -3, 3, 3))
        elif self.underMouse():
            p.setPen(QPen(QColor(theme.SILVER), 1.5))
            p.setBrush(Qt.NoBrush)
            p.drawEllipse(c.adjusted(-3, -3, 3, 3))
        if self.color is None:              # "+" for a custom colour
            p.setPen(QPen(QColor(theme.SILVER), 1.5, Qt.DashLine))
            p.setBrush(Qt.NoBrush)
            p.drawEllipse(c.adjusted(1, 1, -1, -1))
            p.setPen(QPen(QColor(theme.INK), 2))
            m = c.center()
            p.drawLine(int(m.x() - 6), int(m.y()), int(m.x() + 6), int(m.y()))
            p.drawLine(int(m.x()), int(m.y() - 6), int(m.x()), int(m.y() + 6))
        else:
            p.setPen(QPen(QColor(theme.SLATE), 1))
            p.setBrush(QColor(self.color))
            p.drawEllipse(c)
        p.end()

    def enterEvent(self, e):
        self.update()
        super().enterEvent(e)

    def leaveEvent(self, e):
        self.update()
        super().leaveEvent(e)


class ColorSwatches(QWidget):
    picked = Signal(str)                    # "#RRGGBB"

    def __init__(self, presets: dict[str, str], parent=None):
        super().__init__(parent)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(2)
        self.swatches = [_Swatch(hexv, name) for name, hexv in presets.items()]
        self.custom = _Swatch(None, "Custom colour…")
        self.custom_color: str | None = None
        for sw in self.swatches:
            sw.clicked.connect(lambda _=False, sw=sw: self.picked.emit(sw.color))
            lay.addWidget(sw)
        self.custom.clicked.connect(self._pick_custom)
        lay.addWidget(self.custom)
        lay.addStretch(1)

    def _pick_custom(self):
        start = QColor(self.custom_color or theme.SILVER)
        col = QColorDialog.getColor(start, self.window(), "Highlight colour")
        if col.isValid():
            self.picked.emit(col.name().upper())

    def set_current(self, color: str):
        color = color.upper()
        match = False
        for sw in self.swatches:
            sw.selected = sw.color.upper() == color
            match |= sw.selected
            sw.update()
        # a custom colour shows inside the "+" circle's ring
        self.custom.selected = not match
        self.custom.color = None if match else color
        self.custom_color = None if match else color
        self.custom.update()
