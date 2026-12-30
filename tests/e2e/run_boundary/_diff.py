"""The run boundary comparator: two sets of scenario records and one slice budget.

One module, shared by the e2e tests and by `scripts/dev/check_run_boundary.py`, so the rule has
one implementation (the routing plan's comparator with `must_differ` and `may_differ`).

A record is a JSON object. `flatten` turns it into leaf paths held as tuples of object keys (`str`)
and array indexes (`int`), and they stay tuples through comparison and budget matching, so an
array `["x"]` never equals an object `{"[0]": "x"}` and a key that holds a slash never equals a
nested path. A path becomes text only for a message (`render`).
A budget entry is `"<scenario>:<path>"`, parsed once at load: the path is split on "/" and a
segment `[n]` is an array index. The scenario `*` matches every scenario and the path may stop at
any prefix, for example `route_decline_shown:json/native_route`. A segment in single quotes is an
object key taken as written, so a key that holds a "/" or looks like `[n]` can be named:
`plain:tree/'out/run/report.json'`. A path with a quoted segment names that one leaf, not a
prefix, and as a `must_differ` it needs a value of one plain type on both sides that changed.
"""

from __future__ import annotations

import re
import tomllib
from dataclasses import dataclass, field
from typing import Any

BUDGET_FILE = "tests/e2e/run_boundary/budgets.toml"
RECORD_DIR = "tests/e2e/run_boundary/records/"
_ABSENT = object()
Path = tuple[str | int, ...]
# One segment of a budget path, then the "/" before the next one or the end.
_SEGMENT = re.compile(r"(?:'([^']+)'|([^/']+))(/(?=.)|\Z)")


def render(path: Path) -> str:
    """A path as text, for messages only."""
    return "/".join(f"[{seg}]" if isinstance(seg, int) else seg for seg in path)


def _path(text: str) -> Path:
    """The segments of a budget path; a quoted one is a key as written, `[n]` else is an index."""
    path: list[str | int] = []
    at = 0
    while at < len(text):
        found = _SEGMENT.match(text, at)
        if found is None:
            raise ValueError("a budget path has an empty or unclosed segment")
        literal, bare = found.group(1), found.group(2)
        if bare and bare.startswith("[") and bare.endswith("]") and bare[1:-1].isdigit():
            path.append(int(bare[1:-1]))
        else:
            path.append(literal or bare)
        at = found.end()
    return tuple(path)


@dataclass(frozen=True)
class Entry:
    """One budget entry: a scenario name (or `*`) and a path prefix."""

    scenario: str
    path: Path
    one_leaf: bool = False  # a quoted segment: this leaf, not what lies under it

    @classmethod
    def parse(cls, text: str) -> Entry:
        scenario, _, rest = text.partition(":")
        return cls(scenario, _path(rest), "'" in rest)

    def covers(self, scenario: str, path: Path) -> bool:
        named = path if self.one_leaf else path[: len(self.path)]
        return self.scenario in ("*", scenario) and named == self.path

    def __str__(self) -> str:
        return f"{self.scenario}:{render(self.path)}"


@dataclass(frozen=True)
class Budget:
    """What one slice may change: `must_differ` entries need a diff, `may_differ` need none."""

    must_differ: tuple[Entry, ...] = ()
    may_differ: tuple[Entry, ...] = ()


@dataclass
class Verdict:
    """The findings of one comparison; an empty list is a pass."""

    problems: list[str] = field(default_factory=list)
    diffs: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.problems


def flatten(value: object, prefix: Path = ()) -> dict[Path, object]:
    """Leaf paths of a JSON value; an empty container is a leaf so its loss shows as a diff."""
    if isinstance(value, dict) and value:
        out: dict[Path, object] = {}
        for key in value:
            out.update(flatten(value[key], (*prefix, str(key))))
        return out
    if isinstance(value, list) and value:
        out = {}
        for index, item in enumerate(value):
            out.update(flatten(item, (*prefix, index)))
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
        out[name] = Budget(
            tuple(Entry.parse(e) for e in table.get("must_differ", ())),
            tuple(Entry.parse(e) for e in table.get("may_differ", ())),
        )
    return out


def _typed(leaves: dict[Path, object], path: Path) -> object:
    """A leaf with its JSON type: Python equates `True` with `1` and `1` with `1.0`."""
    if path not in leaves:
        return _ABSENT
    return (type(leaves[path]).__name__, leaves[path])


def diff_paths(base: dict[str, Any], head: dict[str, Any]) -> list[Path]:
    """The leaf paths whose value differs between two records (added and removed ones too)."""
    a, b = flatten(base), flatten(head)
    return sorted((p for p in a.keys() | b.keys() if _typed(a, p) != _typed(b, p)), key=render)


def _same_kind(base: dict[str, Any], head: dict[str, Any], path: Path) -> bool:
    """Whether `path` is a plain value of one JSON type in both records."""
    a, b = flatten(base), flatten(head)
    if path not in a or path not in b or isinstance(a[path], (dict, list)):
        return False
    return type(a[path]) is type(b[path])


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
    seen: list[tuple[str, Path]] = []
    allowed = (*budget.must_differ, *budget.may_differ)
    for name in sorted(base.keys() & head.keys()):
        for path in diff_paths(base[name], head[name]):
            seen.append((name, path))
            verdict.diffs.append(f"{name}:{render(path)}")
            if not any(entry.covers(name, path) for entry in allowed):
                verdict.problems.append(f"{name}: {render(path)} differs outside the budget")
    for entry in budget.must_differ:
        if not any(
            entry.covers(name, path)
            and (not entry.one_leaf or _same_kind(base[name], head[name], path))
            for name, path in seen
        ):
            verdict.problems.append(f"budget entry {entry} has no diff")
    return verdict
