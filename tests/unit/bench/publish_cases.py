"""Builders for the publisher tests (PERF-GUIDE S3): campaign manifests and attempt records.

Not a test module. The attempt documents have the shape `_attempt.run_attempt` writes: a cell key,
one warmup, the timed invocations and, per invocation, wall time, sampled peak, route, delivered
rows and bytes per table and one result per required check.
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from pathlib import Path

from packaging_tools import candidate as cand
from scripts.bench import _attempt as at
from scripts.bench import _release as rel
from scripts.bench import scenarios as sc

CAMPAIGN = "c1"
COMMIT = "f" * 40
RECORD = {
    "schema": cand.SCHEMA,
    "cli_version": "1.0.0",
    "cli_sha": "a" * 40,
    "engine_tag": "v0.28.27",
    "engine_commit": "b" * 40,
    "sha256sums_sha256": "c" * 64,
}
DIGESTS = {"customers.parquet": "1" * 64, "orders.parquet": "2" * 64}
ROUTE = {
    "execution_mode": "out_of_core",
    "route_reason": None,
    "chunked": False,
    "native": {"applicable": True, "state": "native"},
}
PLAIN_WALLS = (10.0, 11.0, 12.0, 13.0, 14.0)  # max over min 1.4: not high variance
Cell = tuple[str, str, str, str]  # scenario, size, class, host


def write_json(path: Path, doc: object) -> Path:
    path.write_text(json.dumps(doc))
    return path


def make_manifest(tmp: Path, cells: Sequence[Cell]) -> rel.Manifest:
    """A real campaign manifest file, read back through the strict reader."""
    sizes = sorted({size for _, size, _, _ in cells})
    subset = sorted({size for scenario, size, _, _ in cells if scenario == rel.SUBSET_SCENARIO})
    doc = {
        "schema": 1,
        "campaign": CAMPAIGN,
        "candidate": RECORD,
        **rel.frozen_values(),
        "cells": [{"scenario": s, "size": z, "class": c, "host": h} for s, z, c, h in cells],
        "fixture_sha256": {size: dict(DIGESTS) for size in sizes},
        "subset_references": {size: "ab" * 32 for size in subset},
    }
    return rel.read_manifest(write_json(tmp / "manifest.json", doc))


def expected_delivered(scenario: str, rows: int) -> dict[str, int]:
    if scenario == "SUBSET-MASK":
        return {"customers": sc.subset_parent_count(rows), "orders": rows * 6 // 10}
    return {"customers": rows}


def invocation(
    scenario: str, kind: str, number: int, wall_s: float, peak: int, sizes: Mapping[str, int],
    rows: Mapping[str, int], *, route: object = ROUTE, attempt: str = "",
) -> dict:  # fmt: skip
    return {
        "kind": kind,
        "wall_ns": round(wall_s * 1e9),
        "peak_rss_bytes": peak,
        "missed_samples": 0,
        "state": "ok",
        "reason": None,
        "invocation_id": f"{attempt}{kind}-{number}",
        "cli_version": RECORD["cli_version"],
        "engine_version": "0.28.27",
        "route": route,
        "delivered": {t: {"rows": rows[t], "bytes": sizes[t]} for t in rows},
        "checks": dict.fromkeys(sc.REQUIRED_CHECKS[scenario], True),
        "facts": {},
    }


def attempt_doc(
    manifest: rel.Manifest, cell: Cell, *, walls: Sequence[float] = PLAIN_WALLS,
    peaks: Sequence[int] | None = None, bytes_per_run: Sequence[int] | None = None,
    delivered: Mapping[str, int] | None = None, warmup_peak: int = 10**6,
    provisional: bool = False, state: str = "ok", reason: str | None = None,
) -> dict:  # fmt: skip
    """A complete attempt record. `bytes_per_run` is the `customers` byte count per timed run."""
    scenario, size, cls, host = cell
    rows = sc.SIZES[size]
    attempt = "/".join(cell) + "/"
    peaks = peaks or [10**8 + n for n in range(len(walls))]
    bytes_per_run = bytes_per_run or [10**7 + n for n in range(len(walls))]
    out_rows = dict(delivered or expected_delivered(scenario, rows))
    runs = [
        invocation(
            scenario, "timed", n + 1, wall, peaks[n],
            {t: bytes_per_run[n] + (7 if t == "orders" else 0) for t in out_rows}, out_rows,
            attempt=attempt,
        )
        for n, wall in enumerate(walls)
    ]  # fmt: skip
    warmup = invocation(
        scenario, "warmup", 0, 99.0, warmup_peak, dict.fromkeys(out_rows, 1), out_rows,
        attempt=attempt,
    )  # fmt: skip
    inputs = [
        {
            "table": t,
            "file": f"{t}.parquet",
            "rows": rows,
            "bytes": 4_000_000 + 1000 * i,
            "sha256": DIGESTS[f"{t}.parquet"],
        }
        for i, t in enumerate(sc.SCENARIOS[scenario].tables)
    ]
    release = None
    if not provisional:
        release = {
            "cli_version": RECORD["cli_version"],
            "engine_tag": RECORD["engine_tag"],
            "sha256sums_sha256": RECORD["sha256sums_sha256"],
            "manifest_sha256": manifest.sha256,
        }
    laptop = cls == "Laptop"
    return {
        "schema": at.RECORD_SCHEMA,
        "provisional": provisional,
        "cell": {
            "campaign": CAMPAIGN,
            "scenario": scenario,
            "size": size,
            "cls": cls,
            "host": host,
            "rows": rows,
        },
        "host": {
            "platform": "darwin" if laptop else "linux",
            "cpus": sc.CLASSES[cls].cpus,
            "mem_bytes": 17_179_869_184 if laptop else 46_284_652_544,
            "machine_type": None if laptop else "dell-5820-wsl2",
            "model": "Mac16,10" if laptop else None,
            "cgroup_unlimited": None if laptop else False,
            "memory_limit_bytes": None if laptop else sc.CLASSES[cls].nominal_bytes,
            "swap_max": None if laptop else "0",
            "resolver_budget_bytes": 15_000_000_000,
            "bundle_cpus": sc.CLASSES[cls].cpus,
        },
        "input": inputs,
        "pipeline_sha256": sc.pipeline_sha256(scenario),
        "release": release,
        "state": state,
        "reason": reason,
        "invocations": [warmup, *runs] if state == "ok" else [warmup],
    }


def write_attempt(root: Path, cell: Cell, doc: dict | None, *, started: bool = True) -> Path:
    """Write `<campaign>/<scenario>/<size>/<class>/<host>/` the way the harness does."""
    scenario, size, cls, host = cell
    folder = root / CAMPAIGN / scenario / size / cls / host
    folder.mkdir(parents=True)
    if started:
        write_json(folder / at.STARTED, {"schema": 1, "started": "2026-12-05T00:00:00Z"})
    if doc is not None:
        write_json(folder / at.ATTEMPT, doc)
    return folder


def put(tmp: Path, manifest: rel.Manifest, cell: Cell, **options) -> dict:
    """Write one complete attempt under `tmp / "records"` and return its document."""
    doc = attempt_doc(manifest, cell, **options)
    write_attempt(tmp / "records", cell, doc)
    return doc


def small_set_cells() -> list[Cell]:
    """The twelve places of the small set, one host per class."""
    return [(s, z, c, f"h-{c}") for s, z in sc.SMALL_SET for c in sc.SMALL_SET_CLASSES]


def required_cells() -> list[Cell]:
    return [c for c in small_set_cells() if (c[0], c[1]) not in sc.OPTIONAL_JOBS]


def put_required(tmp: Path, manifest: rel.Manifest) -> None:
    for cell in required_cells():
        put(tmp, manifest, cell)
