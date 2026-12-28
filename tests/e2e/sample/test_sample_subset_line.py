"""The `subset:` summary line of a sample run appears only when the pipeline has a subset."""

from __future__ import annotations

import json
from pathlib import Path

from tests.e2e.sample._support import home_env, project, rewrite, run, single_table


def test_a_sample_without_a_subset_prints_no_subset_line(tmp_path: Path, monkeypatch) -> None:
    home_env(monkeypatch, tmp_path / "home")
    _root, yml = single_table(tmp_path, "csv")

    result = run(yml, "--sample", "2", "--no-native")

    assert result.exit_code == 0, result.output
    assert "subset:" not in result.output


def test_a_linked_sample_without_a_subset_prints_no_subset_line(
    tmp_path: Path, monkeypatch
) -> None:
    home_env(monkeypatch, tmp_path / "home")
    _root, yml = project(tmp_path)

    result = run(yml, "--sample", "2", "--no-native")

    assert result.exit_code == 0, result.output
    assert "subset:" not in result.output


def test_a_sample_of_a_pipeline_with_a_subset_keeps_the_line(tmp_path: Path, monkeypatch) -> None:
    home_env(monkeypatch, tmp_path / "home")
    _root, yml = project(tmp_path)
    seed = {"table": "children", "mode": "sample", "key_columns": ["oid"], "fraction": 0.25}
    rewrite(yml, subset={"seeds": [seed]})

    result = run(yml, "--sample", "2", "--no-native")

    assert result.exit_code == 0, result.output
    assert "subset: kept " in result.output


def test_json_keeps_the_sample_record_of_a_pipeline_without_a_subset(
    tmp_path: Path, monkeypatch
) -> None:
    """Kept on purpose: `subset.sample` is the one JSON record of what a sample took."""
    home_env(monkeypatch, tmp_path / "home")
    _root, yml = single_table(tmp_path, "csv")

    result = run(yml, "--sample", "2", "--no-native", "--json")

    assert result.exit_code == 0, result.output
    assert json.loads(result.stdout)["subset"]["sample"]["head_tables"] == {"people": 2}
