"""An input entry of an evidence file says its format, and a fixed-width layout, as an output
entry does."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
import yaml
from typer.testing import CliRunner

from decoy.__main__ import app
from decoy.cli.evidence import _fingerprint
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
    return CliRunner().invoke(
        app, ["report", "verify", str(manifest), "--project", str(project_folder)]
    )


@pytest.mark.parametrize(
    "source",
    [{"type": "s3", "format": "csv"}, {"type": "file"}, {"type": "file", "format": "xml"}],
    ids=["not_a_file", "no_format", "unknown_format"],
)
def test_no_key_without_a_declared_file_format(source: dict) -> None:
    assert set(_fingerprint(None, source)) == {"fingerprint", "fingerprint_method", "size_bytes"}


def test_a_column_name_that_holds_a_url_compares_with_itself(tmp_path: Path) -> None:
    """The output entry keeps its layout, so `report diff` can read the file."""
    root, yml = project(tmp_path, tables=1)
    name = "feed https://host/a"
    source = root / "in1.dat"
    source.write_text("a   \nb   \n", encoding="utf-8")
    layout = {"columns": [{"name": name, "start": 0, "width": 4}]}
    config = yaml.safe_load(yml.read_text(encoding="utf-8"))
    fixed = {"type": "file", "format": "fixed_width"}
    config["sources"]["t1"] = {**fixed, "path": str(source), "layout": layout}
    config["targets"]["t1"] = {**fixed, "path": "t1.dat", "layout": layout}
    config["tables"][0]["columns"] = [{"name": name, "strategy": "passthrough"}]
    yml.write_text(yaml.safe_dump(config), encoding="utf-8")
    out = root / "evidence.json"
    assert run(yml, "--evidence-out", str(out)).exit_code == 0

    compared = CliRunner().invoke(
        app, ["report", "diff", str(out), str(out), "--require-data", "--json"]
    )

    assert compared.exit_code == 0, compared.output
    assert json.loads(compared.stdout)["data_level"] == "compared"
