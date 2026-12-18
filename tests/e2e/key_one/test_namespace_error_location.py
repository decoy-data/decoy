"""KEY-ONE NS-LOC: a schema error under `namespaces.<key>` never prints the key.

The key shows as `ns#` plus 8 hex characters, the same label `draws` uses, and the error still
points at the source line of the key.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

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


def _config(tmp_path: Path, namespaces: dict[Any, Any] | None = None) -> Path:
    source = write_people(tmp_path / "people.csv")
    cfg = {
        "version": 2,
        "global_settings": {"seed": 42},
        "sources": {"people": csv_source(source)},
        "namespaces": namespaces if namespaces is not None else {KEY: {"declared_by": 5}},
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


DOTTED_KEY = "tenant.secret_token"
OVERLAP_KEY = "namespaces.tenant"
INT_KEY = 123456789

DECOY_TWICE = """decoy 1

pipeline {
  seed 42
  namespace zqsecretname for people.id
  namespace zqsecretname for people.city

  mask people from csv("a.csv", header: true) to csv("b.csv") {
    id : hash in zqsecretname
    city : redact
  }
}
"""


@pytest.mark.parametrize("as_json", [True, False])
def test_a_key_that_holds_another_namespaces_name_is_not_cut(tmp_path: Path, as_json: bool) -> None:
    """The longest-name match used to take `namespaces.tenant` as the root and cut the key."""
    config = _config(
        tmp_path,
        {DOTTED_KEY: {"declared_by": 5}, OVERLAP_KEY: {"declared_by": ["people.id"]}},
    )
    argv = ["validate", "preflight", str(config)] + (["--json"] if as_json else [])
    result = runner.invoke(app, argv)
    assert result.exit_code != 0, result.output
    assert "secret_token" not in result.output
    assert "tenant" not in result.output
    assert f"namespaces.{shown_namespace(DOTTED_KEY)}" in result.output, result.output


@pytest.mark.parametrize("as_json", [True, False])
def test_an_integer_namespace_key_is_not_printed_as_an_index(tmp_path: Path, as_json: bool) -> None:
    config = _config(tmp_path, {INT_KEY: {"declared_by": 5}})
    argv = ["validate", "preflight", str(config)] + (["--json"] if as_json else [])
    result = runner.invoke(app, argv)
    assert result.exit_code != 0, result.output
    assert str(INT_KEY) not in result.output
    assert shown_namespace(str(INT_KEY)) in result.output, result.output


@pytest.mark.parametrize("as_json", [True, False])
def test_a_literal_star_namespace_key_is_a_key_not_the_wildcard(
    tmp_path: Path, as_json: bool
) -> None:
    config = _config(tmp_path, {"*": {"declared_by": []}})
    result = runner.invoke(
        app,
        ["convert", str(config)]
        + (["--json", "--output", str(tmp_path / "o.decoy")] if as_json else []),
    )
    assert result.exit_code != 0, result.output
    assert "[*]" not in result.output
    assert f"namespaces.{shown_namespace('*')}" in result.output, result.output


@pytest.mark.parametrize("as_json", [True, False])
def test_a_namespace_declared_twice_does_not_name_it(tmp_path: Path, as_json: bool) -> None:
    source = tmp_path / "pipeline.decoy"
    source.write_text(DECOY_TWICE, encoding="utf-8")
    argv = [
        "validate",
        "compile",
        str(source),
        "--no-profile",
        "--output",
        str(tmp_path / "o.yaml"),
    ]
    result = runner.invoke(app, argv + (["--json"] if as_json else []))
    assert result.exit_code != 0, result.output
    assert "declared twice" in result.output, result.output
    assert "zqsecretname" not in result.output
