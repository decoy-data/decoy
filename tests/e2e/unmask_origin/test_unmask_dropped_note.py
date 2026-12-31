"""The vault's dropped-key total is not said of a column that lost no value."""

from __future__ import annotations

import json
from pathlib import Path

import pandas as pd
import pytest
import yaml
from typer.testing import CliRunner

from decoy.__main__ import app
from tests.csv_sources import csv_source

runner = CliRunner()
DROPPED = "vault dropped"


def test_only_a_column_with_masked_values_left_names_the_dropped_keys(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`b` is redacted to one masked value for two sources, so the vault drops that key."""
    root = tmp_path / "proj"
    root.mkdir()
    monkeypatch.chdir(root)
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("DECOY_MASK_SECRET", "ab" * 32)
    (root / "decoy.yaml").write_text("kind: decoy-project/v1\n", encoding="utf-8")
    home = root / "pipelines" / "p"
    home.mkdir(parents=True)
    pd.DataFrame({"a": ["u1", "u2"], "b": ["x1", "x2"]}).to_csv(home / "t.csv", index=False)
    columns = [
        {"name": "a", "strategy": "hash", "namespace": "a", "vault": True},
        {"name": "b", "strategy": "redact", "namespace": "b", "vault": True},
    ]
    config = {
        "version": 2,
        "global_settings": {"mask_secret_ref": "env:DECOY_MASK_SECRET"},
        "sources": {"t": csv_source("t.csv")},
        "tables": [{"name": "t", "columns": columns}],
        "targets": {"t": {"type": "file", "format": "csv", "path": "t.masked.csv"}},
    }
    (home / "pipeline.yaml").write_text(yaml.safe_dump(config, sort_keys=False), "utf-8")
    result = runner.invoke(app, ["run", "pipelines/p/pipeline.yaml", "--vault", "v.bin"])
    assert result.exit_code == 0, result.output
    out = root / "out" / "p"
    masked = out / (out / "LATEST").read_text("utf-8").strip() / "t.masked.csv"
    unmask = ["unmask", "pipelines/p/pipeline.yaml", str(masked), "--vault", "v.bin"]

    result = runner.invoke(app, [*unmask, "-o", "back.csv", "--json"])
    assert result.exit_code == 0, result.output
    details = {c["column"]: c["detail"] for c in json.loads(result.stdout)["columns"]}
    assert DROPPED not in details["a"]
    assert DROPPED in details["b"]

    result = runner.invoke(app, [*unmask, "-o", "again.csv"], env={"COLUMNS": "300"})
    assert result.exit_code == 0, result.output
    assert " ".join(result.output.split()).count(DROPPED) == 1
