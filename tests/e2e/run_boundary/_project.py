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
# fpe encrypts digits. `code` of an fpe table holds enough of them; a value with none cannot be
# encrypted, so the run fails on it, at run time and not before.
FPE_CODE = "1234567"
BAD_ROWS = f"id,code\nA0,{FPE_CODE}0\nA1,x\n"


@dataclass(frozen=True)
class Shape:
    """What the pipeline holds. Defaults give one plain mask table."""

    tables: int = 1
    fpe_table: int | None = None  # 1-based: its `code` column uses fpe
    bad_table: int | None = None  # 1-based: its CSV holds `BAD_ROWS`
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


def _mask_entries(shape: Shape, names: list[str]) -> list[dict[str, Any]]:
    """The mask table of each name: `hash` and `redact`, or the FK and shuffle variants."""
    tables: list[dict[str, Any]] = []
    for index, name in enumerate(names):
        if shape.fk and name == "customers":
            tables.append(_mask_table(name, [_column_id("cust"), _redact("code")]))
        elif shape.fk:
            customer = {"name": "customer_id", "strategy": "hash", "namespace": "cust"}
            customer["dtype"] = "string"
            tables.append(_mask_table(name, [_column_id("ord"), customer]))
        elif shape.shuffle and index == 0:
            shuffled = {"name": "id", "strategy": "shuffle"}
            tables.append(_mask_table(name, [shuffled, _plain("code")]))
        else:
            code = _redact("code")
            if shape.fpe_table == index + 1:
                code = {"name": "code", "strategy": "fpe", "namespace": f"code{index}"}
            tables.append(_mask_table(name, [_column_id(f"ns{index}"), code]))
    return tables


def _csv_lines(shape: Shape, name: str, index: int) -> list[str]:
    if shape.fk and name == "orders":
        return ["id,customer_id", *[f"B{i},A0{i}" for i in range(ROWS)]]
    code = FPE_CODE if shape.fpe_table == index + 1 else "x"
    return ["id,code", *[f"A{index}{i},{code}{i}" for i in range(ROWS)]]


def _endpoints(shape: Shape, names: list[str]) -> tuple[dict[str, Any], dict[str, Any]]:
    """Each table's local CSV source and target, then the shared-target and s3 variants."""
    sources = {
        n: {"type": "file", "format": "csv", "path": f"data/{n}.csv", "has_header": True}
        for n in names
    }
    targets = {n: {"type": "file", "format": "csv", "path": f"{n}.csv"} for n in names}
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
    return sources, targets


def _config(shape: Shape) -> tuple[dict[str, Any], dict[str, list[str]]]:
    """The pipeline dict and the CSV files to write (relative path -> lines)."""
    if shape.generate:
        return _generate_config(), {}
    names = ["customers", "orders"] if shape.fk else [f"t{i + 1}" for i in range(shape.tables)]
    files = {f"data/{n}.csv": _csv_lines(shape, n, i) for i, n in enumerate(names)}
    sources, targets = _endpoints(shape, names)
    cfg: dict[str, Any] = {
        "version": 2,
        "global_settings": {"seed": 3, "mask_secret_ref": TEST_MASK_SECRET_REF},
        "sources": sources,
        "tables": _mask_entries(shape, names),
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
        (root / DATA / f"t{shape.bad_table}.csv").write_text(BAD_ROWS, encoding="utf-8")
    pipeline.write_text(yaml.safe_dump(cfg, sort_keys=True), encoding="utf-8")
    return PIPELINE
