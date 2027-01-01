"""One small masking job for each first mistake, with a marker in the job file and in the data."""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

import pytest
import yaml
from typer.testing import CliRunner

from decoy.__main__ import app
from tests.keyed_secret import TEST_MASK_SECRET_REF, secret_env

JOB_MARKER = "ZZJOBVALUE"
DATA_MARKER = "ZZDATAVALUE"

runner = CliRunner()


def redact(name: str, **more: object) -> dict[str, Any]:
    return {
        "name": name,
        "strategy": "redact",
        "provider_config": {"redact_with": JOB_MARKER},
        **more,
    }


def job(
    columns: object = None, *, table: dict[str, Any] | None = None, **top: object
) -> dict[str, Any]:
    entry = {"name": "t", "columns": [redact("email")] if columns is None else columns}
    return {
        "version": 2,
        "global_settings": {"seed": 7, "mask_secret_ref": TEST_MASK_SECRET_REF},
        "sources": {"t": {"type": "file", "format": "csv", "has_header": True, "path": "in.csv"}},
        "tables": [{**entry, **(table or {})}],
        "targets": {"t": {"type": "file", "format": "csv", "path": "out.csv"}},
        **top,
    }


def both(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    config: dict[str, Any],
    data: str | None = None,
) -> dict[str, str]:
    """`validate` and `run` on `config`, as text and as JSON. Each output and the log are free of
    both markers; the four outputs come back unwrapped, by name."""
    for name, value in secret_env().items():
        monkeypatch.setenv(name, value)
    (tmp_path / "in.csv").write_text(data or f"email\n{DATA_MARKER}@x.com\n")
    path = tmp_path / "job.yaml"
    path.write_text(yaml.safe_dump(config, sort_keys=False))
    found: dict[str, str] = {}
    with caplog.at_level(logging.DEBUG):
        for command in ("validate", "run"):
            extra = ["--no-native"] if command == "run" else []
            for form, flag in (("text", []), ("json", ["--json"])):
                result = runner.invoke(app, [command, str(path), *extra, *flag])
                found[f"{command} {form}"] = " ".join(result.output.split())
                found[f"{command} exit"] = str(result.exit_code)
    for where, shown in [*found.items(), ("log", caplog.text)]:
        assert JOB_MARKER not in shown, where
        assert DATA_MARKER not in shown, where
    return found


def messages(found: dict[str, str]) -> list[str]:
    return [m["message"] for m in json.loads(found["validate json"])["messages"]]
