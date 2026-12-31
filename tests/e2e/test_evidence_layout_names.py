"""A password inside a column name of a fixed-width layout is in no evidence byte."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml
from typer.testing import CliRunner

from decoy.__main__ import app
from decoy.cli.evidence import build_manifest, manifest_hash_ok
from decoy.cli.io import DECOY_DIR
from decoy.cli.library import open_library
from decoy.cli.manifest import shown_manifest
from tests.e2e.delivery_sink._support import project, run

runner = CliRunner()
CANARY = "CANARY7Q"
NAME = f"source https://user:{CANARY}@host/x"
SHOWN = "source https://host"


def _config(root: Path, yml: Path, side: str) -> None:
    """Give one table a fixed-width source or target whose only column is `NAME`."""
    source = root / "in1.dat"
    source.write_text("a   \nb   \n", encoding="utf-8")
    config = yaml.safe_load(yml.read_text(encoding="utf-8"))
    layout = {"columns": [{"name": NAME, "start": 0, "width": 4}]}
    config["sources"]["t1"] = {
        "type": "file",
        "path": str(source),
        "format": "fixed_width",
        "layout": layout,
    }
    config["tables"][0]["columns"] = [{"name": NAME, "strategy": "redact"}]
    if side == "target":
        config["targets"]["t1"] = {
            "type": "file",
            "path": "t1.dat",
            "format": "fixed_width",
            "layout": {"columns": [{"name": NAME, "start": 0, "width": 8}]},
        }
    yml.write_text(yaml.safe_dump(config), encoding="utf-8")


@pytest.mark.parametrize("side", ["source", "target"])
def test_no_password_reaches_the_evidence_file_or_its_record(tmp_path: Path, side: str) -> None:
    root, yml = project(tmp_path, tables=1)
    _config(root, yml, side)
    out = tmp_path / "evidence.json"

    result = run(yml, "--evidence-out", str(out))

    assert result.exit_code == 0, result.output
    assert CANARY.encode() not in out.read_bytes()
    manifest = json.loads(out.read_text(encoding="utf-8"))
    group = "input_fingerprints" if side == "source" else "output_fingerprints"
    assert manifest[group]["t1"]["layout"]["columns"][0]["name"] == SHOWN
    library = open_library(root / DECOY_DIR)
    (row,) = library.rows(kind="evidence")
    assert CANARY not in json.dumps(library.get(row.id).raw)
    checked = runner.invoke(app, ["report", "verify", str(out), "--project", str(root)])
    assert checked.exit_code == 0, checked.output
    assert CANARY not in checked.output


def test_no_password_in_any_name_or_text_of_a_manifest(tmp_path: Path) -> None:
    """Table names, warning columns and details of both kinds, and timings, as keys and values."""
    pipeline = tmp_path / "p.yaml"
    pipeline.write_text("version: 2\n", encoding="utf-8")
    source = tmp_path / "in.csv"
    source.write_text("a\n1\n", encoding="utf-8")
    config = {
        "sources": {NAME: {"type": "file", "path": str(source), "format": "csv"}},
        "tables": [{"name": NAME, "columns": [{"name": "a", "strategy": "redact"}]}],
        "targets": {NAME: {"type": "file", "path": str(tmp_path / "out.csv"), "format": "csv"}},
    }
    typed = SimpleNamespace(code="orphan_fk", provider=None, column=NAME, detail={NAME: [NAME]})

    manifest = build_manifest(
        pipeline_path=pipeline,
        config_dict=config,
        run_result={"row_counts": {NAME: 1}},
        cli_version="1",
        engine_version="1",
        engine_warnings=[typed],
        warnings=[{"code": "undeclared_output_columns", "detail": {"columns": [NAME]}}, NAME],
        timings=[{"strategy_type": "redact", "column": NAME}],
    )

    assert CANARY not in json.dumps(manifest)
    assert list(manifest["input_fingerprints"]) == [SHOWN]
    assert manifest["row_counts"] == {SHOWN: 1}
    assert manifest["input_fingerprints"][SHOWN]["path"] == str(source)
    assert manifest_hash_ok(manifest)


def test_a_manifest_with_no_location_in_a_name_is_unchanged(tmp_path: Path) -> None:
    _, yml = project(tmp_path, tables=2)
    out = tmp_path / "evidence.json"
    assert run(yml, "--evidence-out", str(out)).exit_code == 0

    written = out.read_bytes()

    assert json.dumps(shown_manifest(json.loads(written)), indent=2).encode() == written


def test_a_recorded_path_is_not_rewritten(tmp_path: Path) -> None:
    """A folder that reads like a location keeps the path the run recorded, so verify finds it."""
    odd = "a//user:pw@host/x.csv"
    manifest = {
        "pipeline_path": odd,
        "input_fingerprints": {"t": {"path": odd}},
        "output_fingerprints": {"t": {"path": odd}},
    }

    assert shown_manifest(manifest) == manifest
