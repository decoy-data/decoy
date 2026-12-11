"""AC4b: the commands that read data, run with markers planted and every output searched.

Each cell proves its path ran (exit code and code of the row), then asserts that no marker is on
a surface its command may not show. A cell with a ``known_leak`` row asserts the marker on
exactly the surfaces the rows name, so it fails when a leak closes or moves.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.e2e.f31_canary._cell_runner import ALL_CELLS, TABLES, execute, ids, params
from tests.e2e.f31_canary._cells import CELLS, Cell

PARAMS = params(CELLS)


@pytest.mark.parametrize("cell,mode", PARAMS, ids=ids(PARAMS))
def test_cell(cell: Cell, mode: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    execute(cell, mode, tmp_path, monkeypatch)


def test_every_known_leak_and_deliberate_row_resolves_to_a_collected_cell() -> None:
    """A renamed or removed scenario must not leave a row that nothing consults."""
    collected = {f"{cell.id}/{mode}" for cell, mode in params(ALL_CELLS)}
    stranded = [r["cell"] for r in TABLES["known_leak"] if r["cell"] not in collected]
    assert stranded == []
    roots = {cell.id for cell in ALL_CELLS}
    assert [r["cell"] for r in TABLES["deliberate"] if r["cell"] not in roots] == []
    commands = {cell.id: cell.command for cell in ALL_CELLS}
    assert [r["cell"] for r in TABLES["deliberate"] if commands[r["cell"]] != r["command"]] == []
