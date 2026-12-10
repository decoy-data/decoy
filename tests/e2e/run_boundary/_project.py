"""The small projects the boundary scenarios run.

Every path in a pipeline file is relative to the project root, and the run starts there, so the
file bytes (and every hash taken over them) are the same in any scratch folder.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from tests.keyed_secret import TEST_MASK_SECRET_REF

PIPELINE = Path("pipelines") / "orders" / "pipeline.yaml"
DATA = PIPELINE.parent / "data"  # source paths in the pipeline are relative to the pipeline file
ROWS = 4
BAD_BYTES = b"id,code\nA0,x0\nA1,\xff\xfe\n"


@dataclass(frozen=True)
class Shape:
    """What the pipeline holds. Defaults give one plain mask table."""

    tables: int = 1
    bad_table: int | None = None  # 1-based: its CSV holds a byte that is not UTF-8
    fk: bool = False  # `customers` and `orders`, a hash key shared through a relationship
    shuffle: bool = False  # one table with a `shuffle` column
    shared_target: bool = False  # two tables write to one destination
    s3: str | None = None  # "source" or "target": the first table uses an s3 location
    generate: bool = False  # one generated table with no source and no mask column


def _column_id(ns: str) -> dict[str, Any]:
    return {"name": "id", "strategy": "hash", "namespace": ns, "dtype": "string"}


def _mask_table(name: str, columns: list[dict[str, Any]]) -> dict[str, Any]:
    return {"name": name, "columns": columns}


def _generate_config() -> dict[str, Any]:
    gen = {"name": "id", "type": "sequence", "start": 1, "step": 1}
    return {
        "version": 2,
        "global_settings": {"seed": 3},
        "tables": [{"name": "g", "row_count": 5, "generate_columns": [gen]}],
        "targets": {"g": {"type": "file", "format": "csv", "path": "g.csv"}},
    }


def _config(shape: Shape) -> tuple[dict[str, Any], dict[str, list[str]]]:
    """The pipeline dict and the CSV files to write (relative path -> lines)."""
    if shape.generate:
        return _generate_config(), {}
    files: dict[str, list[str]] = {}
    sources: dict[str, Any] = {}
    targets: dict[str, Any] = {}
    tables: list[dict[str, Any]] = []
    names = ["customers", "orders"] if shape.fk else [f"t{i + 1}" for i in range(shape.tables)]
    for index, name in enumerate(names):
        rel = f"data/{name}.csv"
        lines = ["id,code"] + [f"A{index}{i},x{i}" for i in range(ROWS)]
        if shape.fk and name == "orders":
            lines = ["id,customer_id", *[f"B{i},A0{i}" for i in range(ROWS)]]
        files[rel] = lines
        sources[name] = {"type": "file", "format": "csv", "path": rel, "has_header": True}
        targets[name] = {"type": "file", "format": "csv", "path": f"{name}.csv"}
        if shape.fk:
            if name == "customers":
                tables.append(_mask_table(name, [_column_id("cust"), _redact("code")]))
            else:
                customer = {"name": "customer_id", "strategy": "hash", "namespace": "cust"}
                customer["dtype"] = "string"
                tables.append(_mask_table(name, [_column_id("ord"), customer]))
        elif shape.shuffle and index == 0:
            tables.append(
                _mask_table(name, [{"name": "id", "strategy": "shuffle"}, _plain("code")])
            )
        else:
            tables.append(_mask_table(name, [_column_id(f"ns{index}"), _redact("code")]))
    if shape.shared_target:
        targets[names[1]]["path"] = targets[names[0]]["path"]
    if shape.s3 == "source":
        sources[names[0]] = {"type": "s3", "format": "csv", "bucket": "b", "key": "in.csv"}
    if shape.s3 == "target":
        targets[names[0]] = {
            "type": "s3",
            "format": "csv",
            "bucket": "b",
            "region": "us-east-1",
            "key": "d/out.csv",
        }
    cfg: dict[str, Any] = {
        "version": 2,
        "global_settings": {"seed": 3, "mask_secret_ref": TEST_MASK_SECRET_REF},
        "sources": sources,
        "tables": tables,
        "targets": targets,
    }
    if shape.fk:
        cfg["relationships"] = [
            {
                "parent": {"table": "customers", "columns": ["id"]},
                "children": [{"table": "orders", "columns": ["customer_id"]}],
                "orphan_policy": "remap",
                "namespace": "cust",
            }
        ]
    return cfg, files


def _plain(name: str) -> dict[str, Any]:
    return {"name": name, "strategy": "passthrough"}


def _redact(name: str) -> dict[str, Any]:
    return {"name": name, "strategy": "redact"}


def write_project(root: Path, shape: Shape) -> Path:
    """Write a project under `root` and return the pipeline path (relative to `root`)."""
    root.mkdir(parents=True, exist_ok=True)
    (root / "decoy.yaml").write_text("kind: decoy-project/v1\n", encoding="utf-8")
    cfg, files = _config(shape)
    pipeline = root / PIPELINE
    (root / DATA).mkdir(parents=True, exist_ok=True)
    for rel, lines in files.items():
        (pipeline.parent / rel).write_text("\n".join(lines) + "\n", encoding="utf-8")
    if shape.bad_table is not None:
        (root / DATA / f"t{shape.bad_table}.csv").write_bytes(BAD_BYTES)
    pipeline.write_text(yaml.safe_dump(cfg, sort_keys=True), encoding="utf-8")
    return PIPELINE
