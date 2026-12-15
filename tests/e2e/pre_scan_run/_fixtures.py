"""Shared inputs for the PRE-SCAN-RUN C1 acceptance tests.

`write_pipeline` writes a two-table mask pipeline: `customers` (id, email, ssn) and `orders`
(id, code). The email and ssn cells look like PII to the regex detector; `redact` covers a
column and `passthrough` leaves it, so a test picks which columns the pipeline leaves unmasked.
Every `detectors` list holds `regex` (engine #830 completes a list the same way, so the tests
hold before and after the next repin).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pandas as pd
import yaml

from tests.csv_sources import csv_source

CANARY = "CANARY-PSR-4417"
ROWS = 30


def write_sources(root: Path, *, canary: bool = False) -> None:
    tag = CANARY if canary else "u"
    pd.DataFrame(
        {
            "id": range(ROWS),
            "email": [f"{tag}{i}@example.invalid".lower() for i in range(ROWS)],
            "ssn": [f"123-45-{6000 + i}" for i in range(ROWS)],
        }
    ).to_csv(root / "customers.csv", index=False)
    pd.DataFrame({"id": range(5), "code": ["A1", "B2", "C3", "D4", "E5"]}).to_csv(
        root / "orders.csv", index=False
    )


def config(
    root: Path,
    *,
    pre_scan: dict[str, Any] | None = None,
    email: str = "redact",
    ssn: str = "redact",
    post_scan: dict[str, Any] | None = None,
    extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    cfg: dict[str, Any] = {
        "version": 2,
        "global_settings": {"seed": 7},
        "sources": {
            "customers": csv_source(root / "customers.csv"),
            "orders": csv_source(root / "orders.csv"),
        },
        "tables": [
            {
                "name": "customers",
                "columns": [
                    {"name": "id", "strategy": "passthrough"},
                    {"name": "email", "strategy": email},
                    {"name": "ssn", "strategy": ssn},
                ],
            },
            {
                "name": "orders",
                "columns": [
                    {"name": "id", "strategy": "passthrough"},
                    {"name": "code", "strategy": "redact"},
                ],
            },
        ],
        "targets": {
            "customers": {"type": "file", "format": "csv", "path": str(root / "masked/c.csv")},
            "orders": {"type": "file", "format": "csv", "path": str(root / "masked/o.csv")},
        },
    }
    if pre_scan is not None:
        cfg["pre_scan"] = pre_scan
    if post_scan is not None:
        cfg["post_scan"] = post_scan
    cfg.update(extra or {})
    return cfg


def write_pipeline(root: Path, *, name: str = "pipeline.yaml", canary: bool = False, **kw) -> Path:
    write_sources(root, canary=canary)
    path = root / name
    path.write_text(yaml.safe_dump(config(root, **kw), sort_keys=False), encoding="utf-8")
    return path
