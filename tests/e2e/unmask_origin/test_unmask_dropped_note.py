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


def test_a_note_behind_the_null_key_warning_goes_and_the_warning_stays(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A composite key with one null part: the engine joins the warning and the note by a space."""
    root = tmp_path / "proj"
    root.mkdir()
    monkeypatch.chdir(root)
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("DECOY_MASK_SECRET", "ab" * 32)
    (root / "decoy.yaml").write_text("kind: decoy-project/v1\n", encoding="utf-8")
    home = root / "pipelines" / "p"
    home.mkdir(parents=True)
    parent = {"a": ["a1", "a2"], "b": ["b1", "b2"], "z": ["x1", "x2"]}
    pd.DataFrame(parent).to_csv(home / "p.csv", index=False)
    pd.DataFrame({"x": ["a1", None], "y": ["b1", "b2"]}).to_csv(home / "c.csv", index=False)

    def key(name: str) -> dict[str, object]:
        return {"name": name, "strategy": "hash", "namespace": "k", "vault": True}

    redacted = {"name": "z", "strategy": "redact", "namespace": "z", "vault": True}
    config = {
        "version": 2,
        "global_settings": {"mask_secret_ref": "env:DECOY_MASK_SECRET"},
        "sources": {t: csv_source(f"{t}.csv") for t in ("p", "c")},
        "tables": [
            {"name": "p", "columns": [key("a"), key("b"), redacted]},
            {"name": "c", "columns": [key("x"), key("y")]},
        ],
        "relationships": [
            {
                "parent": {"table": "p", "columns": ["a", "b"]},
                "children": [{"table": "c", "columns": ["x", "y"]}],
                "namespace": "k",
                "orphan_policy": "fail",
            }
        ],
        "targets": {
            t: {"type": "file", "format": "csv", "path": f"{t}.masked.csv"} for t in ("p", "c")
        },
    }
    (home / "pipeline.yaml").write_text(yaml.safe_dump(config, sort_keys=False), "utf-8")
    result = runner.invoke(app, ["run", "pipelines/p/pipeline.yaml", "--vault", "v.bin"])
    assert result.exit_code == 0, result.output
    out = root / "out" / "p"
    masked = out / (out / "LATEST").read_text("utf-8").strip() / "c.masked.csv"
    unmask = [
        "unmask",
        "pipelines/p/pipeline.yaml",
        str(masked),
        "--table",
        "c",
        "--vault",
        "v.bin",
    ]

    result = runner.invoke(app, [*unmask, "-o", "back.csv", "--json"])
    assert result.exit_code == 0, result.output
    entries = {c["column"]: c for c in json.loads(result.stdout)["columns"]}
    for name in ("x", "y"):
        assert entries[name]["left_masked"] == 0, entries[name]
        assert entries[name]["detail"].startswith("1 row(s) have a null key")
        assert DROPPED not in entries[name]["detail"]

    result = runner.invoke(app, [*unmask, "-o", "again.csv"], env={"COLUMNS": "400"})
    assert result.exit_code == 0, result.output
    said = " ".join(result.output.split())
    assert "have a null key" in said and DROPPED not in said
