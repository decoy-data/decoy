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

from decoy import _mask_secret, _resources

BREAKS = [
    "raise ImportError('simulated unavailable engine')",
    "raise OSError('native lib')",
    "raise ValueError('bad dependency build')",
    "x = (",  # a truncated module: SyntaxError on import
]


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
    assert payload["error"] == _resources._ENGINE_FREE_TEXT
    for leak in ("simulated", "native lib", "bad dependency build"):
        assert leak not in result.stdout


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


@pytest.mark.parametrize("break_with", BREAKS)
@pytest.mark.parametrize("table", [None, "missing"], ids=["no-table-given", "unknown-table"])
def test_unmask_table_selection_keeps_its_input_error_without_the_engine(
    tmp_path: Path, break_with: str, table: str | None
) -> None:
    (tmp_path / "pipeline.yaml").write_text("tables: []\n", encoding="utf-8")
    (tmp_path / "masked.csv").write_text("a\n1\n", encoding="utf-8")
    args = ["unmask", str(tmp_path / "pipeline.yaml"), str(tmp_path / "masked.csv")]
    if table is not None:
        args += ["--table", table]
    result = _decoy(tmp_path, break_with, *args)
    assert result.returncode == 1, result.stderr
    payload = json.loads(result.stdout)
    assert payload["command"] == "unmask"
    assert payload["status"] == "error"
    assert "internal_error" not in result.stdout
    assert "--table" in payload["error"]
    if table is None:
        assert payload["hint"] == "decoy unmask pipeline.yaml masked.csv --table <name>"


_RECORD = """
import sys

attempts = []


class Finder:
    def find_spec(self, name, path=None, target=None):
        if name.split(".")[0] == "decoy_engine":
            attempts.append(name)
            raise ImportError("blocked")
        return None


sys.meta_path.insert(0, Finder())
from decoy._mask_secret import BOTH_SET, MaskSecretFlagError
from decoy._resources import ResourceError

built = [ResourceError("--threads", "count"), MaskSecretFlagError(BOTH_SET)]
assert attempts == [], attempts
shown = [str(e.shown) for e in built]
assert attempts, "display should try the engine"
print(shown[0] == str(built[0]), shown[1] == BOTH_SET)
"""


def test_a_lazy_error_tries_no_engine_import_until_it_is_shown(tmp_path: Path) -> None:
    result = subprocess.run(
        [sys.executable, "-c", _RECORD], capture_output=True, text=True, check=False
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "True True"
