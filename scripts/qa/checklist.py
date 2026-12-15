"""Reader for the CLI QA checklist (`docs/qa/cli-v1-checklist.md`): the one place that knows its
check ids, its groups and which roadmap group each checklist group belongs to.

The Groups table of the checklist is the only place the mapping is written. A pass spec, a context
file and the finding writer ask this module, so a group cannot map two ways. The sentry
`tests/sentry/release/test_qa_checklist_shape.py` keeps its own assertions on the shape; it takes the
parsers from here and asserts on what they return.
"""

from __future__ import annotations

import functools
import re
from dataclasses import dataclass
from pathlib import Path

CHECKLIST = Path(__file__).resolve().parents[2] / "docs" / "qa" / "cli-v1-checklist.md"

_GROUP_HEADING = re.compile(r"## (\d+)\. ")
_GROUP_ROW = re.compile(
    r"\| (\d+) \| \[[^\]]+\]\(#[^)]+\) \| (\S+) to (\S+) \| ([a-z][a-z0-9-]*) \| .*\|"
)


@dataclass(frozen=True)
class Check:
    group: int
    id: str
    cells: tuple[str, ...]

    @property
    def command(self) -> str:
        return self.cells[1]

    @property
    def exit(self) -> str:
        return self.cells[2]

    @property
    def expected(self) -> str:
        return self.cells[3]

    @property
    def rows(self) -> str:
        return self.cells[4]


@dataclass(frozen=True)
class Group:
    number: int
    first: str
    last: str
    roadmap: str

    @property
    def prefix(self) -> str:
        return self.first.rsplit("-", 1)[0]


def cells(line: str) -> tuple[str, ...]:
    return tuple(cell.strip() for cell in line.strip()[1:-1].split(" | "))


def parse_checks(text: str) -> tuple[list[Check], list[tuple[int, str]]]:
    """Every table row under the numbered group headings (so a malformed row is seen), and each
    table's group number and header line. Rows are kept whole: a wrong cell count is the sentry's
    failure, not a parse error."""
    checks: list[Check] = []
    headers: list[tuple[int, str]] = []
    group = 0
    for line in text.splitlines():
        if line.startswith("## "):
            heading = _GROUP_HEADING.match(line)
            group = int(heading.group(1)) if heading else 0
            continue
        if not group or not line.startswith("| "):
            continue
        if line.startswith("| Id |"):
            headers.append((group, line))
        elif not line.startswith("|---"):
            row = cells(line)
            checks.append(Check(group, row[0], row))
    return checks, headers


def parse_groups_table(text: str) -> dict[int, Group]:
    """Group number to its first and last check id and its roadmap group key."""
    groups: dict[int, Group] = {}
    for line in text.splitlines():
        match = _GROUP_ROW.fullmatch(line)
        if match:
            number = int(match.group(1))
            groups[number] = Group(number, match.group(2), match.group(3), match.group(4))
    return groups


@dataclass(frozen=True)
class Checklist:
    """The parsed checklist: groups by id prefix and the check ids of each."""

    groups: dict[str, Group]
    ids: dict[str, tuple[str, ...]]


def load(text: str) -> Checklist:
    """Build the lookup from the checklist text. A table that disagrees with itself raises."""
    table = parse_groups_table(text)
    checks, _ = parse_checks(text)
    groups = {g.prefix: g for g in table.values()}
    if len(groups) != len(table):
        raise ValueError("two checklist groups share an id prefix")
    by_number = {g.number: g.prefix for g in table.values()}
    ids: dict[str, list[str]] = {prefix: [] for prefix in groups}
    for check in checks:
        prefix = by_number.get(check.group)
        if prefix is None or not check.id.startswith(f"{prefix}-"):
            raise ValueError("a check row sits in a group that does not own its id")
        ids[prefix].append(check.id)
    return Checklist(groups, {k: tuple(v) for k, v in ids.items()})


@functools.lru_cache(maxsize=1)
def checklist() -> Checklist:
    return load(CHECKLIST.read_text(encoding="utf-8"))


def prefixes() -> frozenset[str]:
    """The closed vocabulary of a checklist group: the id prefixes of the Groups table."""
    return frozenset(checklist().groups)


def roadmap_of(prefix: str) -> str:
    """The roadmap group key a checklist group maps to."""
    return checklist().groups[prefix].roadmap


def checks_of(prefix: str) -> tuple[str, ...]:
    """The check ids of one checklist group, in order."""
    return checklist().ids[prefix]


def group_of(check_id: str) -> str:
    """The checklist group (id prefix) that owns `check_id`; a KeyError for an unknown id."""
    for prefix, ids in checklist().ids.items():
        if check_id in ids:
            return prefix
    raise KeyError(check_id)
