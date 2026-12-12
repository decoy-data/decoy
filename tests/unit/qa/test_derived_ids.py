"""One module builds every id derived from a tester name, and the limit comes from its suffixes.

The sentry walks the syntax tree of every QA module, so a spelling that moves (an f-string, a
concatenation, a `%` format or `str.format`) is still seen. Planted cases prove it finds each one.
"""

from __future__ import annotations

import ast
import itertools
from pathlib import Path

import pytest
from scripts.qa import derived_ids, findings, submission
from scripts.qa.textio import Refused, render

QA = Path(__file__).resolve().parents[3] / "scripts" / "qa"
THE_MODULE = QA / "derived_ids.py"


def _is_tester(node: ast.AST) -> bool:
    """A name or attribute that holds a tester id (`tester`, `paths.tester`, `context.tester`)."""
    if isinstance(node, ast.Attribute):
        return node.attr == "tester"
    return isinstance(node, ast.Name) and node.id == "tester"


def _dash(node: ast.AST) -> bool:
    return isinstance(node, ast.Constant) and isinstance(node.value, str) and "-" in node.value


def _fstring_join(node: ast.JoinedStr) -> bool:
    for a, b in itertools.pairwise(node.values):
        for x, y in ((a, b), (b, a)):  # `{tester}-...` and `...-{tester}`
            if isinstance(x, ast.FormattedValue) and _is_tester(x.value) and _dash(y):
                return True
    return False


def _operator_join(node: ast.BinOp) -> bool:
    sides = (node.left, node.right)
    return any(_is_tester(s) for s in sides) and any(_dash(s) for s in sides)


def _format_join(node: ast.Call) -> bool:
    func = node.func
    return (
        isinstance(func, ast.Attribute)
        and func.attr == "format"
        and _dash(func.value)
        and any(_is_tester(a) for a in node.args)
    )


def _joins_tester(node: ast.AST) -> bool:
    if isinstance(node, ast.JoinedStr):
        return _fstring_join(node)
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add | ast.Mod):
        return _operator_join(node)
    if isinstance(node, ast.Call):
        return _format_join(node)
    return False


def derived_sites(source: str) -> list[int]:
    """Lines that join a tester id to a `-` suffix or prefix: the shape of a derived id."""
    return [node.lineno for node in ast.walk(ast.parse(source)) if _joins_tester(node)]


def test_no_module_but_derived_ids_builds_an_id_from_a_tester_name() -> None:
    offenders = {
        p.relative_to(QA).as_posix(): sites
        for p in sorted(QA.rglob("*.py"))
        if p != THE_MODULE and (sites := derived_sites(p.read_text(encoding="utf-8")))
    }
    assert offenders == {}, "build ids from a tester name in scripts/qa/derived_ids.py"


@pytest.mark.parametrize(
    "snippet",
    [
        'x = f"{tester}-{n}"',
        'x = f"{paths.tester}-candidate-refused-{n}"',
        'x = f"qa-{pass_id}-{tester}"',
        'x = tester + "-" + n',
        'x = "%s-1" % tester',
        'x = "{}-1".format(tester)',
    ],
)
def test_the_sentry_sees_each_spelling(snippet: str) -> None:
    assert derived_sites(snippet), snippet


def test_the_limit_is_what_the_longest_suffix_leaves() -> None:
    longest = "t" * derived_ids.TESTER_ID_MAX
    assert derived_ids.TESTER_ID.fullmatch(longest)
    assert derived_ids.TESTER_ID.fullmatch(longest + "t") is None
    ids = [derived_ids.issued_id(longest, "ab" * derived_ids.ISSUED_HEX_BYTES)]
    ids += [
        derived_ids.event_id(longest, e, derived_ids.EVENT_COUNTER_MAX) for e in derived_ids.EVENTS
    ]
    assert all(submission.ID.fullmatch(i) for i in ids)
    assert max(map(len, ids)) <= submission.ID_MAX
    assert max(len(i) for i in ids) == submission.ID_MAX  # the bound is tight, not loose
    with pytest.raises(ValueError):
        derived_ids.event_id(longest, "stall", derived_ids.EVENT_COUNTER_MAX + 1)
    with pytest.raises(ValueError):
        derived_ids.event_id(longest, "made-up", 1)


def test_the_emitted_events_are_the_registry_events() -> None:
    assert findings.EVENTS == derived_ids.EVENTS


def test_a_stored_event_with_an_older_long_tester_still_counts_at_publish(tmp_path: Path) -> None:
    """The limit is on what is written. A record the earlier rule accepted still reads and counts."""
    tester = "t" * (derived_ids.TESTER_ID_MAX + 11)  # valid before the limit: ids up to 64 long
    doc = {"event": "stall", "tester": tester, "step": "run", "count": 1}
    events = tmp_path / "events"
    events.mkdir()
    (events / f"{tester}-stall-1.toml").write_bytes(render(doc, findings.SCHEMA_VERSION))
    assert findings._event_counts(events) == {"stall": 1}  # the publish reader
    with pytest.raises(Refused):  # a new write for the same tester is refused
        findings.write_event(tmp_path, "pass-1", f"{tester}-stall-2", "stall", tester, "run", 1)
