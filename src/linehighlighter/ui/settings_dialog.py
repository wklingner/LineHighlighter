"""Settings, in four plain-language tabs. Changes apply immediately."""
from __future__ import annotations

import subprocess
import sys

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (QCheckBox, QColorDialog, QComboBox, QFormLayout, QHBoxLayout, QLabel,
                               QPushButton, QSlider, QTabWidget, QVBoxLayout, QWidget)

from .. import paths
from ..settings import COLORS
from . import theme


class SettingsDialog(QWidget):
    def __init__(self, controller, parent=None):
        super().__init__(parent, Qt.Window)
        self.c = controller
        self.setWindowTitle("Settings – Line Highlighter")
        self.setWindowIcon(theme.app_icon())
        self.setStyleSheet(theme.STYLE)
        self.setMinimumWidth(500)
        self._widgets = []
        root = QVBoxLayout(self)
        tabs = QTabWidget()
        tabs.addTab(self._highlight_tab(), "Highlight")
        tabs.addTab(self._reading_tab(), "Reading")
        tabs.addTab(self._tracker_tab(), "Eye tracker")
        tabs.addTab(self._general_tab(), "General")
        root.addWidget(tabs)
        row = QHBoxLayout()
        reset = QPushButton("Restore defaults")
        reset.clicked.connect(self._reset)
        close = QPushButton("Done")
        close.clicked.connect(self.close)
        row.addWidget(reset)
        row.addStretch(1)
        row.addWidget(close)
        root.addLayout(row)
        self.refresh()

    # ------------------------------------------------------------ builders
    def _form(self):
        w = QWidget()
        f = QFormLayout(w)
        f.setLabelAlignment(Qt.AlignLeft)
        f.setVerticalSpacing(12)
        f.setContentsMargins(16, 16, 16, 16)
        return w, f

    def _combo(self, form, label, items, field, help_text=None):
        cb = QComboBox()
        for text, value in items:
            cb.addItem(text, value)
        cb.currentIndexChanged.connect(lambda _i: self.c.update(**{field: cb.currentData()}))
        cb.kind, cb.field = "combo", field
        form.addRow(label, cb)
        self._help(form, help_text)
        self._widgets.append(cb)
        return cb

    def _slider(self, form, label, lo, hi, field, scale=1.0, left="", right="", help_text=None):
        box = QWidget()
        h = QHBoxLayout(box)
        h.setContentsMargins(0, 0, 0, 0)
        sl = QSlider(Qt.Horizontal)
        sl.setRange(lo, hi)
        sl.setAccessibleName(label)
        sl.valueChanged.connect(lambda v: self.c.update(**{field: v / scale}))
        if left:
            lab = QLabel(left)
            lab.setObjectName("tiny")
            h.addWidget(lab)
        h.addWidget(sl, 1)
        if right:
            lab = QLabel(right)
            lab.setObjectName("tiny")
            h.addWidget(lab)
        sl.kind, sl.field, sl.scale = "slider", field, scale
        form.addRow(label, box)
        self._help(form, help_text)
        self._widgets.append(sl)
        return sl

    def _check(self, form, text, field, help_text=None):
        cb = QCheckBox(text)
        cb.toggled.connect(lambda v: self.c.update(**{field: v}))
        cb.kind, cb.field = "check", field
        form.addRow(cb)
        self._help(form, help_text)
        self._widgets.append(cb)
        return cb

    @staticmethod
    def _help(form, text):
        if text:
            lab = QLabel(text)
            lab.setObjectName("muted")
            lab.setWordWrap(True)
            form.addRow(lab)

    # ------------------------------------------------------------ tabs
    def _highlight_tab(self):
        w, f = self._form()
        self._combo(f, "Style", [("Soft band over the line", "band"), ("Dim everything else", "focus"),
                                 ("Underline", "underline")], "style")
        self._combo(f, "Covers", [("The whole line", "line"), ("Just around where you're looking", "near")], "span")
        row = QWidget()
        h = QHBoxLayout(row)
        h.setContentsMargins(0, 0, 0, 0)
        self.color_combo = QComboBox()
        for name, hexv in COLORS.items():
            self.color_combo.addItem(name, hexv)
        self.color_combo.addItem("Custom…", "custom")
        self.color_combo.currentIndexChanged.connect(self._color_changed)
        h.addWidget(self.color_combo, 1)
        f.addRow("Colour", row)
        self._slider(f, "Strength", 5, 90, "opacity", 100, "faint", "strong")
        self._slider(f, "Padding", 0, 20, "padding", 1, "tight", "roomy")
        self._slider(f, "Corners", 0, 20, "radius", 1, "square", "round")
        self._slider(f, "Movement", 0, 400, "anim_ms", 1, "instant", "gentle",
                     "How smoothly the highlight glides to the next line.")
        self._check(f, "Fade the highlight when the app is unsure", "fade_when_unsure")
        return w

    def _reading_tab(self):
        w, f = self._form()
        self._slider(f, "Line changes", 0, 100, "sensitivity", 100, "steady", "quick",
                     "Steady waits for clear evidence before moving the highlight. Quick follows sooner "
                     "but may jump more often.")
        self._slider(f, "Smoothing", 0, 100, "smoothing", 100, "light", "strong",
                     "How much eye jitter is smoothed out.")
        self._slider(f, "Looking away", 0, 100, "glance_sensitivity", 100, "relaxed", "quick",
                     "How soon a glance off the text counts as looking away. Your place is always kept.")
        self._check(f, "Correct small calibration drift while I read", "drift_correction",
                    "Slowly adjusts for the tracker being a little too high or low.")
        return w

    def _tracker_tab(self):
        w, f = self._form()
        self._combo(f, "Follow", [("My eyes (webcam)", "eyetrax"), ("Mouse pointer (not eye tracking)", "mouse")],
                    "source", "Mouse mode lets you try the app without a camera.")
        self._combo(f, "Camera", [(f"Camera {i + 1}", i) for i in range(4)], "camera_index")
        screens = [("Main display", "")] + [(s.name(), s.name()) for s in self.c.app.screens()]
        self._combo(f, "Display I read on", screens, "display",
                    "Each display has its own calibration.")
        cal = QPushButton("Calibrate now")
        cal.clicked.connect(lambda: (self.close(), self.parent() and self.parent().calibrate.emit()))
        f.addRow(cal)
        self._check(f, "Show diagnostics: where EyeTrax thinks I'm looking", "show_gaze_dot",
                    "Red dots = EyeTrax's raw guesses, blue ring = smoothed gaze, white diamond = the "
                    "position the line reader uses, plus a panel with which line it picked and how sure "
                    "it is. If the dots sit on the right line but the highlight doesn't follow, the line "
                    "reader is the problem; if the dots are on the wrong line, recalibrate.")
        return w

    def _general_tab(self):
        w, f = self._form()
        self._slider(f, "Screen checks", 100, 1000, "scan_ms", 1, "often", "rarely",
                     "How often the screen is checked for new text. Less often uses less battery; "
                     "unchanged screens are never re-analysed.")
        self._check(f, "Start tracking when the app opens", "start_on_launch")
        self._check(f, "Open in the background (menu bar / tray only)", "start_minimized")
        if sys.platform == "darwin":
            self._check(f, "Show in the Dock", "show_in_dock",
                        "Leave this off to see the highlight over full-screen apps: macOS only lets "
                        "menu-bar apps (no Dock icon) appear there. Use the menu-bar icon to open this window.")
        logs = QPushButton("Open diagnostics folder")
        logs.clicked.connect(self._open_logs)
        f.addRow(logs)
        return w

    # ------------------------------------------------------------ state
    def refresh(self):
        s = self.c.settings
        for wdg in self._widgets + [self.color_combo]:
            wdg.blockSignals(True)
        for wdg in self._widgets:
            v = getattr(s, wdg.field)
            if wdg.kind == "combo":
                wdg.setCurrentIndex(max(0, wdg.findData(v)))
            elif wdg.kind == "slider":
                wdg.setValue(int(round(v * wdg.scale)))
            else:
                wdg.setChecked(bool(v))
        i = self.color_combo.findData(s.color)
        if i < 0:
            self.color_combo.insertItem(self.color_combo.count() - 1, s.color, s.color)
            i = self.color_combo.findData(s.color)
        self.color_combo.setCurrentIndex(i)
        for wdg in self._widgets + [self.color_combo]:
            wdg.blockSignals(False)

    def _color_changed(self, _):
        v = self.color_combo.currentData()
        if v == "custom":
            col = QColorDialog.getColor(QColor(self.c.settings.color), self, "Highlight colour")
            if col.isValid():
                self.c.update(color=col.name())
            self.refresh()
            return
        self.c.update(color=v)

    def _reset(self):
        self.c.reset_settings()
        self.refresh()

    @staticmethod
    def _open_logs():
        d = paths.log_dir()
        d.mkdir(parents=True, exist_ok=True)
        if sys.platform == "darwin":
            subprocess.Popen(["open", str(d)])
        elif sys.platform.startswith("win"):
            subprocess.Popen(["explorer", str(d)])
        else:
            subprocess.Popen(["xdg-open", str(d)])
