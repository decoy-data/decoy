"""Benchmark entry point (PERF-GUIDE S2c, S3a-2). Two modes, never both.

Provisional (a developer's own launcher; every record says `provisional: true`):

    python -m scripts.bench.run --provisional --decoy "<launcher>" --cell MASK/1M --class Small

Release (a campaign manifest and a signed candidate; the launcher and the bundle Python come only
from the verified install, so there is no `--decoy`, `--python` or `--campaign` here):

    python -m scripts.bench.run --manifest M --dist DIR --candidate candidate.json \\
        --pubkey release.pem --target linux-x86_64 --cell MASK/1M --class Small

The publisher and the site check refuse provisional records as release evidence.
"""

from __future__ import annotations

import argparse
import re
import shlex
import shutil
import socket
import sys
import tempfile
from collections.abc import Sequence
from pathlib import Path

from scripts.bench import _attempt, _guard, _limits, _release, fixtures, scenarios

DEFAULT_RECORDS = Path("docs/records/perf-guide")
DEFAULT_FIXTURES = Path.home() / ".cache" / "decoy-bench" / "fixtures"
RELEASE_ONLY = ("dist", "candidate", "pubkey", "target")
PROVISIONAL_ONLY = ("decoy", "python", "campaign", "subset_reference")
_HEX64 = re.compile(r"[0-9a-f]{64}")


def parse_cell(text: str) -> tuple[str, str]:
    scenario, _, size = text.partition("/")
    if scenario not in scenarios.SCENARIOS or size not in scenarios.SCENARIOS[scenario].sizes:
        raise argparse.ArgumentTypeError(f"unknown cell {text!r}")
    return scenario, size


def _digest(text: str) -> str:
    if _HEX64.fullmatch(text) is None:
        raise argparse.ArgumentTypeError("expected 64 lowercase hex characters")
    return text


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="scripts.bench.run", description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--provisional", action="store_true")
    mode.add_argument("--manifest", type=Path, help="campaign manifest (release mode)")
    parser.add_argument("--cell", required=True, type=parse_cell, help="SCENARIO/SIZE")
    parser.add_argument("--class", dest="cls", required=True, choices=sorted(scenarios.CLASSES))
    parser.add_argument(
        "--host", help="host name for the cell key (default: this machine; release: must be it)"
    )
    parser.add_argument("--records", type=Path, default=DEFAULT_RECORDS)
    parser.add_argument("--fixtures", type=Path, default=DEFAULT_FIXTURES)
    prov = parser.add_argument_group("provisional mode only")
    prov.add_argument("--decoy", help="launcher command, split like a shell line")
    prov.add_argument("--python", help="the bundle's Python (default: this one)")
    prov.add_argument("--campaign", help="campaign id (default: provisional)")
    prov.add_argument(
        "--subset-reference",
        dest="subset_reference",
        type=_digest,
        help="frozen parent-set digest from calibrate.py (required for SUBSET-MASK)",
    )
    rel = parser.add_argument_group("release mode only")
    rel.add_argument("--dist", type=Path, help="the signed candidate's dist folder")
    rel.add_argument("--candidate", type=Path, help="candidate.json")
    rel.add_argument("--pubkey", type=Path, help="the release public key (PEM)")
    rel.add_argument("--target", help="the platform triple to install, as in the version document")
    return parser


def _check_mode_arguments(parser: argparse.ArgumentParser, args: argparse.Namespace) -> None:
    release = args.manifest is not None
    given = {name for name in (*RELEASE_ONLY, *PROVISIONAL_ONLY) if getattr(args, name) is not None}
    foreign = given & set(PROVISIONAL_ONLY if release else RELEASE_ONLY)
    if foreign:
        parser.error(
            "not allowed in this mode: "
            + ", ".join(f"--{n}".replace("_", "-") for n in sorted(foreign))
        )
    needed = RELEASE_ONLY if release else ("decoy",)
    if not release and args.cell[0] == "SUBSET-MASK":
        # Refused here, before `started.json`, so a missing reference spends no cell key.
        needed = (*needed, "subset_reference")
    missing = [n for n in needed if getattr(args, n) is None]
    if missing:
        parser.error(
            "required in this mode: " + ", ".join(f"--{n}".replace("_", "-") for n in missing)
        )


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    _check_mode_arguments(parser, args)
    if args.manifest is not None:
        return _release.run_release(args)
    scenario_id, size = args.cell
    scenario = scenarios.SCENARIOS[scenario_id]
    rows = scenarios.SIZES[size]
    machine = scenarios.CLASSES[args.cls]
    key = {
        "campaign": args.campaign or "provisional",
        "scenario": scenario_id,
        "size": size,
        "cls": args.cls,
        "host": args.host or socket.gethostname(),
    }
    facts = _limits.read_host(sys.platform)
    failures = _limits.check_host(machine, facts)
    fixture = args.fixtures
    if scenario.tables:
        fixture = fixtures.write_fixture(args.fixtures, scenario.tables, rows)
    workdir = Path(tempfile.mkdtemp(prefix="decoy-bench-"))
    try:
        return _run(args, key, machine, facts, failures, fixture, workdir)
    finally:
        shutil.rmtree(workdir, ignore_errors=True)


def _run(args, key, machine, facts, failures, fixture, workdir) -> int:
    scenario_id, size = args.cell
    python = Path(args.python or sys.executable)
    host, resource_check = _limits.class_check(machine, facts, python, workdir)
    try:
        doc = _attempt.run_attempt(
            args.records,
            key,
            fixture_dir=fixture,
            scratch=workdir / "attempt",
            launcher=shlex.split(args.decoy),
            commit=_attempt.current_commit(),
            provisional=True,
            rows=scenarios.SIZES[size],
            host_facts=host,
            class_failures=failures,
            resource_check=resource_check,
            check=_guard.make_check(scenario_id, subset_reference=args.subset_reference),
        )
    except _attempt.AttemptRefused as refusal:
        print(f"refused: {refusal}", file=sys.stderr)
        return 2
    print(
        f"{scenario_id}/{size}/{args.cls}: {doc['state']}"
        + (f" ({doc['reason']})" if doc["reason"] else "")
    )
    return 0 if doc["state"] == _attempt.OK else 1


if __name__ == "__main__":
    raise SystemExit(main())
