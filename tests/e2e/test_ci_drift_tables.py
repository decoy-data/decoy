"""`decoy ci check` drift over saved scans of one, two and three tables.

The scans are real ones (`decoy scan ... -o`). A finding says which table, by its place in the
current scan, only when more than one table is compared, so the report of a one-table pair does
not change. No table name reaches the report.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import pytest

from decoy.cli.exit_codes import EXIT_FINDINGS, EXIT_INPUT, EXIT_OK
from tests.ci_support import (
    MANIFEST_NAME,
    ci_check,
    ci_manifest,
    make_repo,
    parse_stdout,
    run_decoy,
    write,
    write_clean_pipeline,
)
from tests.scan_docs import scan_set_doc

_NAMES = ("one", "two", "three")
_DRIFT = "  drift:\n    - {id: d, baseline: base.json, current: cur.json}\n"
_BLOCKING = "  drift:\n    - {id: d, baseline: base.json, current: cur.json, blocking: true}\n"


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    root = make_repo(tmp_path / "repo")
    write_clean_pipeline(root)
    write(root, MANIFEST_NAME, ci_manifest(validation=False, extra_checks=_DRIFT))
    return root


def _scan(repo: Path, names: tuple[str, ...], out: str, *, with_email: str | None = None) -> None:
    for name in names:
        extra = ",email" if name == with_email else ""
        cell = ",ann@example.invalid" if name == with_email else ""
        rows = "".join(f"{i}{cell}\n" for i in range(20))
        write(repo, f"{name}.csv", f"id{extra}\n{rows}")
    files = [f"{name}.csv" for name in names]
    proc = run_decoy(["scan", *files, "--has-header", "-o", out, "-q"], repo)
    assert proc.returncode == EXIT_OK, proc.stderr


def _check(repo: Path, fmt: str = "json") -> tuple[int, Any]:
    proc = ci_check(repo, "--format", fmt)
    if fmt == "markdown":
        return proc.returncode, proc.stdout
    return proc.returncode, parse_stdout(proc)


@pytest.mark.parametrize("count", [1, 2, 3])
def test_a_scan_compared_with_its_own_copy_has_no_drift(repo: Path, count: int) -> None:
    _scan(repo, _NAMES[:count], "base.json")
    write(repo, "cur.json", (repo / "base.json").read_text(encoding="utf-8"))
    code, report = _check(repo)
    assert code == EXIT_OK, report
    assert report["checks"][0]["status"] == "ok"
    assert report["findings"] == []


@pytest.mark.parametrize("count", [2, 3])
def test_drift_says_which_table_changed(repo: Path, count: int) -> None:
    _scan(repo, _NAMES[:count], "base.json")
    _scan(repo, _NAMES[:count], "cur.json", with_email="two")
    code, report = _check(repo)
    assert code == EXIT_FINDINGS, report
    assert {f["table"] for f in report["findings"]} == {"#2"}
    assert "drift.new_high_pii_field" in {f["rule_id"] for f in report["findings"]}
    sarif = _check(repo, "sarif")[1]
    results = sarif["runs"][0]["results"]
    assert results
    for result in results:
        assert result["locations"][0]["logicalLocations"] == [{"name": "#2", "kind": "table"}]
    assert "(drift.d, table #2)" in _check(repo, "markdown")[1]


def test_a_one_table_finding_has_no_table_member(repo: Path) -> None:
    _scan(repo, ("one",), "base.json")
    _scan(repo, ("one",), "cur.json", with_email="one")
    code, report = _check(repo)
    assert code == EXIT_FINDINGS, report
    assert all("table" not in f for f in report["findings"])


def _write_tables(
    repo: Path, out: str, tables: dict[str, float], risk: dict[str, float] | None = None
) -> None:
    doc = scan_set_doc([], table="x")
    doc["tables"] = [
        scan_set_doc(
            [{"name": "a", "pii_score": score}],
            table=name,
            reid_risk_score=(risk or {}).get(name),
        )["tables"][0]
        for name, score in tables.items()
    ]
    write(repo, out, json.dumps(doc))


def test_the_same_change_in_two_tables_is_two_findings(repo: Path) -> None:
    _write_tables(repo, "base.json", {"one": 0.1, "two": 0.1})
    _write_tables(repo, "cur.json", {"one": 0.9, "two": 0.9})
    code, report = _check(repo)
    assert code == EXIT_FINDINGS
    assert sorted(f["table"] for f in report["findings"]) == ["#1", "#2"]
    assert len({f["fingerprint"] for f in report["findings"]}) == 2


def test_the_fields_of_an_added_table_are_new_fields(repo: Path) -> None:
    _write_tables(repo, "base.json", {"one": 0.1})
    _write_tables(repo, "cur.json", {"one": 0.1, "two": 0.9})
    code, report = _check(repo)
    assert code == EXIT_FINDINGS, report
    assert [(f["rule_id"], f["table"]) for f in report["findings"]] == [
        ("drift.new_high_pii_field", "#2")
    ]


def test_a_removed_table_is_not_drift(repo: Path) -> None:
    _write_tables(repo, "base.json", {"one": 0.1, "two": 0.9})
    _write_tables(repo, "cur.json", {"one": 0.1})
    code, report = _check(repo)
    assert code == EXIT_OK, report
    assert report["findings"] == []


@pytest.mark.parametrize(
    ("old", "new"),
    [({"one": 0.1, "two": 0.1}, {"three": 0.1, "four": 0.1}), ({}, {}), ({"one": 0.1}, {})],
    ids=["no-shared-table", "no-table", "current-empty"],
)
def test_scans_that_cannot_be_paired_stay_unreadable(
    repo: Path, old: dict[str, float], new: dict[str, float]
) -> None:
    _write_tables(repo, "base.json", old)
    _write_tables(repo, "cur.json", new)
    code, report = _check(repo)
    assert code == EXIT_INPUT, report
    assert report["checks"][0]["reason_code"] == "ci.drift_unreadable"


def test_two_single_tables_compare_whatever_they_are_called(repo: Path) -> None:
    _write_tables(repo, "base.json", {"old_name": 0.1})
    _write_tables(repo, "cur.json", {"new_name": 0.9})
    code, report = _check(repo)
    assert code == EXIT_FINDINGS
    assert [f["rule_id"] for f in report["findings"]] == ["drift.pii_bucket_increased"]


_PRIVATE_NAMES = ("jane_doe", "sk_live_4f9a8b7c6d5e4f3a", "qa@example.invalid")


@pytest.mark.parametrize("fmt", ["json", "sarif", "markdown"])
def test_a_table_name_reaches_no_output(repo: Path, fmt: str) -> None:
    _write_tables(repo, "base.json", dict.fromkeys(_PRIVATE_NAMES, 0.1))
    _write_tables(repo, "cur.json", dict.fromkeys(_PRIVATE_NAMES, 0.9))
    proc = ci_check(repo, "--format", fmt)
    assert proc.returncode == EXIT_FINDINGS, proc.stderr
    assert "#3" in proc.stdout
    for name in _PRIVATE_NAMES:
        assert name not in proc.stdout + proc.stderr


def test_the_fingerprint_is_not_made_from_the_table_name(repo: Path) -> None:
    """A hash of a name can be tested against a list of names, so it takes the position."""
    seen = []
    for second in ("jane_doe", "john_roe"):
        _write_tables(repo, "base.json", {"one": 0.1, second: 0.1})
        _write_tables(repo, "cur.json", {"one": 0.1, second: 0.9})
        seen.append([f["fingerprint"] for f in _check(repo)[1]["findings"]])
    assert seen[0] == seen[1]


def test_a_current_scan_of_one_table_has_no_table_member(repo: Path) -> None:
    _write_tables(repo, "base.json", {"one": 0.1, "two": 0.1})
    _write_tables(repo, "cur.json", {"two": 0.9})
    code, report = _check(repo)
    assert code == EXIT_FINDINGS, report
    assert [f["rule_id"] for f in report["findings"]] == ["drift.pii_bucket_increased"]
    assert "table" not in report["findings"][0]


def test_every_output_spells_the_place_the_same_way(repo: Path) -> None:
    _write_tables(repo, "base.json", {"one": 0.1, "two": 0.1})
    _write_tables(repo, "cur.json", {"one": 0.1, "two": 0.9})
    [found] = _check(repo)[1]["findings"]
    assert found["table"] == "#2"
    hashed = "\x1f".join((found["rule_id"], "cur.json", found["table"]))
    assert found["fingerprint"] == hashlib.sha256(hashed.encode()).hexdigest()
    [result] = _check(repo, "sarif")[1]["runs"][0]["results"]
    assert result["locations"][0]["logicalLocations"][0]["name"] == found["table"]
    assert f"table {found['table']}" in _check(repo, "markdown")[1]


def test_the_fingerprint_names_a_rule_at_a_position(repo: Path) -> None:
    """Two tables that trigger one rule and change places give the same two fingerprints."""
    seen = []
    for order in (("one", "two"), ("two", "one")):
        _write_tables(repo, "base.json", dict.fromkeys(order, 0.1))
        _write_tables(repo, "cur.json", dict.fromkeys(order, 0.9))
        seen.append({f["table"]: f["fingerprint"] for f in _check(repo)[1]["findings"]})
    assert seen[0] == seen[1]
    assert sorted(seen[0]) == ["#1", "#2"]


_ROSE = "ci.drift_risk_score_rose"


@pytest.mark.parametrize(
    ("names", "note"),
    [
        (("one",), {"note_id": _ROSE, "check_id": "drift.d"}),
        (("one", "two"), {"note_id": _ROSE, "check_id": "drift.d", "table": "#2"}),
    ],
    ids=["one-table", "second-of-two"],
)
def test_a_higher_risk_score_alone_is_noted_and_does_not_fail(
    repo: Path, names: tuple[str, ...], note: dict[str, str]
) -> None:
    scores = dict.fromkeys(names, 0.1)
    low = dict.fromkeys(names, 25.0)
    _write_tables(repo, "base.json", scores, low)
    _write_tables(repo, "cur.json", scores, {**low, names[-1]: 50.0})
    write(repo, MANIFEST_NAME, ci_manifest(validation=False, extra_checks=_BLOCKING))
    code, report = _check(repo)
    assert code == EXIT_OK, report
    assert report["notes"] == [note]
    assert report["findings"] == []
    assert (report["checks"][0]["status"], report["checks"][0]["finding_count"]) == ("ok", 0)
    sarif = _check(repo, "sarif")[1]
    assert sarif["runs"][0]["results"] == []
    assert _ROSE not in json.dumps(sarif)
    text = _check(repo, "markdown")[1]
    assert "risk score rose" in text
    assert ("(drift.d, table #2)" if len(names) > 1 else "(drift.d)") in text
    assert "50" not in json.dumps(report["notes"])


@pytest.mark.parametrize("new_score", [25.0, 10.0], ids=["same", "lower"])
def test_a_risk_score_that_does_not_rise_is_not_noted(repo: Path, new_score: float) -> None:
    _write_tables(repo, "base.json", {"one": 0.1}, {"one": 25.0})
    _write_tables(repo, "cur.json", {"one": 0.1}, {"one": new_score})
    assert _check(repo)[1]["notes"] == []


@pytest.mark.parametrize("risen", [("a",), ("b",), ("a", "b")], ids=["first", "second", "both"])
def test_each_check_keeps_its_own_risk_note(repo: Path, risen: tuple[str, ...]) -> None:
    """The same table place rises in the first check, the second or both."""
    scores = {"one": 0.1, "two": 0.1}
    low = {"one": 25.0, "two": 25.0}
    for check in ("a", "b"):
        _write_tables(repo, f"{check}-base.json", scores, low)
        new = {**low, "two": 50.0} if check in risen else low
        _write_tables(repo, f"{check}-cur.json", scores, new)
    pairs = "".join(
        f"    - {{id: {c}, baseline: {c}-base.json, current: {c}-cur.json, blocking: true}}\n"
        for c in ("a", "b")
    )
    write(repo, MANIFEST_NAME, ci_manifest(validation=False, extra_checks=f"  drift:\n{pairs}"))
    code, report = _check(repo)
    assert code == EXIT_OK, report
    assert report["findings"] == []
    assert report["notes"] == [
        {"note_id": _ROSE, "check_id": f"drift.{c}", "table": "#2"} for c in risen
    ]
    assert _check(repo, "sarif")[1]["runs"][0]["results"] == []
    text = _check(repo, "markdown")[1]
    for check in ("a", "b"):
        assert (f"(drift.{check}, table #2)" in text) == (check in risen)
