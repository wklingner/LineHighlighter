"""Runs tools/e2e_xvfb.py on a virtual X display when one is available."""
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.skipif(not shutil.which("xvfb-run"), reason="needs xvfb-run")
def test_end_to_end_real_capture():
    env = {k: v for k, v in os.environ.items() if k != "QT_QPA_PLATFORM"}
    r = subprocess.run(["xvfb-run", "-a", "-s", "-screen 0 1280x800x24", sys.executable,
                        str(ROOT / "tools" / "e2e_xvfb.py")], capture_output=True, text=True,
                       timeout=120, env=env)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "PASS" in r.stdout
