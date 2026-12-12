"""AT-20: every visible leaf command of the CLI is run by at least one checklist check.

The guard walks the live Click tree (`tests/command_tree.py`), so a new command with no check turns
it red. A command counts only when a checklist cell holds it as a whole backtick span that
`tests/cli_journey.parse_commands` reads; a bare `clean` after a shared prefix gives no credit.

Seeded mutation: add a visible leaf with no check row (AT-20 planted case), or write a check's
command as `decoy library prune` / `clean` shorthand.
"""

from __future__ import annotations

from collections.abc import Iterable
from pathlib import Path

from scripts.qa.checklist import parse_checks
from tests.cli_journey import parse_commands
from tests.command_tree import walk

CHECKLIST = Path(__file__).resolve().parents[3] / "docs" / "qa" / "cli-v1-checklist.md"


def visible_leaves() -> set[tuple[str, ...]]:
    return {n.path for n in walk() if not n.hidden and not n.is_group}


def covered_by(commands: Iterable[str], leaves: set[tuple[str, ...]]) -> set[tuple[str, ...]]:
    """The leaves some command span starts with, word by word (flags and arguments follow)."""
    found = set()
    for span in commands:
        words = tuple(span.split()[1:])
        found |= {leaf for leaf in leaves if words[: len(leaf)] == leaf}
    return found


def checklist_spans() -> list[str]:
    checks, _ = parse_checks(CHECKLIST.read_text(encoding="utf-8"))
    return [span for check in checks for span in parse_commands(check.command)]


def test_every_visible_leaf_command_has_a_checklist_check() -> None:
    leaves = visible_leaves()
    missing = sorted(" ".join(p) for p in leaves - covered_by(checklist_spans(), leaves))
    assert not missing, f"no checklist check runs: {missing}"


def test_the_guard_sees_a_planted_uncovered_command() -> None:
    leaves = visible_leaves() | {("zz-planted", "leaf")}
    assert covered_by(checklist_spans(), leaves) != leaves
    assert ("zz-planted", "leaf") not in covered_by(checklist_spans(), leaves)


def test_a_bare_subcommand_span_gives_no_credit() -> None:
    leaves = {("library", "prune"), ("library", "clean")}
    assert covered_by(parse_commands("`decoy library prune` and `clean`"), leaves) == {
        ("library", "prune")
    }
    assert (
        covered_by(parse_commands("`decoy library prune` and `decoy library clean`"), leaves)
        == leaves
    )
