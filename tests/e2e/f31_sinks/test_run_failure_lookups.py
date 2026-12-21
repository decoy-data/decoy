"""A failed run finds each surviving file by a lookup resolved from the invocation.

Rules consulted: universal, testing, cross-cutting-concerns.

Each case names an operand after a marker, checks every stream, and resolves the lookup to the
exact file with its expected content. Same-named decoy files sit elsewhere, so a leaf match alone
cannot pass.
"""

from __future__ import annotations

import json
from pathlib import Path

import pandas as pd
import yaml
from typer.testing import CliRunner

from decoy.__main__ import app
from tests.csv_sources import csv_source

MARKER = "f31marker"
runner = CliRunner()


def _leaky(tmp_path: Path, declared: Path) -> Path:
    """A masked column that leaks its source: `--check-output-enforce` ends the run with exit 4."""
    src = tmp_path / "lin.csv"
    pd.DataFrame({"code": ["AAAAA", "AAA", "BBBBB"]}).to_csv(src, index=False)
    column = {
        "name": "code",
        "strategy": "truncate",
        "provider": "person_email",
        "namespace": "ns",
        "provider_config": {"length": 3},
    }
    cfg = {
        "version": 2,
        "global_settings": {"seed": 7},
        "sources": {"t": csv_source(src)},
        "tables": [{"name": "t", "columns": [column]}],
        "targets": {"t": {"type": "file", "format": "csv", "path": str(declared)}},
    }
    path = tmp_path / f"{MARKER}_leaky.yaml"
    path.write_text(yaml.dump(cfg), encoding="utf-8")
    return path


def test_an_absolute_target_is_found_by_table_not_by_its_leaf(tmp_path: Path) -> None:
    declared = tmp_path / f"{MARKER}_dir" / "lout.csv"
    cfg = _leaky(tmp_path, declared)
    for decoy in (tmp_path / "lout.csv", tmp_path / "elsewhere" / "lout.csv"):
        decoy.parent.mkdir(exist_ok=True)
        decoy.write_text("decoy\n", encoding="utf-8")
    result = runner.invoke(app, ["run", str(cfg), "--json", "--check-output-enforce"])
    assert result.exit_code == 4, result.output
    body = json.loads(result.stdout)
    where = {"kind": "target", "table": "t", "root": "declared_target"}
    assert body.get("outputs") == [{"table": "t", "path": "lout.csv", "location": where}], body
    assert "output_dir" not in body and "output_location" not in body
    for text in (result.stdout, result.stderr):
        assert MARKER not in text.lower()
    # The lookup resolves from the caller's config straight to the declared file.
    resolved = Path(yaml.safe_load(cfg.read_text())["targets"][where["table"]]["path"])
    assert resolved == declared
    assert resolved.read_text(encoding="utf-8").splitlines()[0] == '"code"'
    assert (tmp_path / "lout.csv").read_text(encoding="utf-8") == "decoy\n"
