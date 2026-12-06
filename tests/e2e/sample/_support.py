"""A marked project for the sample run tests: an FK pair, extra formats and planted sentinels."""

from __future__ import annotations

import os
from datetime import timedelta
from pathlib import Path

import pandas as pd
import yaml
from typer.testing import CliRunner

from decoy.__main__ import app
from tests.csv_sources import csv_source, file_source
from tests.keyed_secret import TEST_MASK_SECRET, TEST_MASK_SECRET_ENV, TEST_MASK_SECRET_REF

runner = CliRunner()
MARKER = "kind: decoy-project/v1\n"
PARENTS = 12
CHILDREN = 30


def _frames() -> tuple[pd.DataFrame, pd.DataFrame]:
    parents = pd.DataFrame(
        {"id": range(1, PARENTS + 1), "email": [f"p{i}@example.com" for i in range(1, PARENTS + 1)]}
    )
    children = pd.DataFrame(
        {
            "oid": range(1, CHILDREN + 1),
            # Every child points at a parent, and the first rows point at the later parents.
            "cid": [(PARENTS - (i % PARENTS)) for i in range(CHILDREN)],
            "note": [f"n{i}" for i in range(1, CHILDREN + 1)],
        }
    )
    return parents, children


def project(tmp_path: Path, *, fmt: str = "csv", quarantine: bool = False) -> tuple[Path, Path]:
    """A project with a mask parent and child, `fmt` sources and relative plus absolute targets.

    Returns `(root, pipeline yaml)`. `elsewhere/` holds an absolute target and quarantine path.
    """
    root = tmp_path / "proj"
    root.mkdir(parents=True)
    (root / "decoy.yaml").write_text(MARKER, encoding="utf-8")
    parents, children = _frames()
    sources: dict = {}
    if fmt == "csv":
        parents.to_csv(root / "parents.csv", index=False)
        children.to_csv(root / "children.csv", index=False)
        sources = {
            "parents": csv_source(root / "parents.csv"),
            "children": csv_source(root / "children.csv"),
        }
    elif fmt == "pipe":
        parents.to_csv(root / "parents.psv", index=False, sep="|")
        children.to_csv(root / "children.psv", index=False, sep="|")
        sources = {
            "parents": csv_source(root / "parents.psv", delimiter="|"),
            "children": csv_source(root / "children.psv", delimiter="|"),
        }
    elif fmt == "parquet":
        parents.to_parquet(root / "parents.parquet", index=False)
        children.to_parquet(root / "children.parquet", index=False)
        sources = {
            "parents": file_source(root / "parents.parquet", "parquet"),
            "children": file_source(root / "children.parquet", "parquet"),
        }
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir(exist_ok=True)
    cfg: dict = {
        "version": 2,
        "global_settings": {"seed": 3, "mask_secret_ref": TEST_MASK_SECRET_REF},
        "sources": sources,
        "tables": [
            {
                "name": "parents",
                "columns": [
                    {"name": "id", "strategy": "hash", "namespace": "k"},
                    {"name": "email", "strategy": "redact"},
                ],
            },
            {
                "name": "children",
                "columns": [
                    {"name": "oid", "strategy": "passthrough"},
                    {"name": "cid", "strategy": "hash", "namespace": "k"},
                    {"name": "note", "strategy": "redact"},
                ],
            },
        ],
        "relationships": [
            {
                "parent": {"table": "parents", "columns": ["id"]},
                "children": [{"table": "children", "columns": ["cid"]}],
                "orphan_policy": "fail",
                "namespace": "k",
            }
        ],
        "targets": {
            "parents": {"type": "file", "format": "csv", "path": "parents_out.csv"},
            "children": {
                "type": "file",
                "format": "parquet",
                "path": str(elsewhere / "children_out.parquet"),
            },
        },
    }
    if quarantine:
        cfg["quarantine"] = {
            "enabled": True,
            "output_path": str(elsewhere / "q.jsonl"),
            "triggers": ["format_error"],
        }
    yml = root / "pipeline.yaml"
    yml.write_text(yaml.safe_dump(cfg), encoding="utf-8")
    return root, yml


FIXED_LAYOUT = {
    "columns": [
        {"name": "id", "start": 0, "width": 4},
        {"name": "email", "start": 4, "width": 24},
    ]
}
SUFFIX = {"csv": ".csv", "pipe": ".csv", "parquet": ".parquet", "fixed_width": ".txt"}


def single_table(tmp_path: Path, fmt: str, rows: int = 12) -> tuple[Path, Path]:
    """A project with one masked table `people` of `rows` rows (`id` is not masked) in `fmt`."""
    root = tmp_path / "proj"
    root.mkdir(parents=True)
    (root / "decoy.yaml").write_text(MARKER, encoding="utf-8")
    frame = pd.DataFrame(
        {"id": range(1, rows + 1), "email": [f"p{i}@example.com" for i in range(1, rows + 1)]}
    )
    if fmt == "csv":
        frame.to_csv(root / "people.csv", index=False)
        source, target = csv_source(root / "people.csv"), {"format": "csv"}
    elif fmt == "pipe":
        frame.to_csv(root / "people.psv", index=False, sep="|")
        source, target = csv_source(root / "people.psv", delimiter="|"), {"format": "csv"}
    elif fmt == "parquet":
        frame.to_parquet(root / "people.parquet", index=False)
        source, target = file_source(root / "people.parquet", "parquet"), {"format": "parquet"}
    else:
        text = "".join(f"{i:<4}{f'p{i}@example.com':<24}\n" for i in range(1, rows + 1))
        (root / "people.dat").write_text(text, encoding="utf-8")
        source = file_source(root / "people.dat", "fixed_width", layout=FIXED_LAYOUT)
        target = {"format": "fixed_width", "layout": FIXED_LAYOUT}
    cfg = {
        "version": 2,
        "global_settings": {"seed": 3},
        "sources": {"people": source},
        "tables": [
            {
                "name": "people",
                "columns": [
                    {"name": "id", "strategy": "passthrough"},
                    {"name": "email", "strategy": "redact"},
                ],
            }
        ],
        "targets": {"people": {"type": "file", "path": f"people_out{SUFFIX[fmt]}", **target}},
    }
    yml = root / "pipeline.yaml"
    yml.write_text(yaml.safe_dump(cfg), encoding="utf-8")
    return root, yml


def head_ids(path: Path, fmt: str) -> list[int]:
    """The `id` of every row of a sample output, decoded the way the format says."""
    if fmt == "parquet":
        return [int(v) for v in pd.read_parquet(path)["id"]]
    if fmt == "fixed_width":
        return [int(line[:4]) for line in path.read_text(encoding="utf-8").splitlines() if line]
    return [int(v) for v in pd.read_csv(path)["id"]]


def snapshot(*folders: Path, skip: Path | None = None) -> dict[str, tuple[bytes | None, int]]:
    """Bytes and mtime of every file, and the name of every folder, under `folders` except `skip`."""
    seen: dict[str, tuple[bytes | None, int]] = {}
    for folder in folders:
        for path in sorted(folder.rglob("*")):
            if skip is not None and (path == skip or skip in path.parents):
                continue
            if path.is_dir():
                seen[str(path)] = (None, 0)  # a folder's mtime moves with its own children
                continue
            seen[str(path)] = (path.read_bytes(), path.stat().st_mtime_ns)
    return seen


def scratch_dirs(root: Path) -> list[Path]:
    base = root / ".decoy" / "scratch"
    return sorted(base.iterdir()) if base.is_dir() else []


def run(yml: Path, *args: str):
    return runner.invoke(app, ["run", str(yml), *args], env={"COLUMNS": "300"})


def init_library(root: Path, opens: int = 2) -> None:
    """Create the project library the way a first run does, before a snapshot."""
    from decoy.cli.io import mint_invocation_id
    from decoy.cli.library import open_library

    # The call a sample makes: it lays down the library files, then the folder goes.
    # Two opens by default: the second open of a present library adds its index.
    for _ in range(opens):
        library = open_library(root.resolve() / ".decoy")
        with library.scratch("sample", mint_invocation_id(), ttl=timedelta(hours=1)) as allocation:
            folder = allocation.path
        library.delete_scratch(folder)


def rewrite(yml: Path, **changes: object) -> None:
    cfg = yaml.safe_load(yml.read_text(encoding="utf-8"))
    cfg.update(changes)
    yml.write_text(yaml.safe_dump(cfg), encoding="utf-8")


def home_env(monkeypatch, home: Path) -> None:
    home.mkdir(exist_ok=True)
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    for name in ("DECOY_PROJECT", "DECOY_LIBRARY"):
        monkeypatch.delenv(name, raising=False)
    os.environ.pop("DECOY_LIBRARY", None)
    monkeypatch.setenv(TEST_MASK_SECRET_ENV, TEST_MASK_SECRET)
