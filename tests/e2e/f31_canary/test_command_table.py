"""AC4a: every command of the live tree has a cell or a ``no_data`` row (T1)."""

from __future__ import annotations

import click
import pytest

from tests.command_tree import commands
from tests.e2e.f31_canary import _harness as h
from tests.e2e.f31_canary._cells import CELLS
from tests.e2e.f31_canary._cells_other import OTHER_CELLS

NO_DATA_REASONS = {
    "reads no file given by the user",
    "prints reference text only",
}


def _leaf_paths(root: click.Command | None = None) -> set[str]:
    return {" ".join(c.path) for c in commands(root) if c.path and not c.is_group}


def covered(tables: dict[str, list[dict[str, str]]], cells: set[str]) -> set[str]:
    return cells | {r["command"] for r in tables["no_data"]}


LIVE_CELLS = {c.command for c in [*CELLS, *OTHER_CELLS]}


def problems(
    leaves: set[str],
    tables: dict[str, list[dict[str, str]]],
    cells: set[str] = LIVE_CELLS,
) -> list[str]:
    """Leaf commands with no row or cell, rows that name no leaf, and a command with both."""
    have = covered(tables, cells)
    out = [f"no cell or no_data row: {p}" for p in sorted(leaves - have)]
    # `scan` and `validate` run the hidden default leaf, and a group called alone is a cell too.
    known = leaves | {"scan", "validate"}
    out += [f"row names a path the tree lacks: {p}" for p in sorted(have - known)]
    out += [
        f"{r['command']} has a cell and a no_data row"
        for r in tables["no_data"]
        if r["command"] in cells
    ]
    return out


def test_the_live_tree_is_covered() -> None:
    assert problems(_leaf_paths(), h.load_tables()) == []


def test_a_hidden_command_is_walked() -> None:
    leaves = _leaf_paths()
    assert {"validate _gate", "scan _scan"} <= leaves


def test_no_data_rows_carry_a_known_reason() -> None:
    for row in h.load_tables()["no_data"]:
        assert row["reason"].split(":")[0] in NO_DATA_REASONS, row


def _scratch_tree(*extra: tuple[str, bool]) -> click.Group:
    root = click.Group("root")
    root.add_command(click.Command("info"))
    for name, hidden in extra:
        root.add_command(click.Command(name, hidden=hidden))
    return root


def test_t1_a_new_command_with_no_row_fails() -> None:
    tables = {
        "no_data": [{"command": "info", "reason": "prints reference text only"}],
    }
    leaves = _leaf_paths(_scratch_tree(("fresh", False)))
    assert problems(leaves, tables, set()) == ["no cell or no_data row: fresh"]


def test_t1_a_hidden_command_with_no_row_fails() -> None:
    tables = {
        "no_data": [{"command": "info", "reason": "prints reference text only"}],
    }
    leaves = _leaf_paths(_scratch_tree(("_secret", True)))
    assert problems(leaves, tables, set()) == ["no cell or no_data row: _secret"]


def test_t1_a_row_for_a_missing_path_fails() -> None:
    tables = {
        "no_data": [
            {"command": "info", "reason": "prints reference text only"},
            {"command": "gone", "reason": "prints reference text only"},
        ],
    }
    out = problems(_leaf_paths(_scratch_tree()), tables, set())
    assert "row names a path the tree lacks: gone" in out


def test_t2_the_retired_tables_are_gone_even_when_empty() -> None:
    """Every F31 hole is closed: neither `pending` nor `known_leak` may come back, empty or not."""
    from tests.e2e.f31_canary import _tables

    doc = _tables.tomllib.loads(_tables.TABLES.read_text(encoding="utf-8"))
    assert [t for t in _tables.RETIRED if t in doc] == []
    for name in _tables.RETIRED:
        with pytest.raises(ValueError, match=name):
            h.load_tables(f"{name} = []\n")
        with pytest.raises(ValueError, match=name):
            h.load_tables(f'[[{name}]]\ncommand = "x"\n')
    assert set(h.load_tables()) == {"deliberate", "no_data"}
