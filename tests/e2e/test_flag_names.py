"""FLAG-NAMES C1: one spelling per output-flag role, every old spelling kept as an alias."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pandas as pd
import pytest
from typer.testing import CliRunner

from decoy.__main__ import app
from tests.e2e.test_subset_command import _sample_subset_config

runner = CliRunner()


def _tree(root: Path) -> list[str]:
    return sorted(str(p.relative_to(root)) for p in root.rglob("*") if p.is_file())


def test_demo_out_dir_and_dir_write_the_same_files(tmp_path: Path) -> None:
    new, old = tmp_path / "new", tmp_path / "old"
    for flag, target in (("--out-dir", new), ("--dir", old)):
        result = runner.invoke(app, ["demo", flag, str(target), "--json"])
        assert result.exit_code == 0, result.output
    assert _tree(new) and _tree(new) == _tree(old)


def test_subset_out_dir_and_output_agree(tmp_path: Path) -> None:
    cfg = _sample_subset_config(tmp_path)
    tables = []
    for flag, name in (("--out-dir", "a"), ("-o", "b")):
        target = tmp_path / name
        result = runner.invoke(app, ["subset", str(cfg), flag, str(target)])
        assert result.exit_code == 0, result.output
        tables.append(json.loads((target / "subset-manifest.json").read_text())["tables"])
    assert tables[0] == tables[1]


def test_report_fidelity_output_and_report_out_agree(tmp_path: Path) -> None:
    src, out = tmp_path / "source.csv", tmp_path / "output.csv"
    pd.DataFrame({"a": [1, 2, 3, 4]}).to_csv(src, index=False)
    pd.DataFrame({"a": [1, 2, 3, 4]}).to_csv(out, index=False)
    reports = []
    for flag, name in (("--output", "a.json"), ("-o", "b.json"), ("--report-out", "c.json")):
        target = tmp_path / name
        result = runner.invoke(app, ["report", "fidelity", str(src), str(out), flag, str(target)])
        assert result.exit_code == 0, result.output
        reports.append(json.loads(target.read_text()))
    assert reports[0]["schema_version"] == "quality-report/v1"
    assert all(set(r) == set(reports[0]) for r in reports)


@pytest.mark.parametrize(
    ("command", "spellings"),
    [
        (["demo"], ("--out-dir", "--dir")),
        (["report", "fidelity"], ("--output", "-o", "--report-out")),
        (["subset"], ("--out-dir", "--output", "-o")),
    ],
)
def test_help_rows_show_both_spellings(command: list[str], spellings: tuple[str, ...]) -> None:
    result = runner.invoke(app, [*command, "--help"], terminal_width=200)
    assert result.exit_code == 0
    rows = [
        line
        for line in result.output.splitlines()
        if re.match(r"^[│\s]*(--|-\w)", line) and spellings[0] in line
    ]
    assert rows, result.output
    for spelling in spellings:
        assert re.search(rf"(?<![\w-]){re.escape(spelling)}(?![\w-])", rows[0]), rows[0]
