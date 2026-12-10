"""AC4c: the other commands, run with markers planted and every output searched.

`test_cell` runs the rows of `_cells_other.py` the way AC4b runs its rows. `test_smoke` gives
each `no_data` command one run in a folder full of markers. `run-cast-native` needs the native
companion plus the CLI dependencies: on a lane without them the child refuses the run, the path
proof fails, and the cell is red. It is never skipped.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.e2e.f31_canary import _harness as h
from tests.e2e.f31_canary._cell_runner import JSON_COMMANDS, TABLES, execute, ids, params
from tests.e2e.f31_canary._cells_other import OTHER_CELLS, SMOKE, smoke_project

PARAMS = params(OTHER_CELLS)
SMOKE_PARAMS = [
    (cmd, mode)
    for cmd in SMOKE
    for mode in (["human", "json"] if cmd in JSON_COMMANDS else ["human"])
]


@pytest.mark.parametrize("cell,mode", PARAMS, ids=ids(PARAMS))
def test_cell(cell, mode: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    execute(cell, mode, tmp_path, monkeypatch)


@pytest.mark.parametrize("command,mode", SMOKE_PARAMS, ids=[f"{c}/{m}" for c, m in SMOKE_PARAMS])
def test_smoke(command: str, mode: str, tmp_path: Path) -> None:
    root = h.make_root(tmp_path)
    smoke_project(root / "proj")
    argv, exit_code, proof = SMOKE[command]
    run = h.run_command([*argv, *(["--json"] if mode == "json" else [])], root)
    h.assert_path_ran(run, exit_code, proof)
    h.assert_no_marker(h.observe(run), command, TABLES["deliberate"])


def test_the_smoke_runs_are_the_no_data_rows() -> None:
    """A `no_data` row without a smoke run, or a smoke run without a row, fails here."""
    assert set(SMOKE) == {r["command"] for r in TABLES["no_data"]}
