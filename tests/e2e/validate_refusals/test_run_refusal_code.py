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
    fit = decoy("fit", "--has-header", tmp_path / "cat.csv", "--output", tmp_path / "cat.json")
    assert fit.exit_code == 0, fit.output
    (tmp_path / "gen.yaml").write_text(_CONFIG, encoding="utf-8")

    result = decoy("run", tmp_path / "gen.yaml", "--mode", "generate", "--no-native")

    assert result.exit_code == 1, result.output
    text = " ".join(result.output.split())
    assert "error: [statistical_real_categories_not_allowed] 1 error(s)" in text
    assert ".." not in text.split("first:")[1]


def test_a_snapshot_with_malformed_stats_says_how_to_get_a_new_one(tmp_path: Path) -> None:
    import json

    (tmp_path / "num.csv").write_text("n\n" + "\n".join(str(i % 50) for i in range(500)) + "\n")
    fit = decoy("fit", "--has-header", tmp_path / "num.csv", "--output", tmp_path / "num.json")
    assert fit.exit_code == 0, fit.output
    snapshot = json.loads((tmp_path / "num.json").read_text(encoding="utf-8"))
    snapshot["columns"]["n"]["stats"] = [1, 2]
    (tmp_path / "bad.json").write_text(json.dumps(snapshot), encoding="utf-8")
    config = _CONFIG.replace("state", "n").replace("cat.json", "bad.json")
    (tmp_path / "gen.yaml").write_text(config, encoding="utf-8")

    refused = decoy("run", tmp_path / "gen.yaml", "--mode", "generate", "--no-native")

    text = " ".join(refused.output.split())
    assert refused.exit_code == 1, refused.output
    assert "statistical_snapshot_schema_mismatch" in text
    assert "Run `decoy fit` again and point `snapshot_file` at the new file" in text
    # The advice is followed as written: a new snapshot, the config pointed at it.
    (tmp_path / "gen.yaml").write_text(config.replace("bad.json", "num.json"), encoding="utf-8")
    assert decoy("validate", tmp_path / "gen.yaml").exit_code == 0
