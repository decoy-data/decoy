"""AC4a: every command of the live tree has a cell, a ``no_data`` row or a ``pending`` row (T1)."""

from __future__ import annotations

import click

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
    return (
        cells
        | {r["command"] for r in tables["no_data"]}
        | {r["command"] for r in tables["pending"]}
    )


LIVE_CELLS = {c.command for c in [*CELLS, *OTHER_CELLS]}


def problems(
    leaves: set[str],
    tables: dict[str, list[dict[str, str]]],
    cells: set[str] = LIVE_CELLS,
) -> list[str]:
    """Leaf commands with no row, rows that name no leaf, and a command in two tables."""
    have = covered(tables, cells)
    out = [f"no cell, no_data or pending row: {p}" for p in sorted(leaves - have)]
    # `scan` and `validate` run the hidden default leaf, and a group called alone is a cell too.
    known = leaves | {"scan", "validate"}
    out += [f"row names a path the tree lacks: {p}" for p in sorted(have - known)]
    for t in ("no_data", "pending"):
        out += [
            f"{r['command']} has a cell and a {t} row" for r in tables[t] if r["command"] in cells
        ]
    both = {r["command"] for r in tables["no_data"]} & {r["command"] for r in tables["pending"]}
    out += [f"{p} is in no_data and pending" for p in sorted(both)]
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
        "pending": [],
    }
    leaves = _leaf_paths(_scratch_tree(("fresh", False)))
    assert problems(leaves, tables, set()) == ["no cell, no_data or pending row: fresh"]


def test_t1_a_hidden_command_with_no_row_fails() -> None:
    tables = {
        "no_data": [{"command": "info", "reason": "prints reference text only"}],
        "pending": [],
    }
    leaves = _leaf_paths(_scratch_tree(("_secret", True)))
    assert problems(leaves, tables, set()) == ["no cell, no_data or pending row: _secret"]


def test_t1_a_row_for_a_missing_path_fails() -> None:
    tables = {
        "no_data": [{"command": "info", "reason": "prints reference text only"}],
        "pending": [{"command": "gone", "reason": "second canary PR"}],
    }
    out = problems(_leaf_paths(_scratch_tree()), tables, set())
    assert "row names a path the tree lacks: gone" in out


def test_t2_the_pending_table_is_empty() -> None:
    """AC4c gave every pending command a cell, so the table has no rows left."""
    assert h.load_tables()["pending"] == []
