"""Score the reading estimator (and the original tracker) on simulated readers.

    python tools/benchmark.py            # all scenarios, new vs original
"""
from __future__ import annotations

import statistics
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from linehighlighter.core.gaze_filter import GazeFilter  # noqa: E402
from linehighlighter.core.reading import ReadingEstimator, ReadingParams  # noqa: E402
from linehighlighter.core.simulator import Document, Noise, Reader, run_scenario  # noqa: E402


def scenarios(seed):
    def R(noise=None, **doc):
        return Reader(Document(seed=seed, **doc), noise or Noise(), seed=seed)
    return {
        "normal reading": R().read_lines(12).events,
        "noisy (sigma 60)": R(Noise(sigma=60, drift_sigma=25)).read_lines(12).events,
        "offset +20px": R(Noise(offset=(0, 20))).read_lines(12).events,
        "outliers 10%": R(Noise(outlier_rate=0.10)).read_lines(12).events,
        "glance away + return": R().read_lines(4).glance_away(2.0).read_lines(4).events,
        "pause": R().read_lines(3).pause(4.0).read_lines(3).events,
        "tracking lost": R().read_lines(3).lose_tracking(2.0).read_lines(3).events,
        "scroll while reading": R().read_lines(5).scroll(4).read_lines(5).events,
        "paragraph jump": R().read_lines(4).jump_to(14).read_lines(5).events,
        "worse tracking on left": R(Noise(left_extra=45)).read_lines(12).events,
        "tight lines (pitch 22)": R(Noise(sigma=30), pitch=22.0, line_h=15.0).read_lines(12).events,
    }


def run_new(evs, sens=0.5):
    return run_scenario(evs, ReadingEstimator(ReadingParams(sensitivity=sens)), GazeFilter())


def run_old(evs):
    from legacy_adapter import OldPipeline
    return run_scenario(evs, OldPipeline(), GazeFilter(smoothing=0.0, spike_k=1e9))


def main():
    seeds = range(int(sys.argv[1]) if len(sys.argv) > 1 else 5)
    names = list(scenarios(0))
    print(f"{'scenario':26} {'new acc':>8} {'spur':>5} {'lat':>5} {'held':>5} | {'old acc':>8} {'spur':>5} {'lat':>5}")
    for name in names:
        new = [run_new(scenarios(s)[name]) for s in seeds]
        try:
            old = [run_old(scenarios(s)[name]) for s in seeds]
        except ImportError:
            old = None
        m = lambda rs, a: statistics.mean(getattr(r, a) for r in rs)  # noqa: E731
        line = (f"{name:26} {m(new,'accuracy'):8.1%} {m(new,'spurious_switches'):5.1f} "
                f"{m(new,'mean_latency'):5.2f} {all(r.held_when_away for r in new)!s:>5}")
        if old:
            line += f" | {m(old,'accuracy'):8.1%} {m(old,'spurious_switches'):5.1f} {m(old,'mean_latency'):5.2f}"
        print(line)


if __name__ == "__main__":
    main()
