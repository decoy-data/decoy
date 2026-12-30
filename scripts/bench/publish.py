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
attempt folder the manifest does not list, or `--require-published` when a required
job of the small set is not measured.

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
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from packaging_tools import candidate as cand
from scripts.bench import _attempt, _limits, _release, calibrate, fixtures, scenarios, supervise
from scripts.bench._publish_checks import (
    PREFLIGHT,
    UNUSABLE,
    Unqualified,
    count,
    safe_reason,
    timed_set,
)

from decoy.distribution.release_identity import CLI_REPO

SCHEMA_VERSION = 1
GENERATED_BY = "scripts/bench/publish.py"
REPOSITORY = CLI_REPO
RECORDS_PREFIX = "docs/records/perf-guide"
MEMORY_LABEL = (
    f"highest sampled RSS of the process tree, 100 ms, highest of {scenarios.TIMED_RUNS} timed runs"
)
BYTES_LABEL = "from the median run"
REPEAT_TOLERANCE_PERCENT = 10  # the repeat median may differ from the MASK median by at most this
EXIT_REFUSED, EXIT_USAGE = 1, 2
DIFFERS = "fixture or pipeline differs from the manifest"
NOT_THE_CLASS = "machine facts differ from the class"
SHARED_ID = "invocation id is shared with another attempt"
# Files that are evidence. `--out` never replaces one.
RECORD_FILES = (_attempt.STARTED, _attempt.ATTEMPT, _attempt.COMMANDS, calibrate.RECORD_NAME)
_COMMIT = re.compile(r"[0-9a-f]{40}")


class Refused(Exception):
    """A campaign-level fault. The text is fixed: no path, key or value."""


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


def _inputs(doc: Mapping[str, Any], key: Sequence[str], c: _Campaign) -> tuple[dict, dict]:
    """Rows and bytes per source table, with the fixture digests checked against the manifest."""
    scenario, size = key[0], key[1]
    entries = doc.get("input")
    if not isinstance(entries, list) or doc.get("pipeline_sha256") != scenarios.pipeline_sha256(
        scenario
    ):
        raise Unqualified(DIFFERS if isinstance(entries, list) else UNUSABLE)
    rows, sizes = {}, {}
    pinned = c.manifest.fixture_sha256.get(size, {})
    tables = scenarios.SCENARIOS[scenario].tables
    if not all(isinstance(e, dict) for e in entries) or sorted(
        str(e.get("table")) for e in entries
    ) != sorted(tables):
        raise Unqualified(UNUSABLE)
    for table in tables:
        found = [e for e in entries if isinstance(e, dict) and e.get("table") == table]
        if len(found) != 1:
            raise Unqualified(UNUSABLE)
        entry = found[0]
        rows[table], sizes[table] = (
            count(entry.get("rows"), minimum=0),
            count(entry.get("bytes"), minimum=1),
        )
        if rows[table] is None or sizes[table] is None:
            raise Unqualified(UNUSABLE)
        file = fixtures.table_file(table)
        digest = entry.get("sha256")
        if not doc["provisional"] and (
            entry.get("file") != file or digest is None or digest != pinned.get(file)
        ):
            raise Unqualified(DIFFERS)
    return rows, sizes


def _measured(doc: Mapping[str, Any], key: Sequence[str], base: dict, c: _Campaign) -> dict:
    scenario, size, cls, host = key
    where = {
        "campaign": c.manifest.campaign, "scenario": scenario, "size": size, "cls": cls,
        "host": host,
    }  # fmt: skip
    input_rows, input_bytes = _inputs(doc, key, c)
    identity = None if doc["provisional"] else _release._identity(c.manifest.candidate)
    runs = timed_set(doc, scenario, identity)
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
        raise Unqualified(problem)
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
        if not _limits.record_fits_class(scenarios.CLASSES[key[2]], doc.get("host")):
            raise Unqualified(NOT_THE_CLASS)
        return _measured(doc, key, base, c)
    if state == "timeout":
        return {**base, "state": "timeout", "reason": "Did not finish in 2 h"}
    if (
        state == "refused"
        and isinstance(reason, str)
        and (reason == supervise.CODE_UNAVAILABLE or reason in _capacity_codes())
    ):
        text = reason if reason == supervise.CODE_UNAVAILABLE else f"Refused at this size: {reason}"
        return {**base, "state": "refused", "reason": text}
    known = safe_reason(reason, scenario)
    ours = state == "refused" and isinstance(reason, str) and PREFLIGHT.fullmatch(reason)
    if known is not None and (state in ("failed", "not_measured") or ours):
        return {**base, "state": "not_measured", "reason": known}
    raise Unqualified(UNUSABLE)


def _capacity_codes() -> frozenset[str]:
    return supervise.default_capacity_codes()


def _invocation_ids(doc: Mapping[str, Any]) -> frozenset[str]:
    runs = doc.get("invocations")
    ids = (
        (r.get("invocation_id") for r in runs if isinstance(r, dict))
        if isinstance(runs, list)
        else ()
    )
    return frozenset(i for i in ids if isinstance(i, str) and i)


def _refuse_shared_ids(cells: Sequence[dict], ids: Sequence[frozenset[str]]) -> list[dict]:
    """A run counts once in the campaign: two attempts that name one id are both not measured."""
    seen = Counter(i for found in ids for i in found)
    keep = ("scenario", "rows_per_table", "class", "host", "note")
    return [
        {**{k: x[k] for k in keep}, "state": "not_measured", "reason": SHARED_ID}
        if x["state"] == "measured" and any(seen[i] > 1 for i in found)
        else x
        for x, found in zip(cells, ids, strict=True)
    ]


def _cell(
    key: tuple[str, str, str, str], c: _Campaign
) -> tuple[dict, Mapping[str, Any] | None, frozenset[str]]:
    """The cell for one manifest key, and the host block and invocation ids of its attempt."""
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
        return {**stub, "reason": "not run"}, None, frozenset()
    if not (folder / _attempt.ATTEMPT).exists():
        return {**stub, "reason": "attempt interrupted"}, None, frozenset()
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
        return {**stub, "reason": UNUSABLE}, None, frozenset()
    _check_campaign(doc, c)
    host_block = doc.get("host") if isinstance(doc.get("host"), dict) else None
    ids = _invocation_ids(doc)
    try:
        return _attempt_cell(doc, key, base, c), host_block, ids
    except Unqualified as why:
        return {**stub, "reason": str(why)}, host_block, ids


# --- repeatability, classes, scenarios -----------------------------------------------------------


def _median_ns(cells: Mapping[tuple, dict], key: tuple) -> int | None:
    cell = cells.get(key)
    if cell is None or cell["state"] != "measured":
        return None
    return sorted(cell["timed_ns"])[len(cell["timed_ns"]) // 2]


def _repeatability(cells: Sequence[dict]) -> dict[str, str]:
    """`passed`, `failed` or `not_shown` per host. A host passes only when every class it ran does."""
    index = {(x["scenario"], x["rows_per_table"], x["class"], x["host"]): x for x in cells}
    size = scenarios.SIZES[scenarios.REPEAT_SIZE]
    outcomes: dict[str, set[str]] = {}
    for cls, host in sorted({(x["class"], x["host"]) for x in cells}):
        base = _median_ns(index, (scenarios.REPEAT_BASE, size, cls, host))
        repeat = _median_ns(index, (scenarios.REPEAT_SCENARIO, size, cls, host))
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
        # A capped scope shows its own limit; the machine's `MemTotal` would overstate the class.
        capped = count(block.get("memory_limit_bytes"), minimum=1)
        memory = capped or count(block.get("mem_bytes"), minimum=1)
        kind = block.get("machine_type")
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
                if isinstance(kind, str) and kind in _limits.PUBLISHED_MACHINE_IDS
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
    """What the site can read: one cell for each place of the small set, and every required job
    measured. An optional job may be in any state: a run that did not finish is a result too.

    No coordinate may be listed twice, because the page has one place for it.
    """
    places = Counter((x["scenario"], x["rows_per_table"], x["class"]) for x in cells)
    if any(n > 1 for n in places.values()):
        return False
    measured = {
        (x["scenario"], x["rows_per_table"], x["class"]) for x in cells if x["state"] == "measured"
    }
    for s, z in scenarios.SMALL_SET:
        for k in scenarios.SMALL_SET_CLASSES:
            place = (s, scenarios.SIZES[z], k)
            if places[place] != 1 or (
                (s, z) not in scenarios.OPTIONAL_JOBS and place not in measured
            ):
                return False
    return True


# --- the file -----------------------------------------------------------------------------------


def _check_listed(manifest: _release.Manifest, records: Path) -> None:
    root = records / manifest.campaign
    for path in sorted(root.glob("*/*/*/*")) if root.is_dir() else ():
        parts = tuple(path.relative_to(root).parts)
        # `calibrate.py` writes its records beside the cells, at the same depth.
        if path.is_dir() and parts[0] != calibrate.FOLDER and parts not in manifest.cells:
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
    ids = []
    for key in sorted(manifest.cells, key=_order):
        cell, block, found = _cell(key, c)
        cells.append(cell)
        ids.append(found)
        if (key[2], key[3]) not in hosts or hosts[(key[2], key[3])] is None:
            hosts[(key[2], key[3])] = block
    cells = _refuse_shared_ids(cells, ids)
    repeat = _repeatability(cells)
    cells = _apply_repeatability(cells, repeat)
    published = headline_holds(cells) and not provisional
    if require_published and not published:
        raise Refused("published asked for but the small set is not all measured")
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


def _is_evidence(out: Path, campaign: Path, records: Path) -> bool:
    """True when writing `out` would replace the manifest or a record. The write replaces the
    directory entry, so the folder is resolved and the name is kept."""
    target = out.parent.resolve() / out.name
    if target in (campaign.resolve(), campaign.parent.resolve() / campaign.name):
        return True
    return target.name in RECORD_FILES and target.is_relative_to(records.resolve())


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
    if args.out is not None and _is_evidence(args.out, args.campaign, args.records):
        return _fail("refused: --out names the manifest or a record")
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
