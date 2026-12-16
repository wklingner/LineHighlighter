"""End-to-end check on a real X display (run under xvfb-run).

A real window shows a tall page of text inside a scroll area. The app's
real screen capture (mss), change/scroll detection, text detection,
reading estimator and overlay geometry run unmodified; only the camera is
replaced by a scripted reader whose gaze follows the text on screen.
Checks: right line highlighted, follows line changes, follows a scroll.
Exit code 0 = pass.
"""
from __future__ import annotations

import os
import random
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "src"), str(ROOT / "tests")]
os.environ["LINEHIGHLIGHTER_HOME"] = tempfile.mkdtemp()

from PySide6.QtCore import Qt, QTimer  # noqa: E402
from PySide6.QtGui import QImage, QPixmap  # noqa: E402
from PySide6.QtWidgets import QApplication, QLabel, QScrollArea  # noqa: E402

from linehighlighter.controller import Controller  # noqa: E402
from linehighlighter.core.gaze_filter import GazeSample  # noqa: E402
from linehighlighter.settings import Settings  # noqa: E402
from linehighlighter.tracking.base import EngineStatus, GazeEngine  # noqa: E402
from textimg import render_page  # noqa: E402

from linehighlighter.app import _drop_opencv_qt_plugins  # noqa: E402

_drop_opencv_qt_plugins()
app = QApplication(sys.argv[:1])
geo = app.primaryScreen().geometry()
W, H = geo.width(), geo.height()
img, truth, _ = render_page(width=W - 20, height=H * 2, size=18, paragraphs=6, lines_per_para=5,
                            line_spacing=1.8, margin=50, seed=3)
truth = sorted(truth, key=lambda b: b[1])
rgb = img[:, :, ::-1].copy()
qimg = QImage(rgb.data, rgb.shape[1], rgb.shape[0], rgb.strides[0], QImage.Format_RGB888)
label = QLabel()
label.setPixmap(QPixmap.fromImage(qimg))
area = QScrollArea()
area.setWidget(label)
area.setFrameShape(QScrollArea.NoFrame)
area.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
area.setGeometry(geo)
area.showFullScreen()

state = {"line": 2, "x": None, "t0": time.monotonic()}
rnd = random.Random(0)


def screen_y(i):
    x0, y0, x1, y1 = truth[i]
    return (y0 + y1) / 2 - area.verticalScrollBar().value()


class ScriptedReader(GazeEngine):
    def __init__(self):
        super().__init__()
        self.timer = QTimer()
        self.timer.setInterval(33)
        self.timer.timeout.connect(self.tick)

    def start(self):
        self.signals.status.emit(EngineStatus.READY, "")
        self.timer.start()

    def stop(self):
        self.timer.stop()

    def tick(self):
        i = state["line"]
        x0, _, x1, _ = truth[i]
        if state["x"] is None:
            state["x"] = x0 + 15
        state["x"] += 14
        if state["x"] > x1 - 10:                      # return sweep to the next line
            state["line"] = i = i + 1
            state["x"] = truth[i][0] + 15
        self.signals.sample.emit(GazeSample(time.monotonic(), state["x"] + rnd.gauss(0, 15),
                                            screen_y(i) + rnd.gauss(0, 15)))


c = Controller(Settings(source="mouse", overlay_visible=False, scan_ms=150),
               settings_file=os.path.join(os.environ["LINEHIGHLIGHTER_HOME"], "s.json"),
               engine_factory=lambda s: ScriptedReader())
results = []


def check(tag):
    r = c.overlay.target
    want = screen_y(state["line"])
    ok = r is not None and abs(r.center().y() - want) < 8
    results.append(ok)
    print(f"{tag:28} line={state['line']:2} want_y={want:6.1f} got={None if r is None else round(r.center().y(), 1)} "
          f"state={c.status.state.value} lines_on_screen={c.status.lines_on_screen} "
          f"{'OK' if ok else 'FAIL'}", flush=True)


def scroll():
    sb = area.verticalScrollBar()
    sb.setValue(sb.value() + 140)
    print(f"scrolled by 140 px (now {sb.value()})", flush=True)


QTimer.singleShot(500, c.start)
QTimer.singleShot(3500, lambda: check("reading"))
QTimer.singleShot(7000, lambda: check("after line changes"))
QTimer.singleShot(7200, scroll)
QTimer.singleShot(8200, lambda: check("after scroll"))
QTimer.singleShot(11000, lambda: check("reading after scroll"))
QTimer.singleShot(11200, app.quit)
app.exec()
c.shutdown()
print("PASS" if results and all(results) else "FAIL")
sys.exit(0 if results and all(results) else 1)
