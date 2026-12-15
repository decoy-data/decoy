"""One small mask job with `validators:` for the run-card and `--json` tests.

The source holds three card numbers and three emails. `cc` is passed through, so a `luhn` check
reads its published bytes; `email` is hashed, so `leak_check` has something to compare.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml
from tests.csv_sources import csv_source
from tests.keyed_secret import TEST_MASK_SECRET_REF

VALID_CARDS = ("4111111111111111", "5500000000000004", "340000000000009")
BAD_CARDS = ("4111111111111112", "5500000000000005", "340000000000008")

LUHN = {"name": "luhn", "columns": {"customers": ["cc"]}}
LEAK = {"name": "leak_check", "columns": {"customers": ["email"]}, "params": {"min_rows": 1}}


def write_job(tmp_path: Path, validators: list[dict[str, Any]], *, cards=VALID_CARDS) -> Path:
    """Write the source and the YAML; return the YAML path."""
    src = tmp_path / "customers.csv"
    rows = [f"u{i}@example.test,{card}" for i, card in enumerate(cards)]
    src.write_text("email,cc\n" + "\n".join(rows) + "\n", encoding="utf-8")
    config = {
        "version": 2,
        "global_settings": {"seed": 1, "mask_secret_ref": TEST_MASK_SECRET_REF},
        "sources": {"customers": csv_source(src)},
        "tables": [
            {
                "name": "customers",
                "columns": [
                    {"name": "email", "strategy": "hash", "namespace": "emails"},
                    {"name": "cc", "strategy": "passthrough"},
                ],
            }
        ],
        "targets": {
            "customers": {"type": "file", "format": "csv", "path": str(tmp_path / "out.csv")}
        },
        "validators": validators,
    }
    path = tmp_path / "job.yaml"
    path.write_text(yaml.safe_dump(config), encoding="utf-8")
    return path
