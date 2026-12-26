"""The plain-text pre-run refusal of `decoy run` carries the reason code and one period.

Mutation: dropping the code, or the period rule, turns this red.
"""

from __future__ import annotations

from pathlib import Path

from tests.e2e.validate_refusals._project import decoy

_CONFIG = """\
version: 2
global_settings: {seed: 1}
tables:
  - name: g
    row_count: 5
    generate_columns:
      - {name: state, type: statistical, snapshot_file: cat.json}
targets:
  g: {type: file, format: csv, path: g.csv}
"""


def test_the_refusal_names_the_code(tmp_path: Path) -> None:
    (tmp_path / "cat.csv").write_text("state\n" + "TX\nCA\nNY\n" * 100, encoding="utf-8")
    fit = decoy("fit", tmp_path / "cat.csv", "--text", "state", "--output", tmp_path / "cat.json")
    assert fit.exit_code == 0, fit.output
    (tmp_path / "gen.yaml").write_text(_CONFIG, encoding="utf-8")

    result = decoy("run", tmp_path / "gen.yaml", "--mode", "generate", "--no-native")

    assert result.exit_code == 1, result.output
    text = " ".join(result.output.split())
    assert "error: [statistical_real_categories_not_allowed] 1 error(s)" in text
    assert ".." not in text.split("first:")[1]
