"""The usage refusals still reach the user when the engine cannot be imported.

A fake `decoy_engine` module sits first on PYTHONPATH and raises on import: an `ImportError`
(the package is missing) or an `OSError` (a native dependency will not load). `decoy setup`
(`setup_detect`), `unmask` and `report vault` (a `--mask-secret` given twice) must each exit 1
and write their JSON error. The text of each is a fixed literal built without the engine.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from decoy import _mask_secret

BREAKS = ["raise ImportError('simulated unavailable engine')", "raise OSError('native lib')"]


def _decoy(tmp_path: Path, break_with: str, *args: str) -> subprocess.CompletedProcess[str]:
    probe = tmp_path / "probe"
    probe.mkdir(exist_ok=True)
    (probe / "decoy_engine.py").write_text(break_with + "\n", encoding="utf-8")
    env = {
        **os.environ,
        "PYTHONPATH": os.pathsep.join(filter(None, [str(probe), os.environ.get("PYTHONPATH")])),
        "DECOY_HOME": str(tmp_path / "home"),
    }
    return subprocess.run(
        [sys.executable, "-m", "decoy", "--no-update-check", *args, "--json"],
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )


@pytest.mark.parametrize("break_with", BREAKS)
def test_setup_json_keeps_its_error_when_the_engine_cannot_load(
    tmp_path: Path, break_with: str
) -> None:
    result = _decoy(tmp_path, break_with, "setup", "--yes")
    assert result.returncode == 1, result.stderr
    payload = json.loads(result.stdout)
    assert payload["code"] == "setup_detect"
    assert "simulated" not in result.stdout and "native lib" not in result.stdout


@pytest.mark.parametrize("break_with", BREAKS)
@pytest.mark.parametrize("surface", ["unmask", "report vault"])
def test_a_mask_secret_given_twice_keeps_its_usage_error_without_the_engine(
    tmp_path: Path, break_with: str, surface: str
) -> None:
    (tmp_path / "pipeline.yaml").write_text(
        'global_settings: {mask_secret_ref: "env:FIRST"}\n', encoding="utf-8"
    )
    (tmp_path / "data.bin").write_bytes(b"x\n")
    args = {
        "unmask": ["unmask", "pipeline.yaml", "data.bin", "--vault", "data.bin"],
        "report vault": ["report", "vault", "data.bin", "--config", "pipeline.yaml"],
    }[surface]
    args = [str(tmp_path / a) if a.endswith((".yaml", ".bin")) else a for a in args]
    result = _decoy(tmp_path, break_with, *args, "--mask-secret", "env:SECOND")
    assert result.returncode == 1, result.stderr
    assert json.loads(result.stdout)["error"] == _mask_secret.BOTH_SET
    assert "FIRST" not in result.stdout and "SECOND" not in result.stdout
