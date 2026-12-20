from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_python_dash_m_runs_the_cli() -> None:
    environment = {**os.environ, "PYTHONPATH": str(ROOT / "src")}
    result = subprocess.run(
        [sys.executable, "-m", "watchlab", "--version"],
        cwd=ROOT,
        env=environment,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0
    assert result.stdout.strip().startswith("watchlab ")


def test_the_public_api_is_exported() -> None:
    import watchlab

    for name in watchlab.__all__:
        assert hasattr(watchlab, name), name
    assert watchlab.__version__ == "0.2.0"
