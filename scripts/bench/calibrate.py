"""Subset reference calibration (PERF-GUIDE S3c): one untimed SUBSET-MASK run that freezes a digest.

    python -m scripts.bench.calibrate --decoy "<launcher>" --size 1M --class Small --campaign c1

It runs `validate` and one `run` on the same fixture, job seed and pipeline an attempt uses, with
every SUBSET-MASK check except reference equality. On success it creates

    <records>/<campaign>/calibration/SUBSET-MASK/<size>/<host>/calibration.json

once (an exclusive create) with the parent-set digest. The record holds no wall time and no memory
figure, and it lives outside the cell-key layout, so no timing reader can mistake it for an
attempt. A failed check writes nothing and exits 1; a key that already has a record is refused
(exit 2) before any run, so a reference is never replaced.
"""

from __future__ import annotations

import argparse
import json
import shlex
import shutil
import socket
import sys
import tempfile
from collections.abc import Sequence
from pathlib import Path

from scripts.bench import _attempt, _guard, _limits, fixtures, scenarios
from scripts.qa import io as qa_io

SCENARIO = "SUBSET-MASK"
FOLDER = "calibration"
RECORD_SCHEMA = 1
RECORD_NAME = "calibration.json"
DEFAULT_RECORDS = Path("docs/records/perf-guide")
DEFAULT_FIXTURES = Path.home() / ".cache" / "decoy-bench" / "fixtures"


def _size(text: str) -> str:
    if text not in scenarios.SCENARIOS[SCENARIO].sizes:
        raise argparse.ArgumentTypeError(f"unknown {SCENARIO} size {text!r}")
    return text


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="scripts.bench.calibrate", description=__doc__)
    parser.add_argument("--decoy", required=True, help="launcher command, split like a shell line")
    parser.add_argument("--size", required=True, type=_size)
    parser.add_argument("--class", dest="cls", required=True, choices=sorted(scenarios.CLASSES))
    parser.add_argument("--campaign", required=True)
    parser.add_argument("--host", help="host name for the record key (default: this machine)")
    parser.add_argument("--records", type=Path, default=DEFAULT_RECORDS)
    parser.add_argument("--fixtures", type=Path, default=DEFAULT_FIXTURES)
    return parser


def record_path(records: Path, campaign: str, size: str, host: str) -> Path:
    return records / campaign / FOLDER / SCENARIO / size / host / RECORD_NAME


def read_reference(records: Path, campaign: str, size: str, host: str) -> str:
    """The digest of the record at this place. `ValueError` or `OSError` when there is none, or it
    was made for another size or row count."""
    doc = json.loads(record_path(records, campaign, size, host).read_text())
    expected = {"schema": RECORD_SCHEMA, "size": size, "rows": scenarios.SIZES[size]}
    if not isinstance(doc, dict) or any(doc.get(k) != v for k, v in expected.items()):
        raise ValueError("calibration record is for another size")
    digest = doc.get("digest")
    if not isinstance(digest, str) or len(digest) != 64 or set(digest) - set("0123456789abcdef"):
        raise ValueError("calibration record has no digest")
    return digest


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    host_name = args.host or socket.gethostname()
    target = record_path(args.records, args.campaign, args.size, host_name)
    if target.exists():  # before any run or fixture write; the exclusive create still guards a race
        return _stop("refused: a calibration record exists for this key", 2)
    rows = scenarios.SIZES[args.size]
    machine = scenarios.CLASSES[args.cls]
    facts = _limits.read_host(sys.platform)
    failures = _limits.check_host(machine, facts)
    workdir = Path(tempfile.mkdtemp(prefix="decoy-calibrate-"))
    try:
        _, resource_check = _limits.class_check(machine, facts, Path(sys.executable), workdir)
        fixture = fixtures.write_fixture(args.fixtures, scenarios.SCENARIOS[SCENARIO].tables, rows)
        key = {
            "campaign": args.campaign,
            "scenario": SCENARIO,
            "size": args.size,
            "cls": args.cls,
            "host": host_name,
        }
        return _calibrate(args, key, rows, fixture, failures, resource_check, workdir, target)
    except _attempt.AttemptRefused as refusal:
        return _stop(f"refused: {refusal}", 2)
    finally:
        shutil.rmtree(workdir, ignore_errors=True)


def _calibrate(args, key, rows, fixture, failures, resource_check, workdir, target) -> int:
    scenario = scenarios.SCENARIOS[SCENARIO]
    timeout_s = scenarios.TIMEOUT_SECONDS
    with _attempt.prepared_attempt(
        key,
        fixture_dir=fixture,
        scratch=workdir / "attempt",
        launcher=shlex.split(args.decoy),
        rows=rows,
        class_failures=failures,
    ) as ready:
        if ready.refusal is not None:
            return _stop(f"refused: {ready.refusal}", 2)
        state, reason = _attempt.validate_pipeline(ready, timeout_s)
        if state != _attempt.OK:
            return _stop(f"calibration failed: {reason}", 1)
        inv = ready.scratch / "inv-0"
        (inv / "out").mkdir(parents=True)
        context = _attempt.AttemptContext(SCENARIO, rows, ready.fixture_dir, ready.pipeline)
        record = _attempt.run_invocation(
            "calibration", inv, ready.run, ready.env, scenario.delivered,
            timeout_s=timeout_s, check=_guard.make_check(SCENARIO, calibration=True),
            context=context, resource_check=resource_check,
        )  # fmt: skip
        if record["state"] != _attempt.OK:
            return _stop(f"calibration failed: {record['reason']}", 1)
    doc = {
        "schema": RECORD_SCHEMA,
        "size": args.size,
        "rows": rows,
        "digest": record["facts"]["subset_digest"],
        "cli_version": record["cli_version"],
        "engine_version": record["engine_version"],
        "commit": _attempt.current_commit(),
        "provisional": True,
    }
    return _write_once(target, doc)


def _write_once(target: Path, doc: dict) -> int:
    target.parent.mkdir(parents=True, exist_ok=True)
    try:
        qa_io.publish_private_once(
            target, (json.dumps(doc, indent=2, sort_keys=True) + "\n").encode()
        )
    except qa_io.AlreadyPublished:
        return _stop("refused: a calibration record exists for this key", 2)
    print(f"{SCENARIO}/{doc['size']}: calibrated, digest {doc['digest']}")
    return 0


def _stop(message: str, code: int) -> int:
    print(message, file=sys.stderr)
    return code


if __name__ == "__main__":
    raise SystemExit(main())
