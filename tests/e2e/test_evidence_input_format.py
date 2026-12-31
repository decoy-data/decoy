"""An input entry of an evidence file says its format, and a fixed-width layout, as an output
entry does."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
import yaml

from decoy.cli._sources import with_source_formats
from tests.e2e.delivery_sink._support import project, run

LAYOUT = {"columns": [{"name": "code", "start": 0, "width": 4}]}


def _inputs(tmp_path: Path, yml: Path) -> dict:
    out = tmp_path / "evidence.json"
    result = run(yml, "--evidence-out", str(out))
    assert result.exit_code == 0, result.output
    return json.loads(out.read_text(encoding="utf-8"))["input_fingerprints"]


def test_a_csv_input_says_csv(tmp_path: Path) -> None:
    _, yml = project(tmp_path, tables=1)

    entry = _inputs(tmp_path, yml)["t1"]

    assert entry["format"] == "csv" and "layout" not in entry


def test_a_fixed_width_input_says_its_layout(tmp_path: Path) -> None:
    root, yml = project(tmp_path, tables=1)
    source = root / "in1.dat"
    source.write_text("a   \nb   \n", encoding="utf-8")
    config = yaml.safe_load(yml.read_text(encoding="utf-8"))
    config["sources"]["t1"] = {
        "type": "file",
        "path": str(source),
        "format": "fixed_width",
        "layout": LAYOUT,
    }
    yml.write_text(yaml.safe_dump(config), encoding="utf-8")

    entry = _inputs(tmp_path, yml)["t1"]

    assert entry["format"] == "fixed_width"
    (column,) = entry["layout"]["columns"]  # the config's layout, with its defaults
    assert (column["name"], column["start"], column["width"]) == ("code", 0, 4)
    checked = run_verify(tmp_path / "evidence.json", root)
    assert checked.exit_code == 0, checked.output


def run_verify(manifest: Path, project_folder: Path):
    from typer.testing import CliRunner

    from decoy.__main__ import app

    return CliRunner().invoke(
        app, ["report", "verify", str(manifest), "--project", str(project_folder)]
    )


@pytest.mark.parametrize(
    "source",
    [{"type": "s3", "format": "csv"}, {"type": "file"}, {"type": "file", "format": "xml"}],
    ids=["not_a_file", "no_format", "unknown_format"],
)
def test_no_key_without_a_declared_file_format(source: dict) -> None:
    entry = {"path": "in", "size_bytes": 1}
    assert with_source_formats({"t": entry}, {"t": source}) == {"t": entry}
