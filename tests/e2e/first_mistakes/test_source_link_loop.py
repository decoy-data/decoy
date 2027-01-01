"""A source path that is a link to itself is a source that does not exist."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from decoy.__main__ import app

EXAMPLE = Path(__file__).resolve().parents[3] / "examples" / "generate_example.yaml"


def test_a_preview_reports_a_self_link_as_a_missing_source(tmp_path: Path) -> None:
    text = EXAMPLE.read_text(encoding="utf-8")
    assert "sources: {}" in text
    job = tmp_path / "job.yaml"
    job.write_text(
        text.replace(
            "sources: {}",
            "sources: {customers: {type: file, format: parquet, path: loop.parquet}}",
        ),
        encoding="utf-8",
    )
    try:
        (tmp_path / "loop.parquet").symlink_to("loop.parquet")
    except OSError:
        pytest.skip("cannot make a symlink here")
    result = CliRunner().invoke(app, ["run", str(job), "--rows", "1", "--no-native", "--json"])
    document = json.loads(result.stdout)
    assert result.exit_code == 1, document
    assert "source.customers.exists" in [m["code"] for m in document["messages"]]
