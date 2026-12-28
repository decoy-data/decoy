"""The `Next:` commands of `scan` carry the user's names through the one writer."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from decoy import _shell_args
from decoy.__main__ import app
from tests.scan_docs import scan_set_doc

runner = CliRunner(env={"COLUMNS": "400"})


@pytest.fixture(autouse=True)
def _folder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)


def _scan_file(name: str, field: str) -> str:
    fields = [{"name": field, "pii_score": 0.9, "detector_hits": ["email"]}]
    Path(name).write_text(json.dumps(scan_set_doc(fields, table="t")), encoding="utf-8")
    return name


def _next(args: list[str]) -> str:
    result = runner.invoke(app, args)
    assert result.exit_code == 0, result.output
    (line,) = [line for line in result.output.splitlines() if "Next:" in line]
    return line.split("Next:", 1)[1].strip(" \u2502|")


@pytest.mark.parametrize(
    ("windows", "scan", "field", "shown_scan", "shown_field"),
    [
        (False, "my scan.json", "e mail", "'my scan.json'", "'e mail'"),
        (True, "my scan.json", "e mail", '"my scan.json"', '"e mail"'),
        (True, "$(x).json", "%PATH%", "<your-file>", "<field>"),
    ],
)
def test_scan_fields_and_show_print_one_argument_per_name(
    monkeypatch: pytest.MonkeyPatch,
    windows: bool,
    scan: str,
    field: str,
    shown_scan: str,
    shown_field: str,
) -> None:
    monkeypatch.setattr(_shell_args, "_WINDOWS", windows)
    _scan_file(scan, field)
    assert _next(["scan", "fields", scan]) == f"decoy scan show {shown_scan} {shown_field}"
    assert _next(["scan", "show", scan, field]) == f"decoy scan fields {shown_scan}"


@pytest.mark.parametrize(
    ("windows", "scan", "shown"),
    [(False, "my new.json", "'my new.json' 'e mail'"), (True, "a!.json", '<your-file> "e mail"')],
)
def test_scan_diff_prints_one_argument_per_name(
    monkeypatch: pytest.MonkeyPatch, windows: bool, scan: str, shown: str
) -> None:
    monkeypatch.setattr(_shell_args, "_WINDOWS", windows)
    Path("old.json").write_text(json.dumps(scan_set_doc([], table="t")), encoding="utf-8")
    _scan_file(scan, "e mail")
    assert _next(["scan", "diff", "old.json", scan]) == f"decoy scan show {shown}"


@pytest.mark.parametrize(
    ("windows", "source", "shown"),
    [(False, "my people.csv", "'my people.csv'"), (True, "$(x).csv", "<your-file>")],
)
def test_scan_of_a_file_prints_its_name_and_the_saved_path_as_one_argument(
    monkeypatch: pytest.MonkeyPatch, windows: bool, source: str, shown: str
) -> None:
    monkeypatch.setattr(_shell_args, "_WINDOWS", windows)
    Path(source).write_text("note\nalpha\nbeta\n", encoding="utf-8")
    assert _next(["scan", source, "--has-header"]).startswith(f"decoy scan {shown} ")
    saved = source.replace(".csv", ".json")
    expected = shown.replace(".csv", ".json")
    assert _next(["scan", source, "--has-header", "-o", saved]).endswith(
        f"decoy scan fields {expected}"
    )
