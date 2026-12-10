"""The run boundary comparator: two sets of scenario records and one slice budget.

One module, shared by the e2e tests and by `scripts/dev/check_run_boundary.py`, so the rule has
one implementation (the routing plan's comparator with `must_differ` and `may_differ`).

A record is a JSON object. `flatten` turns it into leaf paths joined with "/", an array index
written `[n]` so it never equals an object key `n` (a tree key such as
`out/orders/RUN/t1.csv` already holds slashes, so a budget entry prefix-matches on a "/" boundary).
A budget entry is `"<scenario>:<path>"`; the scenario `*` matches every scenario and the path may
stop at any prefix, for example `route_decline_shown:json/native_route`.
"""

from __future__ import annotations

import sys
from dataclasses import dataclass, field
from typing import Any

if sys.version_info >= (3, 11):
    import tomllib
else:  # pragma: no cover - the 3.10 lane
    import tomli as tomllib

BUDGET_FILE = "tests/e2e/run_boundary/budgets.toml"
RECORD_DIR = "tests/e2e/run_boundary/records/"
_ABSENT = object()


@dataclass(frozen=True)
class Budget:
    """What one slice may change: `must_differ` entries need a diff, `may_differ` need none."""

    must_differ: tuple[str, ...] = ()
    may_differ: tuple[str, ...] = ()


@dataclass
class Verdict:
    """The findings of one comparison; an empty list is a pass."""

    problems: list[str] = field(default_factory=list)
    diffs: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.problems


def flatten(value: object, prefix: str = "") -> dict[str, object]:
    """Leaf paths of a JSON value; an empty container is a leaf so its loss shows as a diff."""
    if isinstance(value, dict) and value:
        out: dict[str, object] = {}
        for key in sorted(value):
            out.update(flatten(value[key], f"{prefix}/{key}" if prefix else str(key)))
        return out
    if isinstance(value, list) and value:
        out = {}
        for index, item in enumerate(value):
            out.update(flatten(item, f"{prefix}/[{index}]" if prefix else f"[{index}]"))
        return out
    return {prefix: value}


def load_budgets(text: str) -> dict[str, Budget]:
    """`[<slice id>]` tables with `must_differ` and `may_differ` lists of entries."""
    out: dict[str, Budget] = {}
    for name, table in tomllib.loads(text).items():
        if not isinstance(table, dict):
            raise ValueError("a budget entry is not a table")
        if set(table) - {"must_differ", "may_differ", "note"}:
            raise ValueError("a budget table has an unknown key")
        out[name] = Budget(tuple(table.get("must_differ", ())), tuple(table.get("may_differ", ())))
    return out


def _covers(entry: str, scenario: str, path: str) -> bool:
    want_scenario, _, want_path = entry.partition(":")
    if want_scenario not in ("*", scenario):
        return False
    return want_path == "" or path == want_path or path.startswith(want_path + "/")


def _typed(leaves: dict[str, object], path: str) -> object:
    """A leaf with its JSON type: Python equates `True` with `1` and `1` with `1.0`."""
    if path not in leaves:
        return _ABSENT
    return (type(leaves[path]).__name__, leaves[path])


def diff_paths(base: dict[str, Any], head: dict[str, Any]) -> list[str]:
    """The leaf paths whose value differs between two records (added and removed ones too)."""
    a, b = flatten(base), flatten(head)
    return sorted(p for p in a.keys() | b.keys() if _typed(a, p) != _typed(b, p))


def compare(
    base: dict[str, dict[str, Any]],
    head: dict[str, dict[str, Any]],
    budget: Budget,
    *,
    src_touched: bool = False,
    budget_edited: bool = False,
) -> Verdict:
    """Check the head records against the base records under one slice budget.

    Never allowed, whatever the budget: a deleted scenario; a new scenario in a change that
    touches `src/`; an edit of the budget file in a change that touches `src/`. Then every
    differing leaf must be covered by a `must_differ` or `may_differ` entry, and every
    `must_differ` entry must cover at least one differing leaf.
    """
    verdict = Verdict()
    if src_touched and budget_edited:
        verdict.problems.append("budgets.toml is edited in a change that touches src/")
    for name in sorted(base.keys() - head.keys()):
        verdict.problems.append(f"{name}: scenario deleted")
    if src_touched:
        for name in sorted(head.keys() - base.keys()):
            verdict.problems.append(f"{name}: new scenario in a change that touches src/")
    seen: list[tuple[str, str]] = []
    allowed = (*budget.must_differ, *budget.may_differ)
    for name in sorted(base.keys() & head.keys()):
        for path in diff_paths(base[name], head[name]):
            seen.append((name, path))
            verdict.diffs.append(f"{name}:{path}")
            if not any(_covers(entry, name, path) for entry in allowed):
                verdict.problems.append(f"{name}: {path} differs outside the budget")
    for entry in budget.must_differ:
        if not any(_covers(entry, name, path) for name, path in seen):
            verdict.problems.append(f"budget entry {entry} has no diff")
    return verdict
