"""`decoy setup` still reports a refused resource setting when the engine cannot be imported.

Detecting the host's memory and threads asks the engine. When the import fails, the refusal
(`setup_detect`) is built without the engine, so the JSON error and the exit code survive a broken
install. The fake `decoy_engine` module sits first on PYTHONPATH and raises on import.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path


def test_setup_json_keeps_its_error_when_the_engine_cannot_import(tmp_path: Path) -> None:
    probe = tmp_path / "probe"
    probe.mkdir()
    (probe / "decoy_engine.py").write_text(
        'raise ImportError("simulated unavailable engine")\n', encoding="utf-8"
    )
    env = {
        **os.environ,
        "PYTHONPATH": os.pathsep.join(filter(None, [str(probe), os.environ.get("PYTHONPATH")])),
        "DECOY_HOME": str(tmp_path / "home"),
    }
    result = subprocess.run(
        [sys.executable, "-m", "decoy", "--no-update-check", "setup", "--yes", "--json"],
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )
    assert result.returncode == 1, result.stderr
    payload = json.loads(result.stdout)
    assert payload["code"] == "setup_detect"
    assert "simulated" not in result.stdout
