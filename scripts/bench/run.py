"""Benchmark entry point (PERF-GUIDE S2c). Only the provisional mode exists in this slice.

    python -m scripts.bench.run --provisional --decoy "<launcher>" --cell MASK/1M --class Small

Every attempt it writes carries `provisional: true`; the publisher and the site check refuse such
records as release evidence. The release entry (a verified install and a campaign manifest) is
S3a-2 and is not reachable from here.
"""

from __future__ import annotations

import argparse
import shlex
import socket
import subprocess
import sys
import tempfile
from collections.abc import Sequence
from pathlib import Path

from scripts.bench import _attempt, _guard, _limits, fixtures, scenarios

DEFAULT_RECORDS = Path("docs/records/perf-guide")
DEFAULT_FIXTURES = Path.home() / ".cache" / "decoy-bench" / "fixtures"


def _commit() -> str:
    done = subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True)
    return done.stdout.strip() if done.returncode == 0 else "unknown"


def parse_cell(text: str) -> tuple[str, str]:
    scenario, _, size = text.partition("/")
    if scenario not in scenarios.SCENARIOS or size not in scenarios.SCENARIOS[scenario].sizes:
        raise argparse.ArgumentTypeError(f"unknown cell {text!r}")
    return scenario, size


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="scripts.bench.run", description=__doc__)
    parser.add_argument("--provisional", action="store_true", required=True)
    parser.add_argument("--decoy", required=True, help="launcher command, split like a shell line")
    parser.add_argument("--cell", required=True, type=parse_cell, help="SCENARIO/SIZE")
    parser.add_argument("--class", dest="cls", required=True, choices=sorted(scenarios.CLASSES))
    parser.add_argument("--campaign", default="provisional")
    parser.add_argument("--host", default=socket.gethostname())
    parser.add_argument("--python", default=sys.executable, help="the bundle's Python")
    parser.add_argument("--records", type=Path, default=DEFAULT_RECORDS)
    parser.add_argument("--fixtures", type=Path, default=DEFAULT_FIXTURES)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    scenario_id, size = args.cell
    scenario = scenarios.SCENARIOS[scenario_id]
    rows = scenarios.SIZES[size]
    machine = scenarios.CLASSES[args.cls]
    key = {
        "campaign": args.campaign,
        "scenario": scenario_id,
        "size": size,
        "cls": args.cls,
        "host": args.host,
    }
    facts = _limits.read_host(sys.platform)
    failures = _limits.check_host(machine, facts)
    fixture = args.fixtures
    if scenario.tables:
        fixture = fixtures.write_fixture(args.fixtures, scenario.tables, rows)
    workdir = Path(tempfile.mkdtemp(prefix="decoy-bench-"))
    try:
        return _run(args, key, scenario_id, size, rows, machine, facts, failures, fixture, workdir)
    finally:
        _remove(workdir)


def _run(args, key, scenario_id, size, rows, machine, facts, failures, fixture, workdir) -> int:
    scratch = workdir / "attempt"
    probe = _limits.child_env(_limits.fresh_home(workdir / "probe"))
    bundle = _limits.bundle_values(Path(args.python), probe)

    def resource_check(resources):
        if bundle is None:
            return ["bundle_values"]
        return _limits.check_resources(machine, resources, bundle)

    try:
        doc = _attempt.run_attempt(
            args.records,
            key,
            fixture_dir=fixture,
            scratch=scratch,
            launcher=shlex.split(args.decoy),
            commit=_commit(),
            provisional=True,
            rows=rows,
            host_facts={
                "platform": facts.platform,
                "cpus": facts.cpus,
                "mem_bytes": facts.mem_bytes,
            },
            class_failures=failures,
            resource_check=resource_check,
            check=_guard.make_check(scenario_id),
        )
    except _attempt.AttemptRefused as refusal:
        print(f"refused: {refusal}", file=sys.stderr)
        return 2
    print(
        f"{scenario_id}/{size}/{args.cls}: {doc['state']}"
        + (f" ({doc['reason']})" if doc["reason"] else "")
    )
    return 0 if doc["state"] == _attempt.OK else 1


def _remove(path: Path) -> None:
    import shutil

    shutil.rmtree(path, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
