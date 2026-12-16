"""Tests for the pure reading engine: filter, layout, change detection, estimator."""
import math
import statistics

import numpy as np
import pytest

from linehighlighter.core.change import ChangeDetector
from linehighlighter.core.gaze_filter import GazeFilter, GazeSample
from linehighlighter.core.geometry import Box, Layout, TextLine
from linehighlighter.core.layout import detect_layout
from linehighlighter.core.reading import ReadingEstimator, ReadingParams
from linehighlighter.core.simulator import Document, Noise, Reader, run_scenario
from linehighlighter.core.states import ReadingState as S
from textimg import render_page

SEEDS = range(4)


# ----------------------------------------------------------------- gaze filter
def test_filter_ignores_invalid_samples():
    f = GazeFilter()
    assert f.push(None) == []
    assert f.push(GazeSample(0.0, float("nan"), 10)) == []
    assert f.push(GazeSample(0.0, 10, 10, blink=True)) == []
    assert len(f.push(GazeSample(0.0, 10, 10))) == 1


def test_single_spike_is_rejected():
    f = GazeFilter(prior_sigma=10)
    t = 0.0
    for _ in range(30):
        t += 1 / 30
        f.push(GazeSample(t, 500, 300))
    out = f.push(GazeSample(t + 0.033, 1200, 50))          # one wild sample
    assert out == []
    out = f.push(GazeSample(t + 0.066, 502, 301))
    assert out and abs(out[-1].x - 500) < 10 and out[-1].jump is None
    assert f.spikes == 1


def test_real_saccade_is_confirmed_as_jump():
    f = GazeFilter(prior_sigma=10)
    t = 0.0
    for _ in range(30):
        t += 1 / 30
        f.push(GazeSample(t, 900, 300))
    assert f.push(GazeSample(t + 0.033, 150, 330)) == []
    out = f.push(GazeSample(t + 0.066, 152, 332))
    assert out[0].jump is not None and out[0].jump.dx < -600
    assert abs(out[-1].x - 151) < 15                       # filter jumped, no lag


def test_smoothing_reduces_jitter():
    rnd = np.random.default_rng(0)
    f = GazeFilter(smoothing=0.7)
    xs = []
    for i in range(300):
        for g in f.push(GazeSample(i / 30, 400 + rnd.normal(0, 30), 300 + rnd.normal(0, 30))):
            xs.append(g.x)
    assert statistics.pstdev(xs[60:]) < 15                # at least halves white jitter
    assert 20 < f.sigma < 45                               # noise estimate near truth (30)


# ----------------------------------------------------------------- layout
@pytest.mark.parametrize("kw", [
    dict(), dict(size=11), dict(size=30), dict(font="serif"), dict(font="mono"),
    dict(fg=(230, 230, 230), bg=(28, 30, 34)),             # dark mode
    dict(fg=(100, 100, 100), bg=(238, 232, 214)),          # low contrast sepia
    dict(fg=(20, 60, 160), bg=(255, 255, 255)),            # coloured text
    dict(scale=2.0),                                       # Retina capture
    dict(line_spacing=1.2),
])
def test_layout_finds_every_line(kw):
    img, truth, _ = render_page(**kw)
    lay = detect_layout(img, dpr=kw.get("scale", 1.0))
    assert len(lay.lines) == len(truth)
    for (x0, y0, x1, y1), ln in zip(sorted(truth, key=lambda b: b[1]), sorted(lay.lines, key=lambda l: l.y0)):
        tol = 4 * kw.get("scale", 1.0)
        assert abs(ln.cy - (y0 + y1) / 2) < 0.35 * (y1 - y0)
        assert abs(ln.x0 - x0) <= tol and abs(ln.x1 - x1) <= 2 * tol


def test_layout_columns_and_paragraphs():
    img, truth, paras = render_page(columns=2, paragraphs=3, lines_per_para=4)
    lay = detect_layout(img)
    assert len(lay.lines) == len(truth)
    assert len({l.column for l in lay.lines}) == 2
    assert len({l.paragraph for l in lay.lines}) == len(set(paras))
    # reading order: whole first column before the second
    cols = [l.column for l in lay.lines]
    assert cols == sorted(cols)


def test_layout_words_are_found():
    img, truth, _ = render_page(paragraphs=1, lines_per_para=1)
    lay = detect_layout(img)
    assert len(lay.lines) == 1 and len(lay.lines[0].words) >= 5


def test_layout_ignores_blank_and_photo():
    assert detect_layout(np.full((600, 800, 3), 255, np.uint8)).lines == []
    rnd = np.random.default_rng(1)
    noise = cv2_blur(rnd.integers(0, 255, (600, 800, 3), dtype=np.uint8))
    assert len(detect_layout(noise).lines) < 5


def cv2_blur(img):
    import cv2
    return cv2.GaussianBlur(img, (0, 0), 6)


# ----------------------------------------------------------------- change / scroll
def test_change_detector_static_and_scroll():
    img, _, _ = render_page(height=900, paragraphs=4)
    cd = ChangeDetector()
    assert cd.update(img).changed
    assert not cd.update(img.copy()).changed
    scrolled = np.vstack([img[90:], np.full((90, img.shape[1], 3), 250, np.uint8)])
    ch = cd.update(scrolled)
    assert ch.changed and ch.is_scroll and abs(ch.scroll_dy + 90) < 4


def test_change_detector_new_content_is_not_scroll():
    a, _, _ = render_page(seed=1)
    b, _, _ = render_page(seed=2, font="serif", size=20)
    cd = ChangeDetector()
    cd.update(a)
    ch = cd.update(b)
    assert ch.changed and not ch.is_scroll


# ----------------------------------------------------------------- estimator
def _layout(n=10, pitch=30, h=18):
    lines = [TextLine(Box(100, 80 + i * pitch, 1100, 80 + i * pitch + h)) for i in range(n)]
    return Layout(lines, 1280, 800)


def _feed(est, f, pts, t0=0.0, hz=30):
    st = None
    t = t0
    for x, y in pts:
        t += 1 / hz
        for g in f.push(GazeSample(t, x, y)):
            st = est.update(g)
        st = est.tick(t) if st is None else st
    return st, t


def test_locks_onto_line_being_read():
    est, f = ReadingEstimator(), GazeFilter()
    est.set_layout(_layout())
    cy = 80 + 4 * 30 + 9
    st, _ = _feed(est, f, [(200 + i * 10, cy) for i in range(60)])
    assert st.line_index == 4 and st.state in (S.READING, S.LINE_TRANSITION)
    assert st.confidence > 0.5


def test_brief_jump_to_another_line_is_ignored():
    """Reading line 5, gaze briefly reports line 8: highlight must stay."""
    est, f = ReadingEstimator(), GazeFilter()
    est.set_layout(_layout())
    cy5, cy8 = 80 + 5 * 30 + 9, 80 + 8 * 30 + 9
    st, t = _feed(est, f, [(200 + i * 8, cy5) for i in range(60)])
    assert st.line_index == 5
    st, t = _feed(est, f, [(700, cy8)] * 4, t)              # ~130 ms
    st, t = _feed(est, f, [(720 + i * 8, cy5) for i in range(20)], t)
    assert st.line_index == 5


def test_sustained_move_to_another_line_is_followed():
    est, f = ReadingEstimator(), GazeFilter()
    est.set_layout(_layout())
    cy5, cy8 = 80 + 5 * 30 + 9, 80 + 8 * 30 + 9
    st, t = _feed(est, f, [(200 + i * 8, cy5) for i in range(60)])
    st, t = _feed(est, f, [(200 + i * 8, cy8) for i in range(75)], t)
    assert st.line_index == 8


def test_return_sweep_moves_to_next_line_quickly():
    est, f = ReadingEstimator(), GazeFilter()
    est.set_layout(_layout())
    cy = lambda i: 80 + i * 30 + 9  # noqa: E731
    st, t = _feed(est, f, [(150 + i * 15, cy(2)) for i in range(65)])   # read to the end
    assert st.line_index == 2
    st, t = _feed(est, f, [(160, cy(3))] * 3, t)                       # sweep back
    assert st.line_index == 3 and st.state == S.LINE_TRANSITION


def test_looking_away_keeps_place_and_resumes():
    est, f = ReadingEstimator(), GazeFilter()
    est.set_layout(_layout())
    cy = 80 + 3 * 30 + 9
    st, t = _feed(est, f, [(300 + i * 5, cy) for i in range(60)])
    assert st.line_index == 3
    st, t = _feed(est, f, [(1900, 400)] * 60, t)            # off screen for 2 s
    assert st.state == S.GLANCING_AWAY and st.line_index == 3
    st, t = _feed(est, f, [(600 + i * 5, cy) for i in range(30)], t)
    assert st.line_index == 3 and st.state in (S.READING, S.LINE_TRANSITION, S.PAUSED)


def test_tracking_loss_keeps_place():
    est, f = ReadingEstimator(), GazeFilter()
    est.set_layout(_layout())
    cy = 80 + 6 * 30 + 9
    st, t = _feed(est, f, [(300 + i * 5, cy) for i in range(60)])
    st = est.tick(t + 1.0)
    assert st.state == S.TRACKING_LOST and st.line_index == 6
    st, t = _feed(est, f, [(500, cy)] * 20, t + 1.0)
    assert st.line_index == 6 and st.state != S.TRACKING_LOST


def test_pause_detected():
    est, f = ReadingEstimator(), GazeFilter()
    est.set_layout(_layout())
    cy = 80 + 2 * 30 + 9
    st, t = _feed(est, f, [(500, cy)] * 100)
    assert st.state == S.PAUSED and st.line_index == 2


def test_scroll_moves_reading_position_with_text():
    est, f = ReadingEstimator(), GazeFilter()
    lay = _layout(20)
    est.set_layout(lay)
    cy = 80 + 7 * 30 + 9
    st, t = _feed(est, f, [(300 + i * 5, cy) for i in range(60)])
    assert st.line_index == 7
    shifted = Layout([l.shifted(0, -90) for l in lay.lines if l.y0 - 90 >= 0], 1280, 800)
    est.set_layout(shifted, (0, -90), t)
    st = est.status()
    assert st.line.cy == pytest.approx(cy - 90, abs=1) and st.state == S.SCROLLING


def test_unknown_layout_change_reacquires():
    est, f = ReadingEstimator(), GazeFilter()
    est.set_layout(_layout())
    st, t = _feed(est, f, [(300 + i * 5, 80 + 3 * 30 + 9) for i in range(60)])
    other = Layout([TextLine(Box(50, 400 + i * 40, 600, 420 + i * 40)) for i in range(5)], 1280, 800)
    est.set_layout(other, None, t)
    assert est.status().line_index is None
    st, t = _feed(est, f, [(100 + i * 5, 410 + 2 * 40) for i in range(60)], t)
    assert st.line_index == 2


def test_no_text_on_screen():
    est, f = ReadingEstimator(), GazeFilter()
    est.set_layout(Layout([], 1280, 800))
    st, _ = _feed(est, f, [(300, 300)] * 10)
    assert st.line_index is None and st.state == S.TRACKING


# ----------------------------------------------------------------- simulated readers
def _mean(scen, **params):
    ms = [run_scenario(scen(s), ReadingEstimator(ReadingParams(**params)), GazeFilter()) for s in SEEDS]
    return ms, statistics.mean(m.accuracy for m in ms), statistics.mean(m.spurious_switches for m in ms)


def R(seed, noise=None, **doc):
    return Reader(Document(seed=seed, **doc), noise or Noise(), seed=seed)


def test_sim_normal_reading():
    ms, acc, spur = _mean(lambda s: R(s).read_lines(12).events)
    assert acc > 0.72 and spur <= 3.5
    assert statistics.mean(m.mean_latency for m in ms) < 0.6


def test_sim_heavy_outliers():
    _, acc, spur = _mean(lambda s: R(s, Noise(outlier_rate=0.10)).read_lines(12).events)
    assert acc > 0.75 and spur <= 3


def test_sim_low_noise_is_near_perfect():
    _, acc, spur = _mean(lambda s: R(s, Noise(sigma=20, drift_sigma=5)).read_lines(10).events)
    assert acc > 0.95 and spur <= 1


def test_sim_glance_away_never_moves_highlight():
    ms, acc, _ = _mean(lambda s: R(s).read_lines(4).glance_away(2.0).read_lines(4).events)
    assert all(m.held_when_away for m in ms) and acc > 0.65


def test_sim_scroll_and_paragraph_jump():
    _, acc1, _ = _mean(lambda s: R(s).read_lines(5).scroll(4).read_lines(5).events)
    _, acc2, _ = _mean(lambda s: R(s).read_lines(4).jump_to(14).read_lines(5).events)
    assert acc1 > 0.7 and acc2 > 0.65


def test_sensitivity_trades_stability_for_speed():
    scen = lambda s: R(s, Noise(sigma=50, drift_sigma=25)).read_lines(10).events  # noqa: E731
    _, _, spur_steady = _mean(scen, sensitivity=0.0)
    _, _, spur_resp = _mean(scen, sensitivity=1.0)
    assert spur_steady <= spur_resp


def test_line_change_detected_from_progress_without_clean_jump():
    """Tracking too noisy to see the return sweep as one jump: reaching the end of a
    line and then showing up at the start again still means the next line."""
    est, f = ReadingEstimator(), GazeFilter()
    est.set_layout(_layout())
    cy = lambda i: 80 + i * 30 + 9  # noqa: E731
    st, t = _feed(est, f, [(150 + i * 15, cy(2)) for i in range(65)])   # read to the end
    assert st.line_index == 2
    # drift back to the left in small steps (no confirmed jump), landing near line 3
    st, t = _feed(est, f, [(1100 - k * 110, cy(2) + k * 3) for k in range(10)], t)
    st, t = _feed(est, f, [(160 + i * 10, cy(3)) for i in range(15)], t)
    assert st.line_index == 3


def test_sim_worse_tracking_on_left_side():
    _, acc, spur = _mean(lambda s: R(s, Noise(left_extra=45)).read_lines(12).events)
    assert acc > 0.5 and spur <= 7


def _para_layout(n=12, per=4, pitch=30, h=18):
    lines = [TextLine(Box(100, 80 + i * pitch, 1100, 80 + i * pitch + h), (), i // per, 0) for i in range(n)]
    return Layout(lines, 1280, 800)


def test_starts_at_paragraph_start_when_just_looking():
    est, f = ReadingEstimator(), GazeFilter()
    est.set_layout(_para_layout())
    st, _ = _feed(est, f, [(600, 80 + 6 * 30 + 9)] * 60)        # staring at line 6 (paragraph 4..7)
    assert st.line_index == 4


def test_starts_on_the_line_being_read_deep_in_a_paragraph():
    est, f = ReadingEstimator(), GazeFilter()
    est.set_layout(_para_layout())
    st, _ = _feed(est, f, [(150 + i * 12, 80 + 7 * 30 + 9) for i in range(60)])   # reading line 7
    assert st.line_index == 7


def test_reading_pattern_changes_line_even_when_gaze_height_is_off():
    """Slow right, quick left = next line, even if the tracker reports the same height."""
    est, f = ReadingEstimator(), GazeFilter()
    est.set_layout(_para_layout())
    cy = 80 + 4 * 30 + 9
    st, t = _feed(est, f, [(150 + i * 15, cy) for i in range(65)])          # read line 4 to its end
    assert st.line_index == 4
    st, t = _feed(est, f, [(160, cy)] * 2 + [(170 + i * 15, cy) for i in range(10)], t)   # back left, same height
    assert st.line_index == 5
