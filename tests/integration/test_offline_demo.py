from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "ci" / "check-v1-02.sh"


@pytest.mark.skipif(sys.platform != "linux", reason="Linux-first repository")
def test_offline_demo_runs_and_preserves_fixtures(tmp_path: Path) -> None:
    env = dict(os.environ)
    env["KB_PYTHON"] = sys.executable
    env["TMPDIR"] = str(tmp_path)
    completed = subprocess.run(
        ["bash", str(SCRIPT)],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert completed.returncode == 0, completed.stderr
    assert "v1-02 offline demonstration: OK" in completed.stdout
