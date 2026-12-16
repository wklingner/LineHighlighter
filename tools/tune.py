import itertools, statistics, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from benchmark import scenarios
from linehighlighter.core.gaze_filter import GazeFilter
from linehighlighter.core.reading import ReadingEstimator, Tuning
from linehighlighter.core.simulator import run_scenario
SEEDS = range(5)
cache = {s: scenarios(s) for s in SEEDS}
def score(tn):
    acc, spur = [], []
    for s in SEEDS:
        for name, evs in cache[s].items():
            m = run_scenario(evs, ReadingEstimator(tuning=tn), GazeFilter())
            acc.append(m.accuracy); spur.append(m.spurious_switches)
    return statistics.mean(acc), statistics.mean(spur)
grid = dict(eval(sys.argv[1]))
keys = list(grid)
res = []
for vals in itertools.product(*grid.values()):
    tn = Tuning(**dict(zip(keys, vals)))
    a, sp = score(tn)
    res.append((a - 0.01 * sp, a, sp, vals))
    print(f"{a:.3f} {sp:5.2f} {vals}", flush=True)
print("best", max(res))
