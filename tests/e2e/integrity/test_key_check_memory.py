"""A key check that runs out of memory blocks the run: exit 4, its own code, nothing published."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
import yaml
from typer.testing import CliRunner

from decoy.__main__ import app
from tests.csv_sources import csv_source
from tests.keyed_secret import TEST_MASK_SECRET_REF, secret_env

runner = CliRunner()


def _linked(folder: Path) -> Path:
    for name in ("parents", "children"):
        (folder / f"{name}.csv").write_text("id\n1\n2\n", encoding="utf-8")
    key = {"name": "id", "strategy": "hash", "namespace": "k"}
    config = {
        "version": 2,
        "global_settings": {"seed": 3, "mask_secret_ref": TEST_MASK_SECRET_REF},
        "sources": {n: csv_source(folder / f"{n}.csv") for n in ("parents", "children")},
        "tables": [{"name": n, "columns": [dict(key)]} for n in ("parents", "children")],
        "relationships": [
            {
                "parent": {"table": "parents", "columns": ["id"]},
                "children": [{"table": "children", "columns": ["id"]}],
                "orphan_policy": "preserve",
                "namespace": "k",
            }
        ],
        "targets": {
            n: {"type": "file", "format": "csv", "path": str(folder / f"{n}.out.csv")}
            for n in ("parents", "children")
        },
    }
    path = folder / "p.yaml"
    path.write_text(yaml.safe_dump(config, sort_keys=False), encoding="utf-8")
    return path


def test_a_key_check_out_of_memory_is_findings_and_publishes_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from decoy_engine.verification.postmask import _keys

    def no_memory(*_args: object, **_kwargs: object) -> None:
        raise MemoryError

    for name, value in secret_env().items():
        monkeypatch.setenv(name, value)
    monkeypatch.setattr(_keys._Run, "_check", no_memory)

    result = runner.invoke(app, ["run", str(_linked(tmp_path)), "--no-native", "--json"])

    assert result.exit_code == 4, result.output
    assert json.loads(result.stdout)["code"] == "post_scan.check_out_of_memory"
    assert not list(tmp_path.rglob("*.out.csv"))
