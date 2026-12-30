"""`decoy ci check` drift over saved scans of one, two and three tables.

The scans are real ones (`decoy scan ... -o`). A finding names its table only when more than
one table is compared, so the report of a one-table pair does not change.
"""

from __future__ import annotations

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
def test_drift_names_the_table_that_changed(repo: Path, count: int) -> None:
    _scan(repo, _NAMES[:count], "base.json")
    _scan(repo, _NAMES[:count], "cur.json", with_email="two")
    code, report = _check(repo)
    assert code == EXIT_FINDINGS, report
    assert {f["table"] for f in report["findings"]} == {"two"}
    assert "drift.new_high_pii_field" in {f["rule_id"] for f in report["findings"]}
    sarif = _check(repo, "sarif")[1]
    results = sarif["runs"][0]["results"]
    assert results
    for result in results:
        assert result["locations"][0]["logicalLocations"] == [{"name": "two", "kind": "table"}]
    assert "(drift.d, table two)" in _check(repo, "markdown")[1]


def test_a_one_table_finding_has_no_table_member(repo: Path) -> None:
    _scan(repo, ("one",), "base.json")
    _scan(repo, ("one",), "cur.json", with_email="one")
    code, report = _check(repo)
    assert code == EXIT_FINDINGS, report
    assert all("table" not in f for f in report["findings"])


def _write_tables(repo: Path, out: str, tables: dict[str, float]) -> None:
    doc = scan_set_doc([], table="x")
    doc["tables"] = [
        scan_set_doc([{"name": "a", "pii_score": score}], table=name)["tables"][0]
        for name, score in tables.items()
    ]
    write(repo, out, json.dumps(doc))


def test_the_same_change_in_two_tables_is_two_findings(repo: Path) -> None:
    _write_tables(repo, "base.json", {"one": 0.1, "two": 0.1})
    _write_tables(repo, "cur.json", {"one": 0.9, "two": 0.9})
    code, report = _check(repo)
    assert code == EXIT_FINDINGS
    assert sorted(f["table"] for f in report["findings"]) == ["one", "two"]
    assert len({f["fingerprint"] for f in report["findings"]}) == 2


def test_the_fields_of_an_added_table_are_new_fields(repo: Path) -> None:
    _write_tables(repo, "base.json", {"one": 0.1})
    _write_tables(repo, "cur.json", {"one": 0.1, "two": 0.9})
    code, report = _check(repo)
    assert code == EXIT_FINDINGS, report
    assert [(f["rule_id"], f["table"]) for f in report["findings"]] == [
        ("drift.new_high_pii_field", "two")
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


def test_a_table_name_that_is_a_value_is_shown_by_position(repo: Path) -> None:
    _write_tables(repo, "base.json", {"one": 0.1, "qa@example.invalid": 0.1})
    _write_tables(repo, "cur.json", {"one": 0.1, "qa@example.invalid": 0.9})
    code, report = _check(repo)
    assert code == EXIT_FINDINGS
    assert [f["table"] for f in report["findings"]] == ["#2"]
    assert "example.invalid" not in json.dumps(report)
