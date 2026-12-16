"""Transparent, always-on-top, click-through window that paints the highlight."""
from __future__ import annotations

from PySide6.QtCore import QEasingCurve, QRectF, Qt, QVariantAnimation
from PySide6.QtGui import QColor, QPainter, QPainterPath
from PySide6.QtWidgets import QWidget

from .lines import Line

RADIUS = 4


class Overlay(QWidget):
    def __init__(self, geometry):
        super().__init__()
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool
                            | Qt.WindowTransparentForInput | Qt.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WA_MacAlwaysShowToolWindow)    # stay visible when app is inactive
        self.setGeometry(geometry)
        self.opacity, self.thickness, self.mode, self.color = 0.35, 4.0, "line", QColor("#8C9A9E")
        self.target: QRectF | None = None        # band in points, where it should be
        self._rect: QRectF | None = None         # band as currently drawn
        self._anim = QVariantAnimation(self)
        self._anim.setDuration(110)              # short, non-distracting glide
        self._anim.setEasingCurve(QEasingCurve.OutCubic)
        self._anim.valueChanged.connect(self._on_anim)

    def set_style(self, opacity, thickness, mode, color):
        self.opacity, self.thickness, self.mode = opacity, thickness, mode
        self.color = QColor(color)
        self.update()

    def set_line(self, line: Line | None, dpr: float):
        if line is None:
            self._anim.stop()
            self.target = self._rect = None
            self.update()
            return
        rect = QRectF(line.x0 / dpr, line.y0 / dpr, (line.x1 - line.x0) / dpr, (line.y1 - line.y0) / dpr)
        if rect == self.target:
            return
        self.target = rect
        self._anim.stop()
        if self._rect is None:
            self._rect = rect
            self.update()
        else:
            self._anim.setStartValue(self._rect)
            self._anim.setEndValue(rect)
            self._anim.start()

    def _on_anim(self, value):
        self._rect = value
        self.update()

    def paintEvent(self, _):
        if self._rect is None:
            return
        pad = self.thickness
        band = self._rect.adjusted(-pad, -pad, pad, pad)
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        c = QColor(self.color)
        c.setAlphaF(self.opacity)
        if self.mode == "underline":
            p.setBrush(c)
            p.drawRoundedRect(QRectF(band.left(), band.bottom() - 2, band.width(), 2), 1, 1)
        elif self.mode == "focus":
            dim = QColor(17, 23, 27)
            dim.setAlphaF(self.opacity)
            path = QPainterPath()
            path.addRect(QRectF(self.rect()))
            hole = QPainterPath()
            hole.addRoundedRect(band, RADIUS, RADIUS)
            p.setBrush(dim)
            p.drawPath(path.subtracted(hole))
        else:
            p.setBrush(c)
            p.drawRoundedRect(band, RADIUS, RADIUS)
