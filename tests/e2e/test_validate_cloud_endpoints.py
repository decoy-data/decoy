"""`decoy validate` refuses a cloud source or target that `decoy run` cannot read or write.

Both commands give the same finding code, the same text and the same exit code.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
import yaml
from typer.testing import CliRunner

from decoy.__main__ import app
from tests.csv_sources import csv_source

runner = CliRunner()

_S3_SOURCE = {"type": "s3", "format": "parquet", "bucket": "made-up", "key": "in.parquet"}
_GCS_SOURCE = {"type": "gcs", "format": "parquet", "bucket": "made-up", "object": "in.parquet"}
_S3_TARGET = {"type": "s3", "format": "csv", "bucket": "made-up", "key": "out/people.csv"}


def _pipeline(tmp_path: Path, *, source: dict | None = None, target: dict | None = None) -> Path:
    (tmp_path / "in.csv").write_text("id,email\n1,a@example.com\n", encoding="utf-8")
    config = {
        "version": 2,
        "global_settings": {"seed": 3},
        "sources": {"people": source or csv_source(tmp_path / "in.csv")},
        "tables": [
            {
                "name": "people",
                "columns": [
                    {"name": "id", "strategy": "passthrough"},
                    {"name": "email", "strategy": "redact"},
                ],
            }
        ],
        "targets": {"people": target or {"type": "file", "format": "csv", "path": "out.csv"}},
    }
    path = tmp_path / "pipeline.yaml"
    path.write_text(yaml.safe_dump(config), encoding="utf-8")
    return path


def _refusal(*argv: str) -> tuple[int, list[tuple[str, str]]]:
    result = runner.invoke(app, [*argv, "--json"])
    payload = json.loads(result.stdout)
    errors = [
        (m["code"], m["message"]) for m in payload.get("messages", []) if m["severity"] == "error"
    ]
    return result.exit_code, errors


@pytest.mark.parametrize(
    ("side", "endpoint", "named"),
    [
        ("source", _S3_SOURCE, "the s3 source 'people'"),
        ("source", _GCS_SOURCE, "the gcs source 'people'"),
        ("target", _S3_TARGET, "the s3 target 'people'"),
    ],
    ids=["s3-source", "gcs-source", "s3-target"],
)
@pytest.mark.parametrize("command", [["validate"], ["validate", "config"]], ids=["gate", "config"])
def test_validate_refuses_what_run_refuses(
    tmp_path: Path, command: list[str], side: str, endpoint: dict, named: str
) -> None:
    path = str(_pipeline(tmp_path, **{side: endpoint}))

    exit_code, errors = _refusal(*command, path)

    assert exit_code == 1
    assert [code for code, _ in errors] == ["cloud_endpoint_unsupported"]
    assert errors[0][1].startswith(named)
    assert _refusal("run", path, "--no-native") == (exit_code, errors)
    assert not (tmp_path / "out.csv").exists()


def test_validate_shows_the_text_to_a_person(tmp_path: Path) -> None:
    path = str(_pipeline(tmp_path, source=_S3_SOURCE))

    result = runner.invoke(app, ["validate", path], env={"COLUMNS": "400"})

    assert result.exit_code == 1, result.output
    assert "the s3 source 'people' cannot run through" in result.output


def test_a_local_pipeline_still_validates(tmp_path: Path) -> None:
    result = runner.invoke(app, ["validate", str(_pipeline(tmp_path))])
    assert result.exit_code == 0, result.output


def test_ci_check_keeps_the_code_as_a_rule_id() -> None:
    from decoy.ci.rule_codes import rule_code, validation_codes
    from decoy.cli.extras import CLOUD_ENDPOINT_UNSUPPORTED

    code = CLOUD_ENDPOINT_UNSUPPORTED
    assert rule_code(code, validation_codes()) == code
