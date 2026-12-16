"""Integration tests: controller + engines + calibration + overlay (Qt offscreen)."""
import os
import random
import time

import numpy as np
import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QTimer  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from linehighlighter.core.gaze_filter import GazeSample  # noqa: E402
from linehighlighter.core.states import ReadingState as S  # noqa: E402
from linehighlighter.settings import Settings  # noqa: E402
from linehighlighter.tracking.base import EngineStatus, GazeEngine  # noqa: E402
from textimg import render_page  # noqa: E402


@pytest.fixture(scope="module")
def app():
    a = QApplication.instance() or QApplication([])
    yield a


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("LINEHIGHLIGHTER_HOME", str(tmp_path))


def pump(app, seconds):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        app.processEvents()
        time.sleep(0.005)


class ScriptEngine(GazeEngine):
    """Emits gaze from a python generator at 30 Hz (stands in for a camera)."""
    name = "script"

    def __init__(self, points):
        super().__init__()
        self.points = iter(points)
        self.timer = QTimer()
        self.timer.setInterval(33)
        self.timer.timeout.connect(self._tick)

    def start(self):
        self.signals.status.emit(EngineStatus.READY, "")
        self.timer.start()

    def stop(self):
        self.timer.stop()

    def _tick(self):
        p = next(self.points, None)
        if p is None:
            return
        if p == "lost":
            self.signals.status.emit(EngineStatus.NO_FACE, "no face")
            return
        self.signals.sample.emit(GazeSample(time.monotonic(), *p))


def make_controller(app, points, **settings):
    from linehighlighter.controller import Controller
    g = app.primaryScreen().geometry()
    img, truth, _ = render_page(width=g.width(), height=g.height(), size=18, paragraphs=2, lines_per_para=5,
                                line_spacing=2.0, margin=40)
    truth = sorted(truth, key=lambda b: b[1])
    s = Settings(source="mouse", **settings)
    c = Controller(s, settings_file=os.path.join(os.environ["LINEHIGHLIGHTER_HOME"], "s.json"),
                   grab_factory=lambda geo, dpr: (lambda: img),
                   engine_factory=lambda st: ScriptEngine(points))
    return c, truth, g


def reading_points(truth, lines, g, noise=12, seed=0):
    rnd = random.Random(seed)
    for i in lines:
        x0, y0, x1, y1 = truth[i]
        cy = (y0 + y1) / 2
        for x in np.linspace(x0 + 10, x1 - 10, 50):
            yield (g.x() + x + rnd.gauss(0, noise), g.y() + cy + rnd.gauss(0, noise))


def test_controller_follows_reading_and_draws_on_the_right_line(app):
    pts = []
    c, truth, g = make_controller(app, pts)
    pts.extend(reading_points(truth, [2, 3, 4], g))
    c.engine_factory_points = pts
    c.start()
    pump(app, 1.0)
    pump(app, 3.4)                     # script lasts 5 s; stay inside line 4
    st = c.status
    assert st.running and st.lines_on_screen == len(truth)
    x0, y0, x1, y1 = truth[4]
    r = c.overlay.target
    assert r is not None
    assert abs(r.center().y() - (y0 + y1) / 2) < 6, (r, truth[4])
    assert abs(r.left() - x0) < 8 and abs(r.right() - x1) < 12
    assert st.state in (S.READING, S.LINE_TRANSITION, S.PAUSED)
    c.stop()
    assert c.status.state == S.IDLE and c.overlay.target is None
    c.shutdown()


def test_face_lost_keeps_line_and_dims(app):
    pts = []
    c, truth, g = make_controller(app, pts)
    pts.extend(reading_points(truth, [1], g))
    pts.extend(["lost"] + [None] * 0)
    c.start()
    pump(app, 2.5)
    before = c.overlay.target
    pump(app, 1.5)                     # no samples: tracking lost
    assert c.status.state == S.TRACKING_LOST
    assert c.overlay.target == before and c.overlay.strength < 0.6
    c.shutdown()


def test_overlay_toggle_and_settings_persist(app, tmp_path):
    c, truth, g = make_controller(app, [])
    c.start()
    c.set_overlay_visible(False)
    assert not c.overlay.isVisible()
    c.set_overlay_visible(True)
    assert c.overlay.isVisible()
    c.update(opacity=0.6, style="focus", sensitivity=0.9, color="#123456")
    s = Settings.load(c.settings_file)
    assert s.opacity == 0.6 and s.style == "focus" and s.color == "#123456"
    assert c.estimator.p.sensitivity == 0.9 and c.overlay.style_name == "focus"
    c.reset_settings()
    assert Settings.load(c.settings_file).opacity == Settings().opacity
    c.shutdown()


def test_span_near_highlights_part_of_line(app):
    pts = []
    c, truth, g = make_controller(app, pts, span="near")
    pts.extend(reading_points(truth, [3], g))
    c.start()
    pump(app, 2.2)
    r = c.overlay.target
    x0, _, x1, _ = truth[3]
    assert r is not None and r.width() < 0.8 * (x1 - x0)
    c.shutdown()


def test_settings_validation():
    s = Settings.from_dict({"opacity": 5, "style": "nope", "color": "red", "scan_ms": "10",
                            "overlay_visible": 0, "unknown": 1})
    assert s.opacity == 0.9 and s.style == "band" and s.color == "#8C9A9E" and s.scan_ms == 100
    assert s.overlay_visible is False


# --------------------------------------------------------------- calibration
class FakeFeatureEngine(GazeEngine):
    """Pretends to be EyeTrax during calibration: features are a noisy linear
    function of where the (simulated) user is looking."""
    supports_calibration = True

    def __init__(self, window_ref, noise=0.002, face=True):
        super().__init__()
        self.win = window_ref
        self.noise, self.face = noise, face
        self.rnd = np.random.default_rng(0)
        self.timer = QTimer()
        self.timer.setInterval(33)
        self.timer.timeout.connect(self._tick)
        self.timer.start()

    def _tick(self):
        w = self.win()
        if w is None:
            return
        if not self.face:
            self.signals.features.emit(time.monotonic(), None, False)
            return
        if w.phase == "points" and 0 <= w.idx < len(w.points):
            tx, ty = w.points[w.idx].target
        else:
            tx, ty = 400.0, 300.0
        base = np.array([tx / 1000, ty / 1000, (tx * ty) / 1e6, 0.0, 0.0, 0.0])
        self.signals.features.emit(time.monotonic(), base + self.rnd.normal(0, self.noise, 6), False)


class LinearModel:
    def __init__(self):
        from sklearn.linear_model import Ridge
        self.m = Ridge(alpha=1e-6)

    def train(self, X, y):
        self.m.fit(X, y)

    def predict(self, X):
        return self.m.predict(X)


def _linear_model():
    return LinearModel()


def run_calibration(app, noise, face=True, start=True):
    from linehighlighter.ui import calibration_window as cw
    cw.ARRIVE_S, cw.COLLECT_S = 0.15, 0.3
    holder = {}
    eng = FakeFeatureEngine(lambda: holder.get("w"), noise, face)
    w = cw.CalibrationWindow(eng, app.primaryScreen(), model_factory=_linear_model)
    holder["w"] = w
    w.show()
    pump(app, 0.4)
    if start:
        assert w.start_btn.isEnabled() == face
        if face:
            w._begin_points()
            pump(app, len(w.points) * 0.5 + 1.0)
    return w


def test_calibration_good(app):
    w = run_calibration(app, noise=0.0005)
    assert w.phase == "result"
    btns = [b.text() for b in w.panel.findChildren(type(w.start_btn))]
    assert "Use this calibration" in btns
    got = []
    w.finished.connect(got.append)
    w._finish(None)
    assert got == [None]


def test_calibration_fit_quality_and_persistence(tmp_path):
    from linehighlighter.tracking.calibration import Calibration, PointSamples, fit, target_points
    rnd = np.random.default_rng(1)
    train, val = target_points((0, 0, 1440, 900))

    def pts(targets, noise):
        out = []
        for t in targets:
            p = PointSamples(t)
            for k in range(30):
                p.feats.append(np.array([t[0] / 1000, t[1] / 1000, 0, 0.1, 0.0, 0.0]) + rnd.normal(0, noise, 6))
                p.times.append(k / 30)
            out.append(p)
        return out
    good = fit(pts(train, 0.001), pts(val, 0.001), "Main", (0, 0, 1440, 900), model_factory=_linear_model)
    bad = fit(pts(train, 0.6), pts(val, 0.6), "Main", (0, 0, 1440, 900), model_factory=_linear_model)
    assert good.error_px < 20 and good.grade[0] == "Excellent"
    assert bad.error_px > good.error_px * 5 and bad.grade[0] in ("Fair", "Poor")
    assert 0.9 < good.pose_quality(good.feat_mean) <= 1.0
    good.save(tmp_path / "c.pkl")
    again = Calibration.load(tmp_path / "c.pkl")
    assert again is not None and again.predict(good.feat_mean)[0] == pytest.approx(good.predict(good.feat_mean)[0])
    assert Calibration.load(tmp_path / "missing.pkl") is None


def test_calibration_rejects_when_eyes_never_seen():
    from linehighlighter.tracking.calibration import PointSamples, fit, target_points
    train, val = target_points((0, 0, 100, 100))
    with pytest.raises(ValueError):
        fit([PointSamples(t) for t in train], [PointSamples(t) for t in val], "x", (0, 0, 100, 100),
            model_factory=_linear_model)


def test_calibration_waits_for_face(app):
    w = run_calibration(app, noise=0.001, face=False)
    assert not w.start_btn.isEnabled()
    w._finish(None)


# --------------------------------------------------------------- EyeTrax engine
class FakeCap:
    def __init__(self, frames):
        self.frames = frames
        self.released = False

    def isOpened(self):
        return True

    def read(self):
        time.sleep(0.01)
        return (True, next(self.frames, np.full((48, 64, 3), 128, np.uint8)))

    def release(self):
        self.released = True


class FakeEstimator:
    """Mirrors the verified EyeTrax API: extract_features(frame) -> (features|None, blink)."""
    def __init__(self, face_after=0):
        self.n, self.face_after = 0, face_after

    def extract_features(self, frame):
        self.n += 1
        if self.n < self.face_after:
            return None, False
        return np.array([0.5, 0.5, 0.0, 0.0, 0.0, 0.0]), False


class FixedCal:
    def predict(self, f):
        return 640.0, 400.0

    def pose_quality(self, f):
        return 0.9


def _engine(frames=None, cal=None, est=None, opened=True):
    from linehighlighter.tracking.eyetrax_engine import EyeTraxEngine
    cap = FakeCap(iter(frames or []))
    if not opened:
        cap.isOpened = lambda: False
    e = EyeTraxEngine(0, cal, estimator_factory=lambda: est or FakeEstimator(), capture_factory=lambda: cap)
    e.OPEN_TIMEOUT = 0
    got = {"samples": [], "status": []}
    e.signals.sample.connect(got["samples"].append)
    e.signals.status.connect(lambda s, m: got["status"].append(s))
    return e, got, cap


def test_eyetrax_engine_emits_gaze_with_quality(app):
    e, got, cap = _engine(cal=FixedCal())
    e.start()
    pump(app, 0.6)
    e.stop()
    assert got["samples"] and got["samples"][0].x == 640 and got["samples"][0].quality == 0.9
    assert EngineStatus.READY in got["status"] and cap.released


def test_eyetrax_engine_needs_calibration_and_reports_no_face(app):
    e, got, _ = _engine(cal=None, est=FakeEstimator(face_after=10 ** 9))
    e.FACE_LOST_AFTER = 0.2
    e.start()
    pump(app, 0.6)
    e.stop()
    assert EngineStatus.NO_FACE in got["status"] and not got["samples"]
    e, got, _ = _engine(cal=None)
    e.start()
    pump(app, 0.4)
    e.stop()
    assert EngineStatus.NEEDS_CALIBRATION in got["status"]


def test_eyetrax_engine_camera_problems(app):
    e, got, _ = _engine(opened=False)
    e.start()
    pump(app, 0.3)
    e.stop()
    assert EngineStatus.CAMERA_ERROR in got["status"]
    black = [np.zeros((48, 64, 3), np.uint8)] * 100           # macOS: permission denied
    e, got, _ = _engine(frames=black, cal=FixedCal())
    e.start()
    pump(app, 2.0)
    e.stop()
    assert EngineStatus.CAMERA_ERROR in got["status"]


def test_eyetrax_engine_model_load_failure(app):
    from linehighlighter.tracking.eyetrax_engine import EyeTraxEngine

    def boom():
        raise RuntimeError("Failed to download the MediaPipe FaceLandmarker model.")
    e = EyeTraxEngine(0, None, estimator_factory=boom, capture_factory=lambda: FakeCap(iter([])))
    got = []
    e.signals.status.connect(lambda s, m: got.append((s, m)))
    e.start()
    pump(app, 0.3)
    e.stop()
    assert got[-2][0] == EngineStatus.ERROR and "internet" in got[-2][1]


def test_real_eyetrax_api_matches_what_we_use():
    """Guard against EyeTrax API drift (no camera or model download needed)."""
    import inspect

    from eyetrax.gaze import GazeEstimator
    from eyetrax.models import create_model
    assert "face_landmarker_model" in inspect.signature(GazeEstimator.__init__).parameters
    for name in ("extract_features", "train", "predict", "close"):
        assert callable(getattr(GazeEstimator, name))
    m = create_model("ridge")
    X = np.random.default_rng(0).normal(size=(40, 6))
    m.train(X, X[:, :2] * 100)
    assert m.predict(X[:2]).shape == (2, 2)


def test_mouse_mode_follows_pointer_quickly(app):
    """Mouse mode uses the precise profile: a move to another line shows within ~0.3 s."""
    pts = []
    c, truth, g = make_controller(app, pts)
    cy = lambda i: g.y() + (truth[i][1] + truth[i][3]) / 2  # noqa: E731
    pts.extend([(g.x() + truth[2][0] + 40 + k, cy(2)) for k in range(45)])     # 1.5 s on line 2
    pts.extend([(g.x() + truth[3][0] + 200, cy(3))] * 60)                      # then rest on line 3
    c.start()
    pump(app, 1.2)                         # still on line 2
    r = c.overlay.target
    assert r is not None and abs(r.center().y() - (cy(2) - g.y())) < 6
    pump(app, 0.7)                         # pointer moved at ~1.5 s; allow ~0.4 s
    r = c.overlay.target
    assert abs(r.center().y() - (cy(3) - g.y())) < 6
    c.shutdown()


def test_dashboard_tiles(app):
    from linehighlighter.ui.dashboard import Dashboard
    c, truth, g = make_controller(app, [])
    c.update(source="eyetrax")
    d = Dashboard(c)
    # colour tile opens a menu of circles; clicking one sets and saves the colour
    d.color_tile.click()
    from linehighlighter.ui.swatches import ColorSwatches
    sw = d._color_menu.findChild(ColorSwatches)
    sw.swatches[1].click()
    assert c.settings.color.upper() == sw.swatches[1].color.upper()
    assert Settings.load(c.settings_file).color.upper() == c.settings.color.upper()
    assert d.color_tile.color.name().upper() == c.settings.color.upper()
    # mode switch
    d.mode_mouse.click()
    assert c.settings.source == "mouse" and d.mode_mouse.isChecked() and not d.mode_eyes.isChecked()
    assert not d.cam_tile.isEnabled()
    d.mode_eyes.click()
    assert c.settings.source == "eyetrax" and d.cam_tile.isEnabled()
    # camera menu
    d.cam_tile.click()
    d._camera_menu.actions()[1].trigger()
    assert c.settings.camera_index == 1 and "Camera 2" in d.cam_tile.main.text()
    # show / hide tile
    d.show_tile.click()
    assert not c.settings.overlay_visible and d.show_tile.main.text() == "Hidden"
    d.show_tile.click()
    assert c.settings.overlay_visible
    # start / stop
    d.start_btn.click()
    assert c.status.running and d.start_btn.text().endswith("Stop")
    d.start_btn.click()
    assert not c.status.running
    c.shutdown()


def test_menu_bar_dropdown(app):
    from linehighlighter.ui.dashboard import Dashboard
    from linehighlighter.ui.tray import Tray
    c, truth, g = make_controller(app, [])
    d = Dashboard(c)
    t = Tray(c, d)
    t.run.trigger()
    assert c.status.running and t.run.text() == "Stop" and t.status.text().startswith("●")
    t.show_hl.trigger()
    assert not c.settings.overlay_visible
    t.show_hl.trigger()
    assert c.settings.overlay_visible
    amber = t.colour_actions["#FFDC00"]
    amber.trigger()
    assert c.settings.color.upper() == "#FFDC00" and amber.isChecked()
    assert d.color_tile.color.name().upper() == "#FFDC00"          # window stays in sync
    c.update(color="#123456")
    assert t.custom.isChecked()
    t.follow_mouse.trigger()
    assert c.settings.source == "mouse" and not t.calib.isEnabled()
    t.follow_eyes.trigger()
    assert c.settings.source == "eyetrax" and t.calib.isEnabled()
    t.run.trigger()
    assert not c.status.running and t.run.text() == "Start reading"
    t.tray.hide()
    c.shutdown()


def test_old_macos_mediapipe_error_is_explained():
    from linehighlighter.tracking.eyetrax_engine import OLD_MACOS, explain_engine_error
    err = OSError("dlopen(/x/.venv/lib/python3.12/site-packages/mediapipe/tasks/c/libmediapipe.dylib, 0x0006): "
                  "Symbol not found: (_objc_claimAutoreleasedReturnValue)")
    assert explain_engine_error(err) == OLD_MACOS and "mediapipe==0.10.15" in OLD_MACOS
    assert "internet" in explain_engine_error(RuntimeError("Failed to download the model: urlopen error"))
    assert explain_engine_error(ValueError("boom")).endswith("boom")


def test_tracking_diagnostics_overlay(app):
    pts = []
    c, truth, g = make_controller(app, pts, show_gaze_dot=True)
    pts.extend(reading_points(truth, [2, 3], g, noise=20))
    c.start()
    pump(app, 2.5)
    o = c.overlay
    assert o.dot is not None and o.evidence is not None and len(o.raw) > 5
    assert o.hud and any("Line reader: line" in h for h in o.hud)
    c.update(show_gaze_dot=False)
    pump(app, 0.2)
    assert o.dot is None and not o.hud
    c.shutdown()


def test_macos_helpers_are_safe_elsewhere(app):
    """The Objective-C plumbing must be a harmless no-op on Windows/Linux."""
    import sys

    from linehighlighter.ui import macos
    from linehighlighter.ui.overlay import Overlay
    o = Overlay(app.primaryScreen().geometry())
    o.show()
    if sys.platform != "darwin":
        assert macos.pin_overlay(o) is False and macos.overlay_state(o) is None
        assert macos.set_menu_bar_app(True) is False and macos.activation_policy() is None
        macos.activate_app()
        o._watch()                              # no crash, no state
        assert o.mac_state is None
    o.close()
