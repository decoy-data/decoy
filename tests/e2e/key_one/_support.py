"""Shared fixtures for the KEY-ONE CLI acceptance tests: the `people` table and config `K`."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pandas as pd
import yaml

from tests.csv_sources import csv_source
from tests.keyed_secret import TEST_MASK_SECRET_REF

# The plan's `people` fixture (section 7). Row 4 has a null city.
PEOPLE = pd.DataFrame(
    {
        "id": [1, 2, 3, 4, 5],
        "first_name": ["Ann", "Bob", "Ann", "Cy", "Dee"],
        "city": ["Oslo", "Rome", "Oslo", None, "Lima"],
    }
)


def write_people(path: Path, order: list[int] | None = None) -> Path:
    """Write the `people` CSV, optionally with its rows in the given order of `id`."""
    frame = PEOPLE if order is None else PEOPLE.set_index("id").loc[order].reset_index()
    frame.to_csv(path, index=False)
    return path


def config_k(
    source: Path,
    target: Path,
    *,
    secret_ref: str | None = TEST_MASK_SECRET_REF,
    first_name_extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Config `K`: `id` passthrough, default `faker` on `first_name` and `city`, no `seed`."""
    cfg: dict[str, Any] = {
        "version": 2,
        "sources": {"people": csv_source(source)},
        "tables": [
            {
                "name": "people",
                "columns": [
                    {"name": "id", "strategy": "passthrough"},
                    {
                        "name": "first_name",
                        "strategy": "faker",
                        "provider": "person_first_name",
                        **(first_name_extra or {}),
                    },
                    {"name": "city", "strategy": "faker", "provider": "address_city"},
                ],
            }
        ],
        "targets": {"people": {"type": "file", "format": "csv", "path": str(target)}},
    }
    # `global_settings` is a required key; an empty one is valid.
    cfg["global_settings"] = {"mask_secret_ref": secret_ref} if secret_ref is not None else {}
    return cfg


def write_config(path: Path, cfg: dict[str, Any]) -> Path:
    path.write_text(yaml.safe_dump(cfg, sort_keys=False), encoding="utf-8")
    return path
