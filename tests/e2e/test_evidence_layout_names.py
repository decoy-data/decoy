"""A password inside a column name of a fixed-width layout is in no evidence byte."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
import yaml
from typer.testing import CliRunner

from decoy.__main__ import app
from decoy.cli.io import DECOY_DIR
from decoy.cli.library import open_library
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
