"""Write the campaign manifest of the small set, and print the run commands in order.

    python -m scripts.bench.manifest --campaign c1 --candidate candidate.json --out manifest.json

The cells are `scenarios.SMALL_SET` on `SMALL_SET_CLASSES`, plus MASK-REPEAT for each class. The
fixtures are written (or found) here, so their digests come from the files the runs read. Each
linked size needs its `calibrate.py` record first. The manifest is written once, checked by the
reader the runs use, and an existing file is never replaced: it is frozen before the first run.

Run it on the machine that runs the campaign. Commit the file before any timed run.
"""

from __future__ import annotations

import argparse
import json
import shlex
import socket
import sys
from collections.abc import Sequence
from pathlib import Path

from packaging_tools import candidate as cand
from scripts.bench import _release, calibrate, fixtures, scenarios
from scripts.bench.run import DEFAULT_FIXTURES, DEFAULT_RECORDS
from scripts.qa import io as qa_io

Cell = tuple[str, str, str]  # scenario, size, class


class Unready(Exception):
    """The manifest cannot be written yet. The text says what is missing."""


def cells_in_run_order() -> list[Cell]:
    """The required jobs first, then the optional ones, then the repeat, each class by class."""
    jobs = sorted(scenarios.SMALL_SET, key=lambda job: job in scenarios.OPTIONAL_JOBS)
    cells = [
        (s, z, c)
        for c in scenarios.SMALL_SET_CLASSES
        for s, z in jobs
        if (s, z) not in scenarios.OPTIONAL_JOBS
    ]
    cells += [
        (s, z, c)
        for c in scenarios.SMALL_SET_CLASSES
        for s, z in jobs
        if (s, z) in scenarios.OPTIONAL_JOBS
    ]
    repeat = (scenarios.REPEAT_SCENARIO, scenarios.REPEAT_SIZE)
    return cells + [(*repeat, c) for c in scenarios.SMALL_SET_CLASSES]


def cells_to_run(*, skip_optional: bool) -> list[Cell]:
    """The cells that get data and a command. A skipped optional job stays in the manifest, so the
    published file shows it as not run."""
    return [
        c for c in cells_in_run_order()
        if not (skip_optional and (c[0], c[1]) in scenarios.OPTIONAL_JOBS)
    ]  # fmt: skip


def _fixture_digests(cells: Sequence[Cell], root: Path) -> dict[str, dict[str, str]]:
    """The digest of every fixture file a cell reads, by size. The fixtures are written here."""
    digests: dict[str, dict[str, str]] = {}
    for tables, size in sorted({(scenarios.SCENARIOS[s].tables, z) for s, z, _ in cells}):
        if not tables:
            continue
        folder = fixtures.write_fixture(root, tables, scenarios.SIZES[size])
        for entry in fixtures.describe_inputs(folder, tables):
            known = digests.setdefault(size, {}).setdefault(entry["file"], entry["sha256"])
            if known != entry["sha256"]:
                raise Unready(f"two fixtures of size {size} differ in {entry['file']}")
    return digests


def _scoped(cls: str) -> str:
    """The capped scope of a class. `taskset` sets the CPUs, because a user scope on the
    measurement host has no cpuset controller and ignores `AllowedCPUs`."""
    machine = scenarios.CLASSES[cls]
    return (
        f"systemd-run --user --scope -p MemoryMax={machine.nominal_bytes // 2**30}G "
        f"-p MemorySwapMax=0 taskset -c 0-{machine.cpus - 1} "
    )


def calibrate_command(args: argparse.Namespace, size: str) -> str:
    cls = scenarios.SMALL_SET_CLASSES[0]
    words = [
        "python", "-m", "scripts.bench.calibrate", "--decoy", args.decoy, "--size", size,
        "--class", cls, "--campaign", args.campaign, "--host", args.host,
        "--records", str(args.records), "--fixtures", str(args.fixtures),
    ]  # fmt: skip
    return _scoped(cls) + shlex.join(words)


def run_command(args: argparse.Namespace, cell: Cell) -> str:
    """One release attempt in its own capped scope."""
    scenario, size, cls = cell
    words = [
        "python", "-m", "scripts.bench.run", "--manifest", str(args.out), "--dist", args.dist,
        "--candidate", str(args.candidate), "--pubkey", args.pubkey, "--target", args.target,
        "--records", str(args.records), "--fixtures", str(args.fixtures),
        "--cell", f"{scenario}/{size}", "--class", cls,
    ]  # fmt: skip
    return _scoped(cls) + shlex.join(words)


def _subset_references(cells: Sequence[Cell], args: argparse.Namespace) -> dict[str, str]:
    references = {}
    for size in sorted({z for s, z, _ in cells if s == calibrate.SCENARIO}):
        try:
            references[size] = calibrate.read_reference(
                args.records, args.campaign, size, args.host
            )
        except (OSError, ValueError):
            raise Unready(
                f"no usable calibration record for size {size}; run first:\n"
                f"{calibrate_command(args, size)}"
            ) from None
    return references


def build(args: argparse.Namespace, candidate: dict[str, str]) -> dict:
    """The manifest as a dict. Every cell is listed; only the cells to run get data."""
    cells = cells_to_run(skip_optional=args.skip_optional)
    references = _subset_references(cells, args)  # first: the fixtures take long
    return {
        "schema": 1,
        "campaign": args.campaign,
        "candidate": candidate,
        **_release.frozen_values(),
        "cells": [
            {"scenario": s, "size": z, "class": c, "host": args.host}
            for s, z, c in cells_in_run_order()
        ],
        "fixture_sha256": _fixture_digests(cells, args.fixtures),
        "subset_references": references,
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="scripts.bench.manifest", description=__doc__)
    parser.add_argument("--campaign", required=True)
    parser.add_argument("--candidate", required=True, type=Path, help="candidate.json")
    parser.add_argument("--out", required=True, type=Path, help="the manifest to write")
    parser.add_argument("--host", default=socket.gethostname(), help="default: this machine")
    parser.add_argument("--records", type=Path, default=DEFAULT_RECORDS)
    parser.add_argument("--fixtures", type=Path, default=DEFAULT_FIXTURES)
    parser.add_argument(
        "--skip-optional",
        action="store_true",
        help="no data and no commands for the optional 100M job; it is published as not run",
    )
    # Only printed into the commands.
    parser.add_argument("--dist", default="DIST", help="the signed candidate's dist folder")
    parser.add_argument("--pubkey", default="PUBKEY", help="the release public key (PEM)")
    parser.add_argument("--target", default="linux-x86_64")
    parser.add_argument("--decoy", default="LAUNCHER", help="launcher for the calibration run")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.out.exists():
        return _stop("refused: the manifest exists and is never replaced")
    try:
        record = cand.read_candidate(args.candidate)
        doc = build(args, record)
        args.out.parent.mkdir(parents=True, exist_ok=True)
        qa_io.publish_private_once(args.out, (json.dumps(doc, indent=2) + "\n").encode())
        _release.read_manifest(args.out)
    except Unready as why:
        return _stop(f"refused: {why}")
    except _release.ManifestRefused as refusal:
        args.out.unlink()
        return _stop(f"refused: {refusal}")
    for cell in cells_to_run(skip_optional=args.skip_optional):
        print(run_command(args, cell))
    return 0


def _stop(message: str) -> int:
    print(message, file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
