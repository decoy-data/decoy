"""One `.decoy` project and the values a test compares a manifest with."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pandas as pd
import pytest
from typer.testing import CliRunner

from decoy.__main__ import app
from decoy.cli.exit_codes import EXIT_OK
from tests.keyed_secret import TEST_MASK_SECRET_REF, secret_env

runner = CliRunner()
PIPELINE = "pipelines/orders/pipeline.decoy"
FIELD = "compiled_pipeline_fingerprint"


def pipeline_text(
    body: str = "email : redact\n    keep id, country, status", extra: str = ""
) -> str:
    return (
        "decoy 1\n\npipeline {\n"
        f'  seed 42\n  secret ref("{TEST_MASK_SECRET_REF}")\n  {extra}\n'
        '  mask people from csv("data/people.csv", header: true) to csv("people_masked.csv") {\n'
        f"    {body}\n  }}\n}}\n"
    )


def make_project(root: Path, text: str | None = None, rel: str = PIPELINE) -> Path:
    """A marked project holding one pipeline and its source; returns the pipeline file."""
    root.mkdir(parents=True, exist_ok=True)
    (root / "decoy.yaml").write_text("kind: decoy-project/v1\n", encoding="utf-8")
    pipeline = root / rel
    (pipeline.parent / "data").mkdir(parents=True, exist_ok=True)
    pd.DataFrame(
        {
            "id": [1, 2, 3],
            "email": ["a@example.com", "b@example.com", "c@example.com"],
            "country": ["US", "DE", "US"],
            "status": ["NEW", "OLD", "NEW"],
        }
    ).to_csv(pipeline.parent / "data" / "people.csv", index=False)
    pipeline.write_text(text or pipeline_text(), encoding="utf-8")
    return pipeline


def use_env(monkeypatch: pytest.MonkeyPatch, cwd: Path) -> None:
    monkeypatch.chdir(cwd)
    monkeypatch.delenv("DECOY_LIBRARY", raising=False)
    monkeypatch.delenv("DECOY_PROJECT", raising=False)
    for name, value in secret_env().items():
        monkeypatch.setenv(name, value)


def invoke(*args: str) -> object:
    result = runner.invoke(app, list(args))
    assert result.exit_code == EXIT_OK, result.output
    return result


def read_manifest(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()
