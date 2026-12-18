"""AC4b: the commands that read data, run with markers planted and every output searched.

Each cell proves its path ran (exit code and code of the row), then asserts that no marker is on
a surface its command may not show; only a ``deliberate`` row permits one.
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


# The (cell, mode) pairs the canary ran when the exception tables were retired (AC3b-3). The
# count is a floor, kept apart from the registry's own length: dropping a cell or a mode cannot
# pass by shrinking the registry with it.
BASE_CELL_MODES = 135
PREFLIGHT_IDS = {
    "validate-preflight-unreadable/human",
    "validate-preflight-unreadable/json",
}


def test_the_collected_cells_and_modes_do_not_shrink() -> None:
    collected = {f"{cell.id}/{mode}" for cell, mode in params(ALL_CELLS)}
    assert len(collected) >= BASE_CELL_MODES
    assert PREFLIGHT_IDS <= collected


def test_every_deliberate_row_resolves_to_a_collected_cell() -> None:
    """A renamed or removed scenario must not leave a row that nothing consults."""
    roots = {cell.id for cell in ALL_CELLS}
    assert [r["cell"] for r in TABLES["deliberate"] if r["cell"] not in roots] == []
    commands = {cell.id: cell.command for cell in ALL_CELLS}
    assert [r["cell"] for r in TABLES["deliberate"] if commands[r["cell"]] != r["command"]] == []
