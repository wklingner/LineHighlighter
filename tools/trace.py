import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from linehighlighter.core.gaze_filter import GazeFilter
from linehighlighter.core.reading import ReadingEstimator, ReadingParams
from linehighlighter.core.simulator import *

def trace(r, est=None, every=None):
    est = est or ReadingEstimator(); f = GazeFilter(); idx=[]; prev=None
    for ev in r.events:
        if ev.layout is not None: idx=ev.doc_index; est.set_layout(ev.layout, ev.shift, ev.t); continue
        if ev.face_lost: est.engine_lost(ev.t)
        st=None
        for fg in f.push(ev.sample): st=est.update(fg)
        st=st or est.tick(ev.t)
        cur = idx[st.line_index] if st.line_index is not None else None
        top=int(est.b.argmax()) if len(est.b) else -1
        if cur!=prev or (every and round(ev.t*30)%every==0):
            print(f'{ev.t:6.2f} drift={est.drift_y:5.1f} truth={ev.truth} cur={cur} {st.state.value:15} cert={st.certainty:.2f} sig={f.sigma:4.0f} bias={est.bias_y:5.1f} top={idx[top] if top>=0 else None}:{est.b.max():.2f}')
        prev=cur
if __name__=="__main__":
    seed=int(sys.argv[1]) if len(sys.argv)>1 else 0
    trace(Reader(Document(seed=seed),Noise(),seed=seed).read_lines(12))
