"""A made-up project with one pipeline, and a way to run `decoy` in it."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import yaml
from click.testing import Result
from typer.testing import CliRunner

from decoy.__main__ import app

SECRET = {"DECOY_MASK_SECRET": "a" * 64}


def pipeline(
    folder: Path, name: str, column: dict[str, Any], cells: str = "AAAAA\nAAA\nBBBBB\n"
) -> Path:
    """`pipelines/<name>/pipeline.yaml` that masks column `a` of `<name>.csv`."""
    (folder / f"{name}.csv").write_text(f"a\n{cells}", "utf-8")
    member = folder / "pipelines" / name
    member.mkdir(parents=True)
    config = {
        "version": 2,
        "global_settings": {"seed": 1, "mask_secret_ref": "env:DECOY_MASK_SECRET"},
        "sources": {
            "t": {"type": "file", "format": "csv", "has_header": True, "path": f"../../{name}.csv"}
        },
        "tables": [{"name": "t", "columns": [{"name": "a", **column}]}],
        "targets": {"t": {"type": "file", "format": "csv", "path": "t.csv"}},
    }
    path = member / "pipeline.yaml"
    path.write_text(yaml.safe_dump(config), "utf-8")
    return path


def decoy(*args: str) -> Result:
    return CliRunner().invoke(app, ["--no-update-check", *args], env=SECRET)


def document(result: Result) -> dict[str, Any]:
    """The one `--json` object on stdout. More or less than one is a failure."""
    lines = [line for line in result.stdout.splitlines() if line.strip()]
    assert len(lines) == 1, (result.stdout, result.stderr, result.exception)
    loaded = json.loads(lines[0])
    assert isinstance(loaded, dict)
    return loaded


def decoy_process(*args: str) -> subprocess.CompletedProcess[str]:
    """`decoy` as its own process, for a test about the descriptors it writes to."""
    command = [sys.executable, "-m", "decoy", "--no-update-check", *args]
    return subprocess.run(command, capture_output=True, text=True, env={**os.environ, **SECRET})
