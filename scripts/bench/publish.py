"""The benchmark publisher: attempt records in, the site data file out (PERF-GUIDE S3).

Not shipped in the wheel. `python -m scripts.bench.publish --campaign M --evidence-commit SHA
--out performance.json` reads every cell key of the campaign manifest. It is the one owner of
qualification and reduction (plan section 5.4). `--check FILE` regenerates the file from the same
records and requires byte equality. Both modes need `--evidence-commit`, so the commit in a file
is checked against the one the reviewer names and is never taken from the file under test.

A cell is `measured` only when its attempt is complete, the candidate, fixture and pipeline match
the manifest, exactly five timed invocations succeeded with every required check passed, the
route and the delivered rows are the same over the five, and the displayed coordinate holds.
Anything else is a cell state with a reason and never stops the publisher. Only a campaign-level
fault refuses (exit 1): a provisional attempt in release mode, an attempt on another candidate, an
attempt folder the manifest does not list, or `--require-published` when the headline rule fails.

Output text is fixed. A reason read from a record is published only when it matches a known shape
(`safe_reason`), so no source value, key or marker passes from a record into the file.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import tempfile
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from packaging_tools import candidate as cand
from scripts.bench import _attempt, _limits, _release, _supervise, fixtures, scenarios

SCHEMA_VERSION = 1
GENERATED_BY = "scripts/bench/publish.py"
REPOSITORY = "decoy-data/decoy"
RECORDS_PREFIX = "docs/records/perf-guide"
MEMORY_LABEL = (
    f"highest sampled RSS of the process tree, 100 ms, highest of {scenarios.TIMED_RUNS} timed runs"
)
BYTES_LABEL = "from the median run"
REPEAT_SCENARIO, REPEAT_BASE, REPEAT_SIZE = "MASK-REPEAT", "MASK", "1M"
REPEAT_TOLERANCE_PERCENT = 10  # the repeat median may differ from the MASK median by at most this
HEADLINE_SCENARIOS, HEADLINE_SIZES = ("MASK", "GENERATE"), ("1M", "10M")
HEADLINE_CLASSES = ("Large", "Medium", "Laptop")
EXIT_REFUSED, EXIT_USAGE = 1, 2
UNUSABLE = "attempt record unusable"
RUN_UNUSABLE = "timed run record unusable"
DIFFERS = "fixture or pipeline differs from the manifest"
PRE_SCAN_ABSENT = "pre-scan not in this release"
_COMMIT = re.compile(r"[0-9a-f]{40}")

# --- reasons read from a record ----------------------------------------------------------------

_IDS = sorted(
    {n for names in scenarios.REQUIRED_CHECKS.values() for n in names} | {"guard", "facts"}
)
_ID = "(?:" + "|".join(_IDS) + ")"
_CODE = "(?:" + "|".join(sorted(_limits.CLASS_FAILURE_CODES)) + ")"
_REASON = re.compile(
    "runtime error|result unusable|unknown exit|disk short|fixture differs from its pins"
    r"|refused to start \(usage error\)|did not finish in 2 h"
    r"|killed by signal \d{1,3} \(cause not confirmed\)"
    f"|class check: {_CODE}(?:, {_CODE})*"
    f"|guard failed: {_ID}|required check {_ID} missing"
)
_PRE_SCAN_MISSING = f"required check {scenarios.PRE_SCAN_CHECK_ID} missing"
_PREFLIGHT = re.compile(
    r"disk short|fixture differs from its pins|class check: .*"
)  # shapes checked by _REASON


class Refused(Exception):
    """A campaign-level fault. The text is fixed: no path, key or value."""


class _Unqualified(Exception):
    """One cell is not measured, with the reason to publish."""


def safe_reason(text: object, scenario: str) -> str | None:
    """`text` when it has a known shape, else None. A missing pre-scan check reads as absent."""
    if not isinstance(text, str) or _REASON.fullmatch(text) is None:
        return None
    return PRE_SCAN_ABSENT if text == _PRE_SCAN_MISSING and scenario == "MASK-SCAN" else text


def _count(value: object, *, minimum: int) -> int | None:
    """An int that is not a bool and at least `minimum`, else None. NaN and floats are None."""
    return value if type(value) is int and value >= minimum else None


def _read_json(path: Path) -> dict | None:
    try:
        doc = cand.strict_json(path.read_bytes())
    except (OSError, ValueError):
        return None
    return doc if isinstance(doc, dict) else None


# --- the displayed-coordinate rule (plan 5.4) ---------------------------------------------------


def _delivered_ok(scenario: str, rows: int, delivered: Mapping[str, int]) -> bool:
    if scenario == "SUBSET-MASK":
        parents = scenarios.subset_parent_count(rows)
        return set(delivered) == {"customers", "orders"} and (
            delivered["customers"] == parents and delivered["orders"] <= rows
        )
    return dict(delivered) == {"customers": rows}


def coordinate_problem(cell: Mapping[str, Any]) -> str | None:
    """Why a measured cell is not at the coordinate it shows, or None."""
    scenario, rows = cell["scenario"], cell["rows_per_table"]
    labels = {n: label for label, n in scenarios.SIZES.items()}
    path = cell["evidence"]["path"]
    head = RECORDS_PREFIX + "/"
    parts = path[len(head) : -1].split("/") if path.startswith(head) and path.endswith("/") else []
    if len(parts) != 5 or parts[1:] != [scenario, labels.get(rows), cell["class"], cell["host"]]:
        return "displayed coordinate: record path"
    if cell["input_rows"] != dict.fromkeys(scenarios.SCENARIOS[scenario].tables, rows):
        return "displayed coordinate: input rows"
    if not _delivered_ok(scenario, rows, cell["delivered_rows"]):
        return "displayed coordinate: delivered rows"
    return None


# --- one attempt to one cell --------------------------------------------------------------------


@dataclass(frozen=True)
class _Campaign:
    manifest: _release.Manifest
    records: Path
    commit: str
    provisional: bool  # provisional mode: provisional attempts are accepted


def _timed_run(run: object, scenario: str) -> dict:
    """One timed invocation, validated: its figures, route, delivered table and checks."""
    if not isinstance(run, dict):
        raise _Unqualified(RUN_UNUSABLE)
    if run.get("state") != "ok":
        raise _Unqualified(safe_reason(run.get("reason"), scenario) or RUN_UNUSABLE)
    wall, peak = _count(run.get("wall_ns"), minimum=1), _count(run.get("peak_rss_bytes"), minimum=1)
    checks, delivered, route = run.get("checks"), run.get("delivered"), run.get("route")
    tables = scenarios.SCENARIOS[scenario].delivered
    if (
        wall is None or peak is None or not isinstance(checks, dict)
        or not isinstance(delivered, dict) or set(delivered) != set(tables)
    ):  # fmt: skip
        raise _Unqualified(RUN_UNUSABLE)
    for name in scenarios.REQUIRED_CHECKS[scenario]:
        if name not in checks:
            raise _Unqualified(
                safe_reason(f"required check {name} missing", scenario) or RUN_UNUSABLE
            )
        if checks[name] is not True:
            raise _Unqualified(f"guard failed: {name}")
    bad = next((n for n, passed in checks.items() if passed is not True), None)
    if bad is not None:
        raise _Unqualified(safe_reason(f"guard failed: {bad}", scenario) or RUN_UNUSABLE)
    rows, sizes = {}, {}
    for table in tables:
        entry = delivered[table]
        if not isinstance(entry, dict):
            raise _Unqualified(RUN_UNUSABLE)
        count, size = _count(entry.get("rows"), minimum=0), _count(entry.get("bytes"), minimum=1)
        if count is None or size is None:
            raise _Unqualified(RUN_UNUSABLE)
        rows[table], sizes[table] = count, size
    return {"wall": wall, "peak": peak, "route": _route_view(route), "rows": rows, "bytes": sizes}


_EXECUTION_MODES = ("full_frame", "sequential", "out_of_core", "chunked", "other")
_NATIVE_STATES = ("pandas", "native", "unified_slice")
_SAFE_REF = re.compile(r"[a-z][a-z0-9_.]{0,63}")


def _one_of(value: object, allowed: Sequence[str]) -> bool:
    return value is None or (isinstance(value, str) and value in allowed)


def _flag(value: object) -> bool:
    return value is None or type(value) is bool


def _route_view(route: object) -> dict | None:
    """The public part of an observed route: the four fields the page shows, each checked.

    A field the engine adds later is dropped, not copied and not refused. Raises `_Unqualified`
    when a shown field has the wrong type. `None` stays `None` (no route observed).
    """
    if route is None:
        return None
    native = route.get("native") if isinstance(route, dict) else None
    reason = route.get("route_reason") if isinstance(route, dict) else None
    if (
        not isinstance(route, dict)
        or not _one_of(route.get("execution_mode"), _EXECUTION_MODES)
        or not (reason is None or (isinstance(reason, str) and _SAFE_REF.fullmatch(reason)))
        or not _flag(route.get("chunked"))
        or not (native is None or isinstance(native, dict))
        or (native is not None and not (_flag(native.get("applicable")) and _one_of(native.get("state"), _NATIVE_STATES)))
    ):  # fmt: skip
        raise _Unqualified(RUN_UNUSABLE)
    view = {k: route.get(k) for k in ("execution_mode", "route_reason", "chunked")}
    view["native"] = None if native is None else {k: native.get(k) for k in ("applicable", "state")}
    return view


def _timed_set(doc: Mapping[str, Any], scenario: str) -> list[dict]:
    invocations = doc.get("invocations")
    if not isinstance(invocations, list):
        raise _Unqualified(UNUSABLE)
    timed = [i for i in invocations if isinstance(i, dict) and i.get("kind") == "timed"]
    if len(timed) != scenarios.TIMED_RUNS:  # a warmup is never one of them
        raise _Unqualified("timed runs missing")
    runs = [_timed_run(run, scenario) for run in timed]
    ids = [i.get("invocation_id") for i in invocations if isinstance(i, dict)]
    if any(not isinstance(n, str) or not n for n in ids) or len(set(ids)) != len(ids):
        raise _Unqualified(RUN_UNUSABLE)  # a copied invocation is not another measurement
    if len({json.dumps(r["route"], sort_keys=True) for r in runs}) != 1:
        raise _Unqualified("route changed between runs")
    if len({tuple(sorted(r["rows"].items())) for r in runs}) != 1:
        raise _Unqualified("delivered rows changed between runs")
    return runs


def _inputs(doc: Mapping[str, Any], key: Sequence[str], c: _Campaign) -> tuple[dict, dict]:
    """Rows and bytes per source table, with the fixture digests checked against the manifest."""
    scenario, size = key[0], key[1]
    entries = doc.get("input")
    if not isinstance(entries, list) or doc.get("pipeline_sha256") != scenarios.pipeline_sha256(
        scenario
    ):
        raise _Unqualified(DIFFERS if isinstance(entries, list) else UNUSABLE)
    rows, sizes = {}, {}
    pinned = c.manifest.fixture_sha256.get(size, {})
    tables = scenarios.SCENARIOS[scenario].tables
    if not all(isinstance(e, dict) for e in entries) or sorted(
        str(e.get("table")) for e in entries
    ) != sorted(tables):
        raise _Unqualified(UNUSABLE)
    for table in tables:
        found = [e for e in entries if isinstance(e, dict) and e.get("table") == table]
        if len(found) != 1:
            raise _Unqualified(UNUSABLE)
        entry = found[0]
        rows[table], sizes[table] = (
            _count(entry.get("rows"), minimum=0),
            _count(entry.get("bytes"), minimum=0),
        )
        if rows[table] is None or sizes[table] is None:
            raise _Unqualified(UNUSABLE)
        file = fixtures.table_file(table)
        digest = entry.get("sha256")
        if not c.provisional and (
            entry.get("file") != file or digest is None or digest != pinned.get(file)
        ):
            raise _Unqualified(DIFFERS)
    return rows, sizes


def _measured(doc: Mapping[str, Any], key: Sequence[str], base: dict, c: _Campaign) -> dict:
    scenario, size, cls, host = key
    where = {
        "campaign": c.manifest.campaign, "scenario": scenario, "size": size, "cls": cls,
        "host": host,
    }  # fmt: skip
    input_rows, input_bytes = _inputs(doc, key, c)
    runs = _timed_set(doc, scenario)
    walls = [r["wall"] for r in runs]
    order = sorted(range(len(runs)), key=lambda n: (walls[n], n))
    median_run = runs[order[len(order) // 2]]
    median_s = walls[order[len(order) // 2]] / 1e9
    tables = scenarios.SCENARIOS[scenario].delivered
    denominator = scenarios.denominator_rows(scenario, base["rows_per_table"])
    cell = {
        **base,
        "state": "measured",
        "reason": None,
        "timed_ns": walls,
        "timed_memory": [r["peak"] for r in runs],
        "timed_delivered_bytes": {t: [r["bytes"][t] for r in runs] for t in tables},
        "input_rows": input_rows,
        "input_bytes": input_bytes,
        "delivered_rows": runs[0]["rows"],
        "denominator_rows": denominator,
        "route": runs[0]["route"],
        "high_variance": max(walls) / min(walls) > scenarios.HIGH_VARIANCE_RATIO,
        "evidence": {
            "path": _attempt.cell_folder(Path(RECORDS_PREFIX), where).as_posix() + "/",
            "commit": c.commit,
        },
        "median_s": median_s,
        "min_s": min(walls) / 1e9,
        "max_s": max(walls) / 1e9,
        "rows_per_s": denominator / median_s,
        "memory": {"value": max(r["peak"] for r in runs), "unit": "bytes", "label": MEMORY_LABEL},
        "delivered_bytes": {"label": BYTES_LABEL, "tables": median_run["bytes"]},
    }
    problem = coordinate_problem(cell)
    if problem is not None:
        raise _Unqualified(problem)
    return cell


def _check_campaign(doc: Mapping[str, Any], c: _Campaign) -> None:
    """Campaign-level faults: provisional data in release mode, another candidate."""
    if doc["provisional"]:
        if not c.provisional:
            raise Refused("provisional attempt in release mode")
        return
    release, candidate = doc.get("release"), c.manifest.candidate
    want = {k: candidate[k] for k in ("cli_version", "engine_tag", "sha256sums_sha256")}
    want["manifest_sha256"] = c.manifest.sha256
    if not isinstance(release, dict) or any(release.get(k) != v for k, v in want.items()):
        raise Refused("attempt on a candidate other than the manifest's")


def _attempt_cell(doc: Mapping[str, Any], key: Sequence[str], base: dict, c: _Campaign) -> dict:
    scenario = key[0]
    state, reason = doc["state"], doc.get("reason")
    if state == "ok":
        return _measured(doc, key, base, c)
    if state == "timeout":
        return {**base, "state": "timeout", "reason": "Did not finish in 2 h"}
    if (
        state == "refused"
        and isinstance(reason, str)
        and (reason == _supervise.CODE_UNAVAILABLE or reason in _capacity_codes())
    ):
        text = (
            reason if reason == _supervise.CODE_UNAVAILABLE else f"Refused at this size: {reason}"
        )
        return {**base, "state": "refused", "reason": text}
    known = safe_reason(reason, scenario)
    ours = state == "refused" and isinstance(reason, str) and _PREFLIGHT.fullmatch(reason)
    if known is not None and (state in ("failed", "not_measured") or ours):
        return {**base, "state": "not_measured", "reason": known}
    raise _Unqualified(UNUSABLE)


def _capacity_codes() -> frozenset[str]:
    return _supervise.default_capacity_codes()


def _cell(key: tuple[str, str, str, str], c: _Campaign) -> tuple[dict, Mapping[str, Any] | None]:
    """The cell for one manifest key, and the host block of its attempt when it has one."""
    scenario, size, cls, host = key
    base = {
        "scenario": scenario, "rows_per_table": scenarios.SIZES[size], "class": cls, "host": host,
        "note": None,
    }  # fmt: skip
    where = {
        "campaign": c.manifest.campaign, "scenario": scenario, "size": size, "cls": cls,
        "host": host,
    }  # fmt: skip
    folder = _attempt.cell_folder(c.records, where)
    stub = {**base, "state": "not_measured"}
    if not (folder / _attempt.STARTED).is_file():
        return {**stub, "reason": "not run"}, None
    if not (folder / _attempt.ATTEMPT).exists():
        return {**stub, "reason": "attempt interrupted"}, None
    doc = _read_json(folder / _attempt.ATTEMPT)
    want_cell = {
        "campaign": c.manifest.campaign,
        "scenario": scenario,
        "size": size,
        "cls": cls,
        "host": host,
    }
    if (
        doc is None or not _release.same_json(doc.get("schema"), _attempt.RECORD_SCHEMA)
        or type(doc.get("provisional")) is not bool
        or not isinstance(doc.get("cell"), dict)
        or any(doc["cell"].get(k) != v for k, v in want_cell.items())
        or not isinstance(doc.get("state"), str)
    ):  # fmt: skip
        return {**stub, "reason": UNUSABLE}, None
    _check_campaign(doc, c)
    host_block = doc.get("host") if isinstance(doc.get("host"), dict) else None
    try:
        return _attempt_cell(doc, key, base, c), host_block
    except _Unqualified as why:
        return {**stub, "reason": str(why)}, host_block


# --- repeatability, classes, scenarios -----------------------------------------------------------


def _median_ns(cells: Mapping[tuple, dict], key: tuple) -> int | None:
    cell = cells.get(key)
    if cell is None or cell["state"] != "measured":
        return None
    return sorted(cell["timed_ns"])[len(cell["timed_ns"]) // 2]


def _repeatability(cells: Sequence[dict]) -> dict[str, str]:
    """`passed`, `failed` or `not_shown` per host. A host passes only when every class it ran does."""
    index = {(x["scenario"], x["rows_per_table"], x["class"], x["host"]): x for x in cells}
    size = scenarios.SIZES[REPEAT_SIZE]
    outcomes: dict[str, set[str]] = {}
    for cls, host in sorted({(x["class"], x["host"]) for x in cells}):
        base = _median_ns(index, (REPEAT_BASE, size, cls, host))
        repeat = _median_ns(index, (REPEAT_SCENARIO, size, cls, host))
        if base is None or repeat is None:
            result = "not_shown"
        else:
            # Integer nanoseconds, so exactly 10% is a pass.
            over = 100 * abs(repeat - base) > REPEAT_TOLERANCE_PERCENT * base
            result = "failed" if over else "passed"
        outcomes.setdefault(host, set()).add(result)
    return {
        host: "failed" if "failed" in seen else "passed" if seen == {"passed"} else "not_shown"
        for host, seen in sorted(outcomes.items())
    }


def _apply_repeatability(cells: list[dict], outcome: Mapping[str, str]) -> list[dict]:
    result = []
    for x in cells:
        state = outcome[x["host"]]
        if state == "failed":
            keep = ("scenario", "rows_per_table", "class", "host", "note")
            x = {
                **{k: x[k] for k in keep},
                "state": "not_measured",
                "reason": "host failed repeatability",
            }
        elif state == "not_shown":
            x = {**x, "note": "repeatability not shown"}
        result.append(x)
    return result


def _classes(
    cells: Sequence[dict], hosts: Mapping[tuple[str, str], Mapping[str, Any] | None]
) -> list[dict]:
    out = []
    for cls, host in sorted(
        {(x["class"], x["host"]) for x in cells},
        key=lambda p: (list(scenarios.CLASSES).index(p[0]), p[1]),
    ):
        machine, block = scenarios.CLASSES[cls], hosts.get((cls, host)) or {}
        memory, kind = _count(block.get("mem_bytes"), minimum=1), block.get("machine_type")
        out.append(
            {
                "id": cls,
                "label": machine.label,
                "label_unit": machine.label.split()[-1],
                "logical_cpus": machine.cpus,
                "nominal_bytes": machine.nominal_bytes or _limits.LAPTOP_HW_MEMSIZE,
                "host": host,
                "host_type": machine.host,
                "machine_type": kind
                if isinstance(kind, str) and kind in _limits.GCP_MACHINE_TYPES
                else None,
                "observed_memory_bytes": memory,
                "how_applied": "cgroup limit"
                if block.get("cgroup_unlimited") is False
                else "whole machine, no limit",
            }
        )
    return out


def _scenario_block(name: str) -> dict:
    scenario = scenarios.SCENARIOS[name]
    generate = not scenario.tables
    return {
        "id": name,
        "label": name,
        "description": scenario.flow,
        "strategies": list(scenarios.GENERATE_STRATEGIES if generate else scenarios.STRATEGIES),
        "denominator": "output_rows" if generate else "input_rows",
    }


def headline_holds(cells: Sequence[dict]) -> bool:
    """MASK and GENERATE measured at 1M and 10M on Large, Medium and Laptop (plan 5.8)."""
    measured = {
        (x["scenario"], x["rows_per_table"], x["class"]) for x in cells if x["state"] == "measured"
    }
    return all(
        (s, scenarios.SIZES[z], k) in measured
        for s in HEADLINE_SCENARIOS for z in HEADLINE_SIZES for k in HEADLINE_CLASSES
    )  # fmt: skip


# --- the file -----------------------------------------------------------------------------------


def _check_listed(manifest: _release.Manifest, records: Path) -> None:
    root = records / manifest.campaign
    for path in sorted(root.glob("*/*/*/*")) if root.is_dir() else ():
        if path.is_dir() and tuple(path.relative_to(root).parts) not in manifest.cells:
            raise Refused("attempt folder not in the manifest")


def _order(key: tuple[str, str, str, str]) -> tuple:
    scenario, size, cls, host = key
    return (
        list(scenarios.SCENARIOS).index(scenario), list(scenarios.SIZES).index(size),
        list(scenarios.CLASSES).index(cls), host,
    )  # fmt: skip


def publish(
    manifest: _release.Manifest, records: Path, *, commit: str, provisional: bool = False,
    require_published: bool = False,
) -> dict:  # fmt: skip
    """The site data file as a dict. Raises `Refused` on a campaign-level fault."""
    _check_listed(manifest, records)
    c = _Campaign(manifest, records, commit, provisional)
    hosts: dict[tuple[str, str], Mapping[str, Any] | None] = {}
    cells = []
    for key in sorted(manifest.cells, key=_order):
        cell, block = _cell(key, c)
        cells.append(cell)
        if (key[2], key[3]) not in hosts or hosts[(key[2], key[3])] is None:
            hosts[(key[2], key[3])] = block
    repeat = _repeatability(cells)
    cells = _apply_repeatability(cells, repeat)
    published = headline_holds(cells) and not provisional
    if require_published and not published:
        raise Refused("published asked for but the headline rule does not hold")
    doc: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "generated_by": GENERATED_BY,
        "release_version": manifest.candidate["cli_version"],
        "evidence": {"repository": REPOSITORY, "commit": commit, "campaign": manifest.campaign},
        "status": "published" if published else "placeholder",
        "classes": _classes(cells, hosts),
        "scenarios": [
            _scenario_block(n)
            for n in scenarios.SCENARIOS
            if any(x["scenario"] == n for x in cells)
        ],
        "cells": cells,
        "repeatability": repeat,
    }
    if provisional:
        doc["provisional"] = True
    return doc


def render(doc: Mapping[str, Any]) -> bytes:
    return (json.dumps(doc, indent=2, sort_keys=True, allow_nan=False) + "\n").encode()


def _write(path: Path, data: bytes) -> None:
    """Replace `path` in one step through a staging file nobody else names."""
    fd, name = tempfile.mkstemp(dir=path.parent, prefix=path.name + ".", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
        os.chmod(name, 0o644)
        os.replace(name, path)
    except BaseException:
        Path(name).unlink(missing_ok=True)
        raise


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="scripts.bench.publish", description=__doc__)
    parser.add_argument("--campaign", required=True, type=Path, help="the campaign manifest")
    parser.add_argument("--records", type=Path, default=Path(RECORDS_PREFIX))
    parser.add_argument("--provisional", action="store_true", help="accept provisional attempts")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--out", type=Path, help="write the site data file here")
    mode.add_argument("--check", type=Path, help="require this file to equal a fresh publish")
    parser.add_argument("--evidence-commit", help="the 40-hex commit that holds the records")
    parser.add_argument("--require-published", action="store_true")
    return parser


def _fail(text: str, code: int = EXIT_REFUSED) -> int:
    print(text, file=sys.stderr)
    return code


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    commit = args.evidence_commit
    if not isinstance(commit, str) or _COMMIT.fullmatch(commit) is None:
        return _fail("--evidence-commit must be 40 lowercase hex characters", EXIT_USAGE)
    try:
        manifest = _release.read_manifest(args.campaign)
    except _release.ManifestRefused as refusal:
        return _fail(f"refused: {refusal}")
    try:
        doc = publish(
            manifest, args.records, commit=commit, provisional=args.provisional,
            require_published=args.require_published,
        )  # fmt: skip
    except Refused as refusal:
        return _fail(f"refused: {refusal}")
    data = render(doc)
    if args.check is not None:
        try:
            existing = args.check.read_bytes()
        except OSError:
            return _fail("performance file unreadable")
        return 0 if data == existing else _fail("performance file differs")
    _write(args.out, data)
    print(f"wrote {args.out.name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
