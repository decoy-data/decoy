"""What prod-sim expects of a job, and how one run and a serial/burst pair are judged.

The job table names, per job, the exit, the route and whether a compiled kernel must run. A run is
judged from its process facts and its `--json` envelope; a pair is judged by I3. Missing evidence
fails: a result that does not say which backends ran never counts as a pass. What the jobs of one
pass could do to each other is judged in `_isolation.py`.

The record is value-free by construction. Its fields are fixed here, and a word from the child is
shown only when it is in a closed set below; any other text reads `unrecognized`.
"""

from __future__ import annotations

import hashlib
import json
import re
import tomllib
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Any

import yaml
from scripts.bench import supervise
from scripts.qa.corpus.synthea import TIERS
from scripts.qa.invariants import i3_repeat, i6_exit
from scripts.qa.prodsim import _memory, _outputs
from scripts.qa.prodsim._watch import LEAKS, TempUse, temp_problems

from decoy.cli.io import LayoutError, pipeline_name_for

# The engine's words in `result.route`. A unit test compares them with the engine's own schema.
ROUTES = frozenset({"full_frame", "sequential", "out_of_core", "chunked", "other"})
NATIVE_STATES = frozenset({"native", "arrow", "python", "mixed"})
BACKENDS = frozenset(
    {
        "rust_companion",
        "rust_pool_select",
        "arrow_python",
        "pandas_oracle",
        "python_scalar",
        "python_pandas",
    }
)
BACKEND_MIXES = frozenset({"compiled", "arrow", "mixed", "python", "not_observed"})
UNRECOGNIZED = "unrecognized"

MODES = ("mask", "generate")
CAPTURE_LIMIT = 16 * 1024 * 1024  # bytes of stdout or stderr a run may write
DEFAULT_TIMEOUT_S = 600  # under the 15 minutes of silence after which vm-run stops a command
# `--no-native` would test a route users do not run. The harness passes the others itself.
REFUSED_ARGS = frozenset(
    {
        "--no-native",
        "--json",
        "--mode",
        "--mask-secret",
        "--master-key",
        "--key-label",
        "--out-dir",
        "--all",
    }
)
_ID = re.compile(r"[a-z0-9][a-z0-9-]{0,39}")  # also the job's folder name
_REQUIRED = {
    "id": str,
    "tier": str,
    "mode": str,
    "pipeline": str,
    "expect_exit": int,
    "expect_route": str,
    "expect_kernel": bool,
}
_OPTIONAL = {
    "args": list,
    "timeout_s": int,
    "kernel_note": str,
    "project": str,
    "uses_scratch": bool,
    "memory_limit_peaks": int,
    "memory_limit_mib": int,
    "memory_expect": str,
}
LARGE_TIERS = ("m", "l")
_MEMORY_FIELDS = {"memory_limit_peaks", "memory_limit_mib", "memory_expect"}
EXPECT_NOTICE, EXPECT_SILENT = "notice", "silent"


class JobTableRefused(ValueError):
    """The job table cannot be used. No job has started."""


@dataclass(frozen=True)
class Job:
    id: str
    tier: str
    mode: str
    pipeline: Path
    outputs: Mapping[str, str]  # each target's table and its file in the run folder
    expect_exit: int
    expect_route: str
    expect_kernel: bool
    args: tuple[str, ...] = ()
    timeout_s: int = DEFAULT_TIMEOUT_S
    project: str = ""  # jobs that name the same project run in one project folder
    uses_scratch: bool = False  # the job must have written to its temp folder
    # The burst run gets a memory limit: this many times the peak of the serial run, or this many
    # MiB. Both 0: no limit. With a limit, `memory_expect` says whether the run must carry the
    # warning `memory_may_not_fit` ("notice") or must not ("silent").
    memory_limit_peaks: int = 0
    memory_limit_mib: int = 0
    memory_expect: str = ""

    def memory_limit_bytes(self, serial_peak_bytes: int) -> int | None:
        """The limit of the burst run, or None for a job without one."""
        if self.memory_limit_mib:
            return self.memory_limit_mib << 20
        return self.memory_limit_peaks * serial_peak_bytes if self.memory_limit_peaks else None

    @property
    def project_folder(self) -> str:
        """The folder of a pass that holds this job's project: its own, unless it shares one."""
        return self.project or self.id


def mapping(node: object, name: str) -> Mapping[str, object]:
    """The member `name` when it is an object, else an empty one."""
    value = node.get(name) if isinstance(node, Mapping) else None
    return value if isinstance(value, Mapping) else {}


# --- the job table ----------------------------------------------------------------------------


def _config(pipeline: Path) -> object:
    """The pipeline's YAML document, or None when it is not one."""
    try:
        return yaml.safe_load(pipeline.read_text(encoding="utf-8"))
    except (OSError, ValueError, KeyError, yaml.YAMLError):  # PyYAML: KeyError for a bad `!!bool`
        return None


def _target_files(pipeline: Path) -> dict[str, str]:
    """The file the pipeline declares per table, so a run that drops one cannot shrink what is
    compared. Empty when it is not YAML, or when a target has no plain relative path."""
    files: dict[str, str] = {}
    for table, target in mapping(_config(pipeline), "targets").items():
        path = target.get("path") if isinstance(target, Mapping) else None
        if not isinstance(path, str) or path.startswith("/") or ".." in PurePosixPath(path).parts:
            return {}
        files[table] = str(PurePosixPath(path))
    return files


def _memory_problem(row: Mapping[str, Any]) -> str | None:
    """Why a row with a memory limit or a memory expectation is refused. The warning is in the
    result of a run that the engine sent to the sequential route, and `--quiet` or a forced route
    would change that."""
    limits = [row[k] for k in ("memory_limit_peaks", "memory_limit_mib") if k in row]
    if len(limits) > 1:
        return "a job has memory_limit_peaks or memory_limit_mib, never both"
    if not limits:
        return "memory_expect needs a memory limit"
    if limits[0] < 1:
        return "the memory limit must be positive"
    if row.get("memory_expect") not in (EXPECT_NOTICE, EXPECT_SILENT):
        return "a memory limit needs memory_expect = notice or silent"
    if row["mode"] != "mask" or row["tier"] not in LARGE_TIERS:
        return "a job with a memory limit must mask tier m or l"
    if row["expect_route"] != "sequential":
        return "a job with a memory limit must expect the sequential route"
    if row.get("args"):
        return (
            "a job with a memory limit takes no args: --quiet or a forced route changes the notice"
        )
    return None


def _row_problem(row: Mapping[str, Any], folder: Path) -> str | None:
    """Why this row is refused, or None."""
    known = _REQUIRED | _OPTIONAL
    if missing := sorted(set(_REQUIRED) - set(row)):
        return f"{missing[0]} is missing"
    if set(row) - set(known):
        return "it has an unknown field"
    for name, value in row.items():
        if type(value) is not known[name]:
            return f"{name} has the wrong type"
    if row["tier"] not in TIERS:
        return "the tier is unknown"
    if row["mode"] not in MODES:
        return "the mode is unknown"
    if row["expect_route"] not in ROUTES:
        return "the expected route is unknown"
    if row["expect_exit"] != 0:
        return "only a clean exit can be expected: a refused run has no route or output to judge"
    if not row["expect_kernel"] and not str(row.get("kernel_note", "")).strip():
        return "expect_kernel = false needs a kernel_note that cites the reason"
    if "project" in row and _ID.fullmatch(row["project"]) is None:
        return "the project must be short lower-case words and dashes"
    if row.get("timeout_s", 1) < 1:
        return "timeout_s must be positive"
    args = row.get("args", [])
    if not all(isinstance(arg, str) for arg in args):
        return "args must be strings"
    if any(arg.startswith("-") and not arg.startswith("--") for arg in args):
        return "args must use long option names"  # `-mmask` would hide a refused option
    refused = sorted({arg.partition("=")[0] for arg in args} & REFUSED_ARGS)
    if refused:
        return f"args may not hold {refused[0]}"
    if _MEMORY_FIELDS & set(row) and (problem := _memory_problem(row)):
        return problem
    pipeline = folder / row["pipeline"]
    if not pipeline.resolve().is_relative_to(folder.resolve()) or not pipeline.is_file():
        return "the pipeline is not a file beside the job table"
    if not _target_files(pipeline):
        return "the pipeline is not a YAML file whose targets all have a plain relative path"
    return None


def _table_problem(jobs: Sequence[Job]) -> str | None:
    """Why the rows do not work together, or None."""
    shared: dict[str, tuple[str, Path]] = {}
    for job in jobs:
        if job.project in {other.id for other in jobs}:
            return f"job {job.id}: the project has the name of a job"
        same = (job.tier, job.pipeline)
        if job.project and shared.setdefault(job.project, same) != same:
            return f"job {job.id}: the jobs of a project must share a tier and a pipeline"
    # Without such a job, "every temp folder is empty" would also hold if no job ever used one.
    if not any(job.uses_scratch and job.tier in LARGE_TIERS for job in jobs):
        return "no m or l job has uses_scratch = true"
    return None


def load_jobs(path: Path) -> list[Job]:
    """Read the `[[jobs]]` rows, or refuse the whole table."""
    unreadable = False
    try:
        rows = tomllib.loads(path.read_text(encoding="utf-8")).get("jobs")
    except (OSError, ValueError):
        unreadable = True
    if unreadable:  # raised outside the handler so the error carries no __context__
        raise JobTableRefused("the job table cannot be read")
    if not isinstance(rows, list) or not rows or not all(isinstance(r, dict) for r in rows):
        raise JobTableRefused("the job table has no [[jobs]] rows")
    jobs: list[Job] = []
    for number, row in enumerate(rows, 1):
        ident = row.get("id")
        if not isinstance(ident, str) or _ID.fullmatch(ident) is None:
            raise JobTableRefused(f"job {number}: the id must be short lower-case words and dashes")
        if ident in {job.id for job in jobs}:
            raise JobTableRefused(f"job {ident}: the id is used twice")
        if problem := _row_problem(row, path.parent):
            raise JobTableRefused(f"job {ident}: {problem}")
        fields = {name: value for name, value in row.items() if name != "kernel_note"}
        fields["pipeline"] = path.parent / row["pipeline"]
        fields["outputs"] = _target_files(fields["pipeline"])
        fields["args"] = tuple(row.get("args", ()))
        jobs.append(Job(**fields))
    if problem := _table_problem(jobs):
        raise JobTableRefused(problem)
    return jobs


# --- one run ----------------------------------------------------------------------------------


@dataclass(frozen=True)
class JobRun:
    """One finished run of a job: how the process ended, the project it ran in, and what the
    harness saw of its temp folder and its captured output."""

    process: supervise.Supervised
    project: Path
    temp: TempUse
    captures: Mapping[
        str, str
    ]  # each stream to what became of it, one of four fixed words (`_watch.py`)
    scope: _memory.Scope | None = None  # the memory limit it ran under
    plan: object = None  # `--explain-plan --json` of the same job in a scope of the same limit


@dataclass(frozen=True)
class Verdict:
    """The value-free record of one run, plus what the pair check still needs.

    `files` holds the SHA-256 of each data file as it was when its pass ended, not a path to read
    later: a burst job that overwrites a serial job's file must not change what it is compared with.
    """

    record: dict[str, object]
    failed: tuple[str, ...]
    envelope: object = field(repr=False)
    folder: Path | None = field(repr=False)  # the run folder it reported
    files: Mapping[str, bytes] = field(repr=False)
    peak_rss_bytes: int = 0


def _envelope(stdout: str) -> object:
    try:
        return json.loads(stdout)
    except ValueError:
        return None


def _shown(value: object, allowed: Collection[str]) -> str | None:
    if value is None:
        return None
    return value if isinstance(value, str) and value in allowed else UNRECOGNIZED


def _exit_problem(job: Job, process: supervise.Supervised, *, limited: bool) -> str | None:
    """A fixed word (or the engine's own capacity code) for a run that did not end as expected."""
    state = supervise.classify(process)
    if limited and _memory.was_killed(process):
        return _memory.TOO_TIGHT  # the job table is wrong, not the product
    if max(len(text.encode("utf-8")) for text in (process.stdout, process.stderr)) > CAPTURE_LIMIT:
        return "output-too-large"  # a cut capture must not be read as the whole one
    if process.returncode is None or state in (supervise.TIMEOUT, supervise.SIGNAL):
        return state
    if state == supervise.REFUSED:
        codes = supervise.default_capacity_codes()
        return supervise.capacity_code("run", process.stdout, codes)
    if process.returncode != job.expect_exit:
        return "unexpected-exit"

    def succeeded(doc: object) -> bool:
        result = mapping(doc, "result")
        code = result.get("exit_code")
        return result.get("status") == "succeeded" and type(code) is int and code == job.expect_exit

    verdict = i6_exit.classify(
        process.returncode,
        process.stdout,
        process.stderr,
        json_text=process.stdout,
        validate=succeeded,
    )
    return verdict.reason if verdict.finding else None


def _run_folder(job: Job, envelope: object, project: Path) -> Path | None:
    """The folder the run says it wrote to, when it is an `out/<name>/<run-id>` of its project and
    its pipeline, under the name the CLI gives that pipeline."""
    stated = envelope.get("output_dir") if isinstance(envelope, Mapping) else None
    if not isinstance(stated, str):
        return None
    try:
        root = project.resolve()
        prepared = root / job.pipeline.name  # the copy the job ran
        config = _config(prepared)
        declared = config.get("name") if isinstance(config, Mapping) else None
        name = pipeline_name_for(root, prepared, declared).name
        folder, home = Path(stated).resolve(), root / "out" / name
    except (OSError, RuntimeError, ValueError, LayoutError):  # the text would name the folder
        return None
    return folder if folder.parent == home else None


def _output_digests(job: Job, envelope: object, base: Path | None) -> dict[str, bytes]:
    """The digest of each table's file; empty unless the run delivered exactly the declared ones."""
    tables = mapping(envelope, "result").get("tables")
    if base is None or not isinstance(tables, list):
        return {}
    stated = [
        (table.get("name"), mapping(table, "delivery"))
        if isinstance(table, Mapping)
        else (None, {})
        for table in tables
    ]
    delivered = [(name, d.get("output")) for name, d in stated if d.get("state") == "delivered"]
    # Every table of the result counts: one that was not delivered fails the run.
    if len(delivered) != len(tables) or len(tables) != len(job.outputs):
        return {}
    if any(pair not in delivered for pair in job.outputs.items()):
        return {}
    files: dict[str, bytes] = {}
    try:
        for output in job.outputs.values():
            target = (base / output).resolve()
            if not target.is_relative_to(base) or not target.is_file():
                return {}
            files[output] = hashlib.sha256(target.read_bytes()).digest()
    except (OSError, RuntimeError):  # the error's text would name the file
        return {}
    return files


def _backends_ok(route: Mapping[str, object]) -> bool:
    names = route.get("executed_backends")
    known = isinstance(names, list) and all(_shown(n, BACKENDS) in BACKENDS for n in names)
    return known and "backend_mix" in route and _mix(route) != UNRECOGNIZED


def _mix(route: Mapping[str, object]) -> str | None:
    return _shown(route.get("backend_mix"), BACKEND_MIXES)


def _limit_evidence(run: JobRun, envelope: object) -> dict[str, object]:
    """The limit a run was under, whether its result carries the memory warning, and what the
    engine's price said about the limit. Nothing for a run without a limit."""
    if run.scope is None:
        return {}
    limit, due = _memory.plan_memory(run.plan)
    # The price's number is text of the child: only the scope's own limit is recorded, on a match.
    return {
        "scope_memory_max_bytes": run.scope.max_bytes,
        "memory_notice": _memory.notice_state(envelope),
        "plan_limit_bytes": run.scope.max_bytes if limit == run.scope.max_bytes else None,
        "plan_notice_due": due,
    }


def _memory_checks(job: Job, run: JobRun, limit: Mapping[str, object]) -> dict[str, bool]:
    """The checks of a run under a limit. A notice job must carry the warning and state the scope's
    own limit; a silent job must not carry it. A malformed result passes neither."""
    if run.scope is None:
        return {}
    checks = {"memory-scope": run.scope.holds}
    if job.memory_expect == EXPECT_NOTICE:
        checks["memory-notice"] = limit["memory_notice"] == _memory.GIVEN
        checks["memory-limit"] = _memory.plan_states_scope_limit(run.plan, run.scope.max_bytes)
    else:
        checks["memory-silent"] = limit["memory_notice"] == _memory.ABSENT
    return checks


def judge_run(job: Job, run: JobRun) -> Verdict:
    """Check one run against its row: exit, outputs, route, compiled kernel and backend evidence."""
    envelope = _envelope(run.process.stdout)
    route = mapping(mapping(envelope, "result"), "route")
    ran = route.get("compiled_kernel_ran")
    names = route.get("executed_backends")
    reason = _exit_problem(job, run.process, limited=run.scope is not None)
    folder = _run_folder(job, envelope, run.project)
    files = {} if reason else _output_digests(job, envelope, folder)
    checks = {
        "exit": reason is None,
        "outputs": bool(files),
        "route": route.get("execution_mode") == job.expect_route,
        "kernel": type(ran) is bool and ran == job.expect_kernel,
        "backends": _backends_ok(route),
    }
    limit = _limit_evidence(run, envelope)
    checks |= _memory_checks(job, run, limit)
    # A run that did not end cleanly fails for that alone; its other fields say nothing new.
    failed = ("exit",) if reason else tuple(name for name, passed in checks.items() if not passed)
    record: dict[str, object] = {
        "exit": run.process.returncode,
        "reason": reason,
        "route": _shown(route.get("execution_mode"), ROUTES),
        "compiled_kernel_ran": ran if type(ran) is bool else None,
        "executed_backends": (
            [_shown(name, BACKENDS) for name in names] if isinstance(names, list) else None
        ),
        "backend_mix": _mix(route),
        "native_state": _shown(mapping(route, "native").get("state"), NATIVE_STATES),
        "wall_s": round(run.process.wall_ns / 1e9, 3),
        "peak_rss_bytes": run.process.peak_rss_bytes,
        "scratch_peak_files": run.temp.peak_files,
        "captures": dict(run.captures),
        **limit,
    }
    failed += temp_problems(run.temp, uses_scratch=job.uses_scratch)
    failed += ("captures",) if LEAKS & set(run.captures.values()) else ()
    return Verdict(record, failed, envelope, folder, files, run.process.peak_rss_bytes)


# --- a serial run and its burst run -----------------------------------------------------------


def judge_job(
    job: Job, alone: Verdict, crowded: Verdict, output: _outputs.Checks | None = None
) -> dict[str, Any]:
    """The record of one job. `failed` names every check that did not pass; empty means it passed.

    `output` holds the checks of what the serial run wrote, and of what only the burst run has: its
    text and reported counts. The burst files are compared with the serial ones byte for byte."""
    # Two runs that produced nothing are equal, and prove nothing.
    both = bool(alone.files) and bool(crowded.files)
    digest_match = both and not i3_repeat.compare(alone.files, crowded.files)
    result_match = not i3_repeat.compare_results(alone.envelope, crowded.envelope)
    failed = [f"serial-{name}" for name in alone.failed]
    failed += [f"burst-{name}" for name in crowded.failed]
    failed += [] if digest_match else ["repeat-data"]
    failed += [] if result_match else ["repeat-result"]
    failed += _outputs.problems(output or {})
    return {
        "id": job.id,
        "tier": job.tier,
        "mode": job.mode,
        "project": job.project_folder,
        "uses_scratch": job.uses_scratch,
        "memory_limit_peaks": job.memory_limit_peaks,
        "memory_limit_mib": job.memory_limit_mib,
        "memory_expect": job.memory_expect,
        "expect_exit": job.expect_exit,
        "expect_route": job.expect_route,
        "expect_kernel": job.expect_kernel,
        "serial": alone.record,
        "burst": crowded.record,
        "digest_match": digest_match,
        "result_match": result_match,
        "output_checks": output,
        "failed": failed,
    }


def results_document(
    jobs: Sequence[Mapping[str, Any]],
    *,
    seed: int,
    concurrency: int,
    host: str,
    engine_version: str,
    refusal_values: Mapping[str, int],
    data_removed: bool,
) -> dict[str, object]:
    """The whole of `results.json`. `refusal_values` counts, per tier, the source values that the
    captured output was searched for. A run that could not remove the data copies does not pass."""
    return {
        "schema": 1,
        "host": host,
        "engine_version": engine_version,
        "seed": seed,
        "concurrency": concurrency,
        "refusal_values": dict(sorted(refusal_values.items())),
        "data_removed": data_removed,
        "passed": data_removed and bool(jobs) and all(not job["failed"] for job in jobs),
        "jobs": list(jobs),
    }
