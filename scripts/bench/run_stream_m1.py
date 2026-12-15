"""RUN-STREAM M1 measurement driver (not shipped in the wheel).

Measures plain and `--chunked` `decoy run` over a Parquet and a CSV copy of one fixture. It
changes no product code and imports no private product module: the CLI runs as a child process
and the driver reads only its `--json` document and the delivered Parquet footer.

Verbs: `prepare` (fixtures), `cell` (one run, one JSON line), `sweep` (the cell matrix). The
companion state is detected with the engine's public probe, never declared by a flag.
"""

from __future__ import annotations

import argparse
import json
import os
import platform as _platform
import re
import secrets
import socket
import subprocess
import sys
import tempfile
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import TypeVar

from scripts.bench import fixtures, scenarios

KEY_ENV = scenarios.KEY_ENV
SEED = 42
PIPELINE_NAME = "run_stream_m1"
TARGET = "out/customers.parquet"
PREFLIGHT_ROWS = 2000

# The one table of envelope paths. The line builder reads the document only through it, and the
# golden-file test uses the same constant, so a path is spelled once. The bool is "a successful
# run must carry it". `output_dir` is a correction of the plan's table taken from the golden
# files: `delivery.output` is relative to the document's `output_dir`, not to the working folder.
ENVELOPE_PATHS: dict[str, tuple[str, bool]] = {
    "route_mode": ("result.route.execution_mode", True),
    "sink": ("result.route.sink", False),
    "route_label": ("native_route.label", True),
    "decoy_version": ("result.producer.cli_version", True),
    "engine_version": ("result.producer.engine_version", True),
    "delivery_state": ("result.tables[name=customers].delivery.state", True),
    "delivery_output": ("result.tables[name=customers].delivery.output", True),
    "output_dir": ("output_dir", True),
}

_MISSING = object()

# The label is the one fact that covers both modes: `native_route.state` is null on chunked runs.
_NATIVE_BY_LABEL = {
    "native (compiled kernel)": "native",
    "chunked stream (native)": "native",
    "chunked stream (mixed)": "mixed",
    "pandas (streamed lane)": "pandas",
    "pandas (legacy adapter)": "pandas",
    "chunked stream (pandas)": "pandas",
    "unified slice (no compiled kernel)": "pandas",
}


def native_for_label(label: str | None) -> str | None:
    """`native`, `mixed`, `pandas`, or null for a label this driver does not know."""
    return _NATIVE_BY_LABEL.get(label) if label is not None else None


def parse_peak_rss(text: str, platform: str) -> int:
    """Peak resident bytes from `/usr/bin/time` text: `-v` (kilobytes) on Linux, `-l` (bytes) on macOS."""
    if platform == "darwin":
        match = re.search(r"^\s*(\d+)\s+maximum resident set size", text, re.M)
        scale = 1
    else:
        match = re.search(r"Maximum resident set size \(kbytes\):\s*(\d+)", text)
        scale = 1024
    if match is None:
        raise ValueError("no peak resident size in the time output")
    return int(match.group(1)) * scale


def parse_wall_seconds(text: str, platform: str) -> float:
    """Wall seconds from the same `/usr/bin/time` text."""
    if platform == "darwin":
        match = re.search(r"^\s*([\d.]+)\s+real", text, re.M)
        if match is None:
            raise ValueError("no wall time in the time output")
        return float(match.group(1))
    match = re.search(r"Elapsed \(wall clock\) time \(h:mm:ss or m:ss\):\s*([\d:.]+)", text)
    if match is None:
        raise ValueError("no wall time in the time output")
    seconds = 0.0
    for part in match.group(1).split(":"):
        seconds = seconds * 60 + float(part)
    return seconds


def _dig(node: object, path: str) -> object:
    """Follow `a.b[name=x].c`; return `_MISSING` when any step is absent."""
    for step in path.split("."):
        select = re.fullmatch(r"(\w+)\[(\w+)=(\w+)\]", step)
        if select:
            key, field, value = select.groups()
            items = node.get(key) if isinstance(node, dict) else None
            found = [i for i in items or () if isinstance(i, dict) and i.get(field) == value]
            if not found:
                return _MISSING
            node = found[0]
            continue
        if not isinstance(node, dict) or step not in node:
            return _MISSING
        node = node[step]
    return node


def read_envelope(document: object) -> dict[str, object]:
    """Every `ENVELOPE_PATHS` field of `document`; a missing path gives None."""
    out: dict[str, object] = {}
    for field, (path, _required) in ENVELOPE_PATHS.items():
        value = _dig(document, path)
        out[field] = None if value is _MISSING else value
    return out


def footer_rows(target: Path) -> int | None:
    """Row count from the Parquet footer of the delivered file, or None when unreadable."""
    import pyarrow as pa
    import pyarrow.parquet as pq

    try:
        return int(pq.ParquetFile(target).metadata.num_rows)
    except (OSError, pa.ArrowException):
        return None


def build_line(
    *,
    args: dict[str, object],
    exit_code: int,
    wall_s: float | None,
    peak_rss_bytes: int | None,
    document: object,
    out_dir: Path,
    companion: str | None,
    host: str,
    platform: str,
) -> dict[str, object]:
    """One JSON line. `args` carries rows, source, mode, native_mode, threads and round.

    `out_dir` is the folder the child ran in; the document's `output_dir` is resolved against it.
    """
    has_result = (
        exit_code == 0 and isinstance(document, dict) and isinstance(document.get("result"), dict)
    )
    env = read_envelope(document)
    if not has_result:
        # A failed child or a document with no `result` is never usable, and a failed run's
        # document must not feed the record, so none of its fields is reported.
        env = dict.fromkeys(ENVELOPE_PATHS)
    rows_out = None
    target_ok = False
    output, folder = env["delivery_output"], env["output_dir"]
    if isinstance(output, str) and isinstance(folder, str):
        base = (out_dir / folder).resolve()
        target = (base / output).resolve()
        if target.is_relative_to(base) and target.is_file():
            rows_out = footer_rows(target)
            target_ok = rows_out is not None
    usable = (
        exit_code == 0
        and has_result
        and env["delivery_state"] == "delivered"
        and target_ok
        and rows_out == args["rows"]
        and wall_s is not None
        and peak_rss_bytes is not None
    )
    label = env["route_label"] if isinstance(env["route_label"], str) else None
    return {
        **args,
        "companion": companion,
        "exit": exit_code,
        "wall_s": wall_s,
        "peak_rss_bytes": peak_rss_bytes,
        "route_mode": env["route_mode"],
        "sink": env["sink"],
        "route_label": label,
        "native": native_for_label(label),
        "rows_out": rows_out,
        "streamed": env["route_mode"] == "chunked" and env["sink"] == "used",
        "usable": usable,
        "decoy_version": env["decoy_version"],
        "engine_version": env["engine_version"],
        "host": host,
        "platform": platform,
    }


def pipeline_text(source: str, directory: Path) -> str:
    """The one workload: chunk-safe scalar strategies, the same text for both source formats."""
    if source == "parquet":
        origin = f'parquet("{directory}/customers.parquet")'
    else:
        origin = f'csv("{directory}/customers.csv", header: true)'
    return (
        f"decoy 1\n\npipeline {PIPELINE_NAME} {{\n  seed {SEED}\n"
        f'  secret ref("env:{KEY_ENV}")\n'
        f'  mask customers from {origin} to parquet("{TARGET}") {{\n'
        "    email  : hash in customer_email\n"
        "    ssn    : redact\n"
        "    street : redact\n"
        "    keep customer_id, first_name, last_name, phone, city, postcode, "
        "birth_date, balance, status\n"
        "  }\n}\n"
    )


def prepare(rows: int, directory: Path, *, row_group_rows: int = fixtures.ROW_GROUP_ROWS) -> Path:
    """Write the Parquet fixture, then its CSV twin one row group at a time (bounded memory)."""
    import pyarrow.csv as pacsv
    import pyarrow.parquet as pq

    fixture = fixtures.write_fixture(directory, ["customers"], rows, row_group_rows=row_group_rows)
    csv_path = fixture / "customers.csv"
    if csv_path.exists():
        return fixture
    staging = fixture / f".customers.csv.{secrets.token_hex(4)}"
    reader = pq.ParquetFile(fixture / "customers.parquet")
    with staging.open("wb") as handle:
        for index in range(reader.num_row_groups):
            options = pacsv.WriteOptions(include_header=index == 0)
            pacsv.write_csv(reader.read_row_group(index), handle, options)
    os.replace(staging, csv_path)
    return fixture


@dataclass(frozen=True)
class Launch:
    """What a launcher is asked to run: argv, child env, working folder."""

    argv: tuple[str, ...]
    env: dict[str, str]
    cwd: Path


@dataclass(frozen=True)
class Launched:
    exit_code: int
    time_text: str
    stdout: str


@dataclass(frozen=True)
class ProbeResult:
    ok: bool
    present: bool
    reason: str


Launcher = Callable[[Launch], Launched]
Probe = Callable[[], ProbeResult | None]


def _time_platform() -> str:
    """The platform whose `/usr/bin/time` text format the driver reads; tests pin it."""
    return sys.platform


def real_launcher(launch: Launch) -> Launched:
    """Run the child in a fresh process under `/usr/bin/time`."""
    flag = "-l" if _time_platform() == "darwin" else "-v"
    done = subprocess.run(
        ["/usr/bin/time", flag, *launch.argv],
        env=launch.env,
        cwd=launch.cwd,
        capture_output=True,
        text=True,
        check=False,
    )
    return Launched(done.returncode, done.stderr, done.stdout)


_PROBE_CODE = (
    "import decoy_engine as e;s=e.native_companion_status();"
    "print('ok' if s.ok else 'no',int(bool(s.present)),getattr(s,'reason',None) or '-')"
)


def real_probe() -> ProbeResult | None:
    """Ask the engine's public probe in a child of this interpreter; None when it fails."""
    done = subprocess.run(
        [sys.executable, "-c", _PROBE_CODE], capture_output=True, text=True, check=False
    )
    parts = done.stdout.split()
    if done.returncode != 0 or len(parts) != 3:
        return None
    verdict, present, reason = parts
    if verdict not in ("ok", "no") or present not in ("0", "1"):
        return None
    if verdict == "ok" and present != "1":  # a healthy companion must be present
        return None
    return ProbeResult(verdict == "ok", present == "1", reason)


_T = TypeVar("_T")


def _try(parse: Callable[[str, str], _T], text: str) -> _T | None:
    """One timing value, or None; the other value is kept when this one fails."""
    try:
        return parse(text, _time_platform())
    except ValueError:
        return None


def _parse_document(text: str) -> object:
    try:
        return json.loads(text)
    except ValueError:
        return None


def run_cell(
    *,
    rows: int,
    source: str,
    mode: str,
    native_mode: str,
    directory: Path,
    threads: int | None = None,
    round_: int = 1,
    companion: str | None = None,
    launcher: Launcher = real_launcher,
) -> dict[str, object]:
    """One `decoy run` in a fresh process; one JSON line. The key goes by one env var only."""
    # The child runs from a temp folder, so a relative fixture path would not resolve there.
    data = directory.resolve() / fixtures.fixture_name(["customers"], rows)
    key = secrets.token_hex(scenarios.KEY_BYTES)
    with tempfile.TemporaryDirectory(prefix="m1-cell-") as scratch_name:
        scratch = Path(scratch_name)
        (scratch / "pipeline.decoy").write_text(pipeline_text(source, data))
        argv = [
            sys.executable,
            "-m",
            "decoy",
            "--no-update-check",
            "run",
            "pipeline.decoy",
            "--json",
        ]
        if mode == "chunked":
            argv.append("--chunked")
        if native_mode == "no_native":
            argv.append("--no-native")
        if threads is not None:
            argv += ["--threads", str(threads)]
        env = {**os.environ, KEY_ENV: key}
        result = launcher(Launch(tuple(argv), env, scratch))
        peak = _try(parse_peak_rss, result.time_text)
        wall = _try(parse_wall_seconds, result.time_text)
        args: dict[str, object] = {
            "rows": rows,
            "source": source,
            "mode": mode,
            "native_mode": native_mode,
            "threads": threads,
            "round": round_,
        }
        return build_line(
            args=args,
            exit_code=result.exit_code,
            wall_s=wall,
            peak_rss_bytes=peak,
            document=_parse_document(result.stdout),
            out_dir=scratch,
            companion=companion,
            host=socket.gethostname(),
            platform=_platform.platform(),
        )


def parse_sizes(text: str) -> list[int]:
    """`1M,4M,10M` to row counts."""
    out = []
    for item in text.split(","):
        item = item.strip().upper()
        out.append(int(item[:-1]) * 1_000_000 if item.endswith("M") else int(item))
    return out


def _matrix(sizes: Sequence[int]) -> list[tuple[int, str, str, int | None]]:
    """(rows, source, mode, threads) cells: the 2x2 grid per size, plus the thread cells."""
    cells: list[tuple[int, str, str, int | None]] = [
        (rows, source, mode, None)
        for rows in sizes
        for source in ("parquet", "csv")
        for mode in ("plain", "chunked")
    ]
    for rows in sizes:
        if rows in (4_000_000, 16_000_000):
            cells += [(rows, "parquet", "plain", t) for t in (1, 8)]
    return cells


def sweep(
    *,
    sizes: Sequence[int],
    directory: Path,
    out: Path,
    rounds: int = 3,
    launcher: Launcher = real_launcher,
    probe: Probe = real_probe,
    prepare_fn: Callable[[int, Path], object] = prepare,
    emit: Callable[[str], None] = print,
) -> int:
    """Run the matrix and append one line per run to `out`. Returns 1 if anything is unusable."""
    status = probe()
    if status is None:
        emit("companion probe failed; nothing measured")
        return 1
    if status.present and not status.ok:
        emit(f"companion is installed but broken ({status.reason}); nothing measured")
        return 1
    companion = "healthy" if status.ok else "absent"
    passes = ["default", "no_native"] if status.ok else ["no_native"]

    def write(line: dict[str, object]) -> None:
        with out.open("a") as handle:
            handle.write(json.dumps(line, sort_keys=True) + "\n")

    prepare_fn(PREFLIGHT_ROWS, directory)
    preflight = run_cell(
        rows=PREFLIGHT_ROWS,
        source="parquet",
        mode="plain",
        native_mode=passes[0],
        directory=directory,
        companion=companion,
        launcher=launcher,
    )
    write(preflight)
    if not preflight["usable"]:
        emit("preflight cell is not usable; nothing measured")
        return 1
    failed = False
    for size in sizes:
        prepare_fn(size, directory)
    for native_mode in passes:
        for rows, source, mode, threads in _matrix(sizes):
            for round_ in range(1, rounds + 1):
                line = run_cell(
                    rows=rows,
                    source=source,
                    mode=mode,
                    native_mode=native_mode,
                    directory=directory,
                    threads=threads,
                    round_=round_,
                    companion=companion,
                    launcher=launcher,
                )
                write(line)
                failed = failed or not line["usable"]
    return 1 if failed else 0


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="run_stream_m1")
    sub = parser.add_subparsers(dest="verb", required=True)
    p = sub.add_parser("prepare")
    p.add_argument("--rows", type=int, required=True)
    p.add_argument("--dir", type=Path, required=True)
    c = sub.add_parser("cell")
    c.add_argument("--rows", type=int, required=True)
    c.add_argument("--source", choices=("parquet", "csv"), required=True)
    c.add_argument("--mode", choices=("plain", "chunked"), required=True)
    c.add_argument("--native-mode", choices=("default", "no_native"), required=True)
    c.add_argument("--threads", type=int)
    c.add_argument("--dir", type=Path, required=True)
    s = sub.add_parser("sweep")
    s.add_argument("--sizes", default="1M,4M,10M,16M")
    s.add_argument("--dir", type=Path, required=True)
    s.add_argument("--out", type=Path, required=True)
    s.add_argument("--rounds", type=int, default=3)
    args = parser.parse_args(argv)
    try:
        if args.verb == "prepare":
            print(prepare(args.rows, args.dir))
            return 0
        if args.verb == "cell":
            line = run_cell(
                rows=args.rows,
                source=args.source,
                mode=args.mode,
                native_mode=args.native_mode,
                directory=args.dir,
                threads=args.threads,
            )
            print(json.dumps(line, sort_keys=True))
            return 0
        sizes = parse_sizes(args.sizes)
        return sweep(sizes=sizes, directory=args.dir, out=args.out, rounds=args.rounds)
    except fixtures.FixtureError as exc:
        print(f"run_stream_m1: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
