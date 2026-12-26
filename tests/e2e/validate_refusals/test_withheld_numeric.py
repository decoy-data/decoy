"""A `statistical` column on a withheld numeric column warns that its draw is flat.

A default `decoy fit` keeps one coarse range for a column it flags, so the generated values
spread evenly over it. `--include-values` keeps the shape, and then there is no warning.

Mutation: dropping the check turns the first test red; warning on any numeric column turns the
second red.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from tests.e2e.validate_refusals._project import decoy

CODE = "statistical_numeric_range_only"

_CONFIG = """\
version: 2
global_settings: {seed: 1}
tables:
  - name: g
    row_count: 20
    generate_columns:
      - {name: ssn, type: statistical, snapshot_file: num.json}
targets:
  g: {type: file, format: csv, path: g.csv}
"""


@pytest.mark.parametrize(("flags", "warns"), [([], True), (["--include-values"], False)])
def test_the_warning_follows_the_withholding(tmp_path: Path, flags: list[str], warns: bool) -> None:
    rows = "".join(f"{100000000 + i * 7919}\n" for i in range(200))
    (tmp_path / "num.csv").write_text("ssn\n" + rows, encoding="utf-8")
    fit = decoy(
        "fit", tmp_path / "num.csv", "--integer", "ssn", "--output", tmp_path / "num.json", *flags
    )
    assert fit.exit_code == 0, fit.output
    (tmp_path / "gen.yaml").write_text(_CONFIG, encoding="utf-8")

    result = decoy("validate", tmp_path / "gen.yaml", "--json")

    assert result.exit_code == 0, result.output
    found = [m for m in json.loads(result.stdout)["messages"] if m["code"] == CODE]
    assert bool(found) is warns
    assert all(m["severity"] == "warning" for m in found)


def test_a_snapshot_with_a_malformed_withheld_list_still_validates(tmp_path: Path) -> None:
    rows = "".join(f"{100000000 + i * 7919}\n" for i in range(200))
    (tmp_path / "num.csv").write_text("ssn\n" + rows, encoding="utf-8")
    fit = decoy("fit", tmp_path / "num.csv", "--integer", "ssn", "--output", tmp_path / "num.json")
    assert fit.exit_code == 0, fit.output
    snapshot = json.loads((tmp_path / "num.json").read_text(encoding="utf-8"))
    snapshot["redacted_columns"] = 1
    (tmp_path / "num.json").write_text(json.dumps(snapshot), encoding="utf-8")
    (tmp_path / "gen.yaml").write_text(_CONFIG, encoding="utf-8")

    result = decoy("validate", tmp_path / "gen.yaml", "--json")

    assert result.exit_code == 0, result.output
    assert CODE not in [m["code"] for m in json.loads(result.stdout)["messages"]]
