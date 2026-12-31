"""An evidence entry leaves out a layout whose column name holds a URL with a password."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
import yaml
from typer.testing import CliRunner

from decoy.__main__ import app
from decoy.cli.evidence import build_manifest
from decoy.cli.io import DECOY_DIR
from decoy.cli.library import open_library
from tests.e2e.delivery_sink._support import project, run

runner = CliRunner()
CANARY = "CANARY7Q"
NAME = f"source https://user:{CANARY}@host/x"


def _layout(name: str) -> dict:
    return {
        "columns": [
            {"name": "code", "start": 0, "width": 4},
            {"name": name, "start": 4, "width": 4},
        ]
    }


@pytest.mark.parametrize("side", ["sources", "targets"])
@pytest.mark.parametrize(("name", "kept"), [(NAME, False), ("plain name", True)])
def test_the_layout_is_recorded_only_with_names_that_can_be_shown(
    tmp_path: Path, side: str, name: str, kept: bool
) -> None:
    pipeline = tmp_path / "p.yaml"
    pipeline.write_text("version: 2\n", encoding="utf-8")
    data = tmp_path / "data.dat"
    data.write_text("a   b   \n", encoding="utf-8")
    entry = {"type": "file", "path": str(data), "format": "fixed_width", "layout": _layout(name)}

    manifest = build_manifest(
        pipeline_path=pipeline,
        config_dict={side: {"t": entry}},
        run_result={},
        cli_version="1",
        engine_version="1",
    )

    group = "input_fingerprints" if side == "sources" else "output_fingerprints"
    written = manifest[group]["t"]
    assert written["format"] == "fixed_width"
    assert written.get("layout") == (_layout(name) if kept else None)
    assert (CANARY in json.dumps(manifest)) is False


def test_a_run_records_no_layout_with_a_password_and_its_file_verifies_and_diffs(
    tmp_path: Path,
) -> None:
    """The column lists of the file hold column names as they are declared; the input entry,
    which this layout rule is for, holds none."""
    root, yml = project(tmp_path, tables=1)
    source = root / "in1.dat"
    source.write_text("a   x   \nb   y   \n", encoding="utf-8")
    config = yaml.safe_load(yml.read_text(encoding="utf-8"))
    config["sources"]["t1"] = {
        "type": "file",
        "path": str(source),
        "format": "fixed_width",
        "layout": _layout(NAME),
    }
    config["tables"][0]["columns"].append({"name": NAME, "strategy": "redact"})
    yml.write_text(yaml.safe_dump(config), encoding="utf-8")
    out = tmp_path / "evidence.json"

    result = run(yml, "--evidence-out", str(out))

    assert result.exit_code == 0, result.output
    inputs = json.loads(out.read_text(encoding="utf-8"))["input_fingerprints"]
    assert CANARY not in json.dumps(inputs)
    entry = inputs["t1"]
    assert entry["format"] == "fixed_width" and "layout" not in entry
    library = open_library(root / DECOY_DIR)
    (row,) = library.rows(kind="evidence")
    assert CANARY not in json.dumps(library.get(row.id).raw["payload"]["input_fingerprints"])
    checked = runner.invoke(app, ["report", "verify", str(out), "--project", str(root)])
    assert checked.exit_code == 0, checked.output
    compared = runner.invoke(app, ["report", "diff", str(out), str(out), "--project", str(root)])
    assert compared.exit_code == 0, compared.output
