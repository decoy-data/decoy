"""A `derived_aggregate` over a column it cannot calculate with is refused, with the next step."""

from __future__ import annotations

from pathlib import Path

import yaml
from typer.testing import CliRunner

from decoy.__main__ import app

runner = CliRunner()


def test_a_sum_over_text_is_refused_by_the_run_and_says_what_to_give_it(tmp_path: Path) -> None:
    config = {
        "version": 2,
        "global_settings": {"seed": 3},
        "tables": [
            {
                "name": "orders",
                "row_count": 3,
                "generate_columns": [
                    {"name": "label", "type": "categorical", "categories": ["a", "b"]},
                    {"name": "total", "type": "derived_aggregate", "op": "sum", "column": "label"},
                ],
            }
        ],
        "targets": {"orders": {"type": "file", "format": "csv", "path": str(tmp_path / "out.csv")}},
    }
    path = tmp_path / "p.yaml"
    path.write_text(yaml.safe_dump(config, sort_keys=False), encoding="utf-8")

    result = runner.invoke(app, ["run", str(path)])

    text = " ".join(result.output.split())
    assert result.exit_code == 1, result.output
    assert "cannot calculate with" in text
    assert "give the source column numbers" in text
    assert "rerun with --verbose" not in text
    assert not (tmp_path / "out.csv").exists()
