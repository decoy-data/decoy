"""KEY-ONE NS-LOC: a schema error under `namespaces.<key>` never prints the key.

The key shows as `ns#` plus 8 hex characters, the same label `draws` uses, and the error still
points at the source line of the key.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
import yaml
from typer.testing import CliRunner

from decoy.__main__ import app
from decoy._display import shown_namespace
from tests.csv_sources import csv_source
from tests.e2e.key_one._support import write_people

runner = CliRunner()

# Starts with a letter, so the bare-word rule alone would print it.
KEY = "abcdef0123456789abcdef0123456789abcdef0123456789abcdef0123456789"


def _config(tmp_path: Path) -> Path:
    source = write_people(tmp_path / "people.csv")
    cfg = {
        "version": 2,
        "global_settings": {"seed": 42},
        "sources": {"people": csv_source(source)},
        "namespaces": {KEY: {"declared_by": 5}},
        "tables": [{"name": "people", "columns": [{"name": "id", "strategy": "passthrough"}]}],
        "targets": {"people": {"type": "file", "format": "csv", "path": str(tmp_path / "out.csv")}},
    }
    path = tmp_path / "pipeline.yaml"
    path.write_text(yaml.dump(cfg, sort_keys=False), encoding="utf-8")
    return path


@pytest.mark.parametrize("as_json", [True, False])
def test_a_namespace_key_in_a_schema_error_shows_as_its_label(
    tmp_path: Path, as_json: bool
) -> None:
    config = _config(tmp_path)
    argv = ["validate", "preflight", str(config)] + (["--json"] if as_json else [])
    result = runner.invoke(app, argv)
    assert result.exit_code != 0, result.output
    assert KEY not in result.output
    assert f"namespaces.{shown_namespace(KEY)}" in result.output, result.output
    if as_json:
        assert json.loads(result.output)


def test_the_error_still_points_at_the_line_of_the_namespace_key(tmp_path: Path) -> None:
    from decoy_engine import parse_pipeline_config
    from decoy_engine.config import PipelineConfigError

    from decoy._config_file import load_pipeline
    from decoy.cli.gate._layers import schema_findings

    config = _config(tmp_path)
    pipeline = load_pipeline(config)
    with pytest.raises(PipelineConfigError) as refusal:
        parse_pipeline_config(pipeline.config)
    findings = [
        f
        for f in schema_findings(refusal.value, pipeline.config)
        if f.location is not None and "namespaces" in f.location
    ]
    assert findings, "no finding under namespaces"
    expected = next(
        n
        for n, line in enumerate(config.read_text().splitlines(), 1)
        if line.strip().startswith("declared_by")
    )
    for finding in findings:
        assert KEY not in str(finding.location)
        position = pipeline.locate(finding.lookup_text)
        assert position is not None and position.line == expected


@pytest.mark.parametrize("as_json", [True, False])
def test_a_namespace_key_in_a_convert_error_shows_as_its_label(
    tmp_path: Path, as_json: bool
) -> None:
    config = _config(tmp_path)
    doc = yaml.safe_load(config.read_text(encoding="utf-8"))
    doc["namespaces"] = {KEY: {"declared_by": []}}
    config.write_text(yaml.dump(doc), encoding="utf-8")
    result = runner.invoke(
        app,
        ["convert", str(config)]
        + (["--json", "--output", str(tmp_path / "o.decoy")] if as_json else []),
    )
    assert result.exit_code != 0, result.output
    assert KEY not in result.output
    assert f"namespaces.{shown_namespace(KEY)}" in result.output, result.output
