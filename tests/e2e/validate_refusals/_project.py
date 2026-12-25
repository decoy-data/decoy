"""A one-table mask pipeline for the `decoy validate` refusal tests."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import yaml
from typer.testing import CliRunner

from decoy.__main__ import app
from tests.csv_sources import csv_source

runner = CliRunner()


def write(root: Path, edit: Callable[[dict[str, Any]], None] | None = None) -> Path:
    (root / "in.csv").write_text("id,note\n1,a\n2,b\n", encoding="utf-8")
    cfg: dict[str, Any] = {
        "version": 2,
        "global_settings": {"seed": 1},
        "sources": {"t1": csv_source(root / "in.csv")},
        "tables": [
            {
                "name": "t1",
                "columns": [
                    {"name": "id", "strategy": "passthrough"},
                    {"name": "note", "strategy": "redact"},
                ],
            }
        ],
        "targets": {"t1": {"type": "file", "format": "csv", "path": str(root / "out.csv")}},
    }
    if edit is not None:
        edit(cfg)
    path = root / "pipeline.yaml"
    path.write_text(yaml.safe_dump(cfg, sort_keys=False), encoding="utf-8")
    return path


def decoy(*args: object):
    return runner.invoke(app, [str(a) for a in args])
