"""Run a fixed list of `decoy run` jobs alone, then many at once, and compare the two.

    scripts/dev/qa-module.sh scripts.qa.prodsim.run --jobs docs/qa/prodsim/jobs.toml \\
        --work DIR --native-venv DIR [--corpus-root DIR] [--concurrency N] [--seed N]

It runs on one known test node and nowhere else, so a stray start cannot load another host. Jobs
run through the `decoy` of a venv that has the native companion, with this checkout's `src` first on
`PYTHONPATH`: the CLI under test is the checkout's, on the route users get.

1. Check the node, the job table and the venv, and build the data tiers the jobs name.
2. Serial pass: each job once, alone. Burst pass: every job again, N at a time, in a shuffled order
   that starts with the jobs that share a project. A job whose row says so runs in the burst under
   a memory limit, set from the peak of its serial run (`_memory.py`).
3. Judge each job (`_judge.py`) and the files of its serial run (`_outputs.py`), and whether the jobs of a pass kept out of each other's way
   (`_isolation.py`). Write `results.json` to the work folder.
4. Remove the data copies, homes and temp folders of every job that passed.

Exit 0: every check passed. 1: a check failed. 2: setup was refused and no job started.

A stopped harness (Ctrl-C or SIGTERM) stops its jobs before it exits.

`results.json` and every printed line hold job ids and fixed words only. Each run's own stdout and
stderr are kept as private files for a person to read, unless one holds a source value (`_watch.py`).
A failed job also keeps its projects, which are full copies of its input and output.
"""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import json
import os
import random
import resource
import secrets
import signal
import socket
import sys
import time
import tomllib
from collections.abc import Collection, Mapping, Sequence
from concurrent.futures import Future, ThreadPoolExecutor, wait
from pathlib import Path
from typing import Any, NoReturn

import psutil
from scripts.bench.supervise import Supervised, supervise
from scripts.qa.corpus import fetch, synthea
from scripts.qa.corpus.manifest import ManifestError
from scripts.qa.io import (
    copy_private_tree,
    discard_tree,
    make_private_dir,
    new_private_dir,
    private_scratch_dir,
    publish_private_once,
)
from scripts.qa.prodsim import _isolation, _judge, _memory, _outputs, _watch
from scripts.qa.sweep import RefusalSet, Sets

ROOT = Path(__file__).resolve().parents[3]
NODE = "dell-5820-dev"
CGROUP_V2 = Path("/sys/fs/cgroup/cgroup.controllers")  # only a v2 root has this file
PROBE_TIMEOUT_S = 120
PROBE_MEMORY_BYTES = 1 << 30
PROBE_HOLD_S = 2  # long enough to read the limit of the probe while it runs
RESULTS = "results.json"
STREAMS = ("stdout", "stderr")
MASK_SECRET_ENV = "DECOY_PRODSIM_MASK_SECRET"
MASTER_KEY_ENV = "DECOY_MASTER_KEY"  # the CLI's own variable, so the key is never an argument
_VERSIONS = (
    "import json, decoy; from importlib.metadata import version; "
    "print(json.dumps({'cli': decoy.__file__, 'engine': version('decoy-engine')}))"
)


class SetupRefused(RuntimeError):
    """The harness must not start here. No job has started."""


# --- setup ------------------------------------------------------------------------------------


def check_node() -> None:
    if socket.gethostname() != NODE:
        raise SetupRefused(f"prod-sim runs only on {NODE}")
    if not CGROUP_V2.is_file():
        raise SetupRefused("the node has no cgroup v2 root")


def engine_pin() -> str:
    """The engine version this checkout's CLI requires."""
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    [pin] = [d for d in project["dependencies"] if d.startswith("decoy-engine==")]
    return pin.partition("==")[2]


def _python(venv: Path, *args: str) -> list[str]:
    """Every call goes through the one interpreter that `check_venv` checks. The venv's `decoy`
    script could name another. `-P` keeps the job's own folder off the import path."""
    return [str(venv / "bin/python"), "-P", *args]


def _child_env(folder: Path, extra: Mapping[str, str] | None = None) -> dict[str, str]:
    """A small fixed environment with its own private home, settings and temp folder."""
    for name in ("home", "state", "tmp"):
        make_private_dir(folder / name)
    return {
        "PATH": os.environ.get("PATH", ""),
        "LANG": os.environ.get("LANG", "C.UTF-8"),
        "HOME": str(folder / "home"),
        "DECOY_HOME": str(folder / "state"),
        "TMPDIR": str(folder / "tmp"),
        "DECOY_NO_UPDATE_CHECK": "1",
        "PYTHONPATH": str(ROOT / "src"),
        **(extra or {}),
    }


def _probe(argv: Sequence[str], env: Mapping[str, str], cwd: Path) -> dict[str, object]:
    done = supervise(argv, env=env, cwd=cwd, timeout_s=PROBE_TIMEOUT_S)
    try:
        doc = json.loads(done.stdout) if done.returncode == 0 else None
    except ValueError:
        doc = None
    return doc if isinstance(doc, dict) else {}


def check_venv(venv: Path) -> str:
    """Refuse a venv that would not test this checkout's CLI, on the pinned engine, natively."""
    pin = engine_pin()
    with private_scratch_dir() as folder:
        env = _child_env(folder)
        versions = _probe(_python(venv, "-c", _VERSIONS), env, folder)
        info = _probe(_python(venv, "-m", "decoy", "info", "--json"), env, folder)
    cli = versions.get("cli")
    if not isinstance(cli, str) or not Path(cli).resolve().is_relative_to(ROOT / "src"):
        raise SetupRefused("the native venv does not load this checkout's CLI")
    if versions.get("engine") != pin:
        raise SetupRefused(f"the native venv does not hold the pinned engine {pin}")
    companion = info.get("native_companion")
    if not isinstance(companion, dict) or companion.get("ok") is not True:
        raise SetupRefused("the native venv has no working native companion")
    return pin


def check_scopes() -> None:
    """Refuse a node where this user cannot start a process under a memory limit of its own. A scope
    also starts where the memory controller is off, so its limit is read back."""
    scope = _memory.Scope(PROBE_MEMORY_BYTES, CGROUP_V2.parent)
    env = {**os.environ, **_memory.bus_env()}
    probe = scope.command(["sleep", str(PROBE_HOLD_S)])
    done = supervise(probe, env=env, timeout_s=PROBE_TIMEOUT_S, on_sample=scope)
    if done.returncode != 0 or not scope.holds:
        raise SetupRefused("the node cannot start a job under a memory limit")


def build_tier(tier: str, corpus: Path) -> Path:
    """The folder of one tier, built once per source bundle and builder version, checked each time."""
    item = synthea.source_item(fetch.DEFAULT_MANIFEST)
    bundle = fetch.fetch_item(item, corpus)
    # The builder's own bytes are in the key, so a change to its rules cannot reuse an old subset.
    builder = Path(synthea.__file__).read_bytes()
    key = hashlib.sha256(item.sha256.encode("ascii") + builder).hexdigest()[:16]
    folder = corpus / "synthea-tiers" / f"{tier}-{key}"
    if not folder.exists():
        synthea.build_subset(bundle, item.sha256, tier, folder)
    synthea.check_subset(folder, item.sha256, tier)
    return folder


# --- the two passes ---------------------------------------------------------------------------


def prepare(job: _judge.Job, tier: Path, pass_folder: Path) -> None:
    """A folder for one run, and a fresh project unless a job that shares it made it already: the
    tier's files with the job's pipeline beside them."""
    make_private_dir(pass_folder / job.id)
    make_private_dir(pass_folder / job.project_folder)
    project = pass_folder / job.project_folder / "project"
    if project.exists():
        return
    copy_private_tree(tier, project, unbounded=True)  # `check_subset` just verified the tier
    publish_private_once(project / job.pipeline.name, job.pipeline.read_bytes())


def _command(job: _judge.Job, venv: Path) -> list[str]:
    argv = _python(venv, "-m", "decoy", "run", job.pipeline.name, "--json", "--mode", job.mode)
    if job.mode == "mask":
        argv += ["--mask-secret", f"env:{MASK_SECRET_ENV}"]
    else:
        argv += ["--key-label", "prodsim"]
    return [*argv, *job.args]


def _keep_captures(folder: Path, process: Supervised, refusal: Sets, key: str) -> dict[str, str]:
    """Write each stream that may be kept, and say what became of both."""
    states = {}
    for name, text in zip(STREAMS, (process.stdout, process.stderr), strict=True):
        states[name] = _watch.capture_state(name, text, refusal, key, _judge.CAPTURE_LIMIT)
        if states[name] == _watch.KEPT:
            publish_private_once(folder / name, text.encode("utf-8"))
    return states


def _price_in_scope(
    job: _judge.Job, venv: Path, env: Mapping[str, str], project: Path, limit_bytes: int | None
) -> object:
    """The engine's own price of a notice job (`--explain-plan --json`), taken in a scope with the
    same limit, so that the limit it names is the limit of the run. None for another job, or when the
    call gave no document."""
    if limit_bytes is None or job.memory_expect != _judge.EXPECT_NOTICE:
        return None
    command = _memory.Scope(limit_bytes, CGROUP_V2.parent).command(
        [*_command(job, venv), "--explain-plan"]
    )
    done = supervise(command, env=env, cwd=project, timeout_s=PROBE_TIMEOUT_S)
    try:
        return json.loads(done.stdout) if done.returncode == 0 else None
    except ValueError:
        return None


def execute(
    job: _judge.Job,
    pass_folder: Path,
    venv: Path,
    key: str,
    refusal: Sets,
    limit_bytes: int | None,
) -> _judge.JobRun:
    """Run a prepared job under the supervisor, which ends its whole process group."""
    secret = {MASK_SECRET_ENV: key} if job.mode == "mask" else {MASTER_KEY_ENV: key}
    folder, project = pass_folder / job.id, pass_folder / job.project_folder / "project"
    env = _child_env(folder, secret)
    temp = Path(env["TMPDIR"])
    private, files = _watch.is_private(temp), _watch.PeakFiles(temp)
    command, scope = _command(job, venv), None
    if limit_bytes is not None:
        scope = _memory.Scope(limit_bytes, CGROUP_V2.parent)
        command, env = scope.command(command), {**env, **_memory.bus_env()}

    def on_sample() -> None:
        files()
        if scope is not None:
            scope()

    process = supervise(
        command,
        env=env,
        cwd=project,
        timeout_s=job.timeout_s,
        max_output=_judge.CAPTURE_LIMIT + 1,
        on_sample=on_sample,
    )
    captures = _keep_captures(folder, process, refusal, key)
    plan = _price_in_scope(job, venv, env, project, limit_bytes)
    # One line per job keeps the node's stall guard from reading a long pass as a hang.
    print(f"{pass_folder.name} {job.id} ended", flush=True)
    use = _watch.TempUse(temp, private, files.peak)
    return _judge.JobRun(process, project, use, captures, scope, plan)


def _stop_jobs(futures: Sequence[Future[_judge.JobRun]]) -> None:
    """Drop the queued jobs and kill the running ones, each a process group of its own."""
    for future in futures:
        future.cancel()
    while wait(futures, timeout=0.1).not_done:
        for child in psutil.Process().children():
            with contextlib.suppress(ProcessLookupError):
                os.killpg(child.pid, signal.SIGKILL)


def read_library(project: Path, venv: Path) -> _isolation.LibraryState:
    """Have the CLI under test check one project's library, and read what it holds."""
    argv = _python(venv, "-m", "decoy", "library", "fsck")
    with private_scratch_dir() as folder:
        fsck = supervise(argv, env=_child_env(folder), cwd=project, timeout_s=PROBE_TIMEOUT_S)
    return _isolation.LibraryState(fsck.returncode == 0, _isolation.stored_objects(project))


def run_pass(
    jobs: Sequence[_judge.Job],
    tiers: Mapping[str, Path],
    refusals: Mapping[str, RefusalSet],
    work: Path,
    venv: Path,
    key: str,
    workers: int,
    limits: Mapping[str, int],
) -> dict[str, _judge.Verdict]:
    """Run `jobs` in order, `workers` at a time, and judge each run when the whole pass has ended.

    `limits` holds the memory limit in bytes of each job that gets one.
    Every project exists before the first job starts, so the jobs of a burst really overlap.
    """
    make_private_dir(work)
    # A job can print a value of a tier it never read, so each is searched for all of them.
    every_tier = tuple(refusals.values())
    for job in jobs:
        prepare(job, tiers[job.tier], work)
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures: list[Future[_judge.JobRun]] = []
        try:
            for job in jobs:
                limit = limits.get(job.id)
                futures.append(pool.submit(execute, job, work, venv, key, every_tier, limit))
            runs = [future.result() for future in futures]
        except BaseException:
            _stop_jobs(futures)
            raise
    verdicts = {job.id: _judge.judge_run(job, run) for job, run in zip(jobs, runs, strict=True)}
    projects = {job.project_folder: run.project for job, run in zip(jobs, runs, strict=True)}
    libraries = {name: read_library(project, venv) for name, project in projects.items()}
    return _isolation.judge_pass(jobs, verdicts, work, libraries)


def _burst_order(jobs: Sequence[_judge.Job], seed: int) -> list[_judge.Job]:
    """Shuffled, then the jobs of a shared project first, so that they start at the same moment."""
    shuffled = random.Random(seed).sample(list(jobs), len(jobs))
    return sorted(shuffled, key=lambda job: not job.project)


def drop_data(work: Path, keep: Collection[str] = ()) -> bool:
    """Remove what the runs left in the work folder, except their captures and the folders named
    in `keep` (a job's own, and the project it ran in). False when something would not go.

    A stop signal waits until this is done, so it cannot leave half of the data behind."""
    blocked = signal.pthread_sigmask(signal.SIG_BLOCK, {signal.SIGINT, signal.SIGTERM})
    try:
        parts = [
            folder / part
            for pass_folder in (work / "serial", work / "burst")
            for folder in pass_folder.glob("*")
            if folder.name not in keep
            for part in ("home", "state", "tmp", "project")
        ]
        for part in parts:
            discard_tree(part)
        removed = not any(os.path.lexists(part) for part in parts)
    finally:
        signal.pthread_sigmask(signal.SIG_SETMASK, blocked)
    if not removed:
        print("a copy of the data could not be removed from the work folder", file=sys.stderr)
    return removed


def _record_check(
    job: _judge.Job,
    tier: Path,
    work: Path,
    verdict: _judge.Verdict,
    refusal: Sets,
    key: str,
) -> dict[str, Any]:
    """Search what one run of a pass left as text (`_outputs.text_check`)."""
    streams = {}
    for name in STREAMS:
        path = work / job.id / name
        streams[name] = path.read_text(encoding="utf-8") if path.is_file() else ""
    own = _isolation.own_records(work / job.project_folder / "project", verdict)
    return _outputs.text_check(
        job.pipeline, job.mode, tier, own, streams, refusal, key, _judge.CAPTURE_LIMIT
    )


def check_outputs(
    job: _judge.Job,
    tier: Path,
    work: Path,
    verdict: _judge.Verdict,
    refusal: Sets,
    key: str,
) -> tuple[_outputs.Checks, dict[str, int]]:
    """Judge what the serial run left, and count its rows. A run that did not end cleanly fails on
    its own and owes nothing."""
    if "exit" in verdict.failed:
        return {}, {}
    started = time.monotonic()
    checks: _outputs.Checks = {"i1-text": _record_check(job, tier, work, verdict, refusal, key)}
    counted: dict[str, int] = {}
    if verdict.folder is not None and verdict.files:
        found, counted = _outputs.check(
            job.pipeline, job.mode, job.outputs, tier, verdict.folder, verdict.envelope
        )
        checks |= found | {"i4-reported": _outputs.reported_rows(verdict.envelope, counted)}
    # The cost of the checks, for the nightly's time and memory budget.
    took, peak = time.monotonic() - started, resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    print(
        f"{work.name} {job.id} output checked in {took:.1f} s, harness peak {peak} kB", flush=True
    )
    return checks, counted


def check_burst(
    job: _judge.Job,
    tier: Path,
    work: Path,
    verdict: _judge.Verdict,
    refusal: Sets,
    key: str,
    counted: Mapping[str, int],
) -> _outputs.Checks:
    """What a burst run has of its own: its text and the counts it reported. Its files are compared
    with the serial ones byte for byte."""
    if "exit" in verdict.failed:
        return {}
    checks = {"i1-text-burst": _record_check(job, tier, work, verdict, refusal, key)}
    if counted:
        checks["i4-reported-burst"] = _outputs.reported_rows(verdict.envelope, counted)
    return checks


def run_jobs(
    jobs: Sequence[_judge.Job],
    tiers: Mapping[str, Path],
    refusals: Mapping[str, RefusalSet],
    work: Path,
    venv: Path,
    *,
    concurrency: int,
    seed: int,
) -> list[dict[str, Any]]:
    key = secrets.token_hex(32)  # one key for both passes; it is never written down
    serial = run_pass(jobs, tiers, refusals, work / "serial", venv, key, 1, {})
    # Read before the burst, and against the tier itself, which no job was given to write.
    every_tier = tuple(refusals.values())
    checked = {
        job.id: check_outputs(
            job, tiers[job.tier], work / "serial", serial[job.id], every_tier, key
        )
        for job in jobs
    }
    limits = {
        job.id: limit
        for job in jobs
        if (limit := job.memory_limit_bytes(serial[job.id].peak_rss_bytes)) is not None
    }
    order = _burst_order(jobs, seed)
    burst = run_pass(order, tiers, refusals, work / "burst", venv, key, concurrency, limits)
    judged = []
    for job in jobs:
        checks, counted = checked[job.id]
        crowded = burst[job.id]
        checks |= check_burst(
            job, tiers[job.tier], work / "burst", crowded, every_tier, key, counted
        )
        judged.append(_judge.judge_job(job, serial[job.id], crowded, checks))
    return judged


# --- command line -----------------------------------------------------------------------------


def _positive(text: str) -> int:
    value = int(text)
    if value < 1:
        raise argparse.ArgumentTypeError("must be 1 or more")
    return value


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description=(__doc__ or "").split("\n")[0])
    ap.add_argument("--jobs", type=Path, required=True, help="the job table (TOML)")
    ap.add_argument("--work", type=Path, required=True, help="a new folder for this run")
    ap.add_argument(
        "--native-venv", type=Path, required=True, help="a CLI venv with the native companion"
    )
    ap.add_argument("--corpus-root", type=Path, default=fetch.DEFAULT_OUT)
    ap.add_argument("--concurrency", type=_positive, default=8, help="jobs at once in the burst")
    ap.add_argument("--seed", type=int, help="burst order (default: random, and recorded)")
    return ap


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    # Children run in their own folders, so every path is made absolute. The venv keeps its links.
    work, venv, corpus = args.work.absolute(), args.native_venv.absolute(), args.corpus_root
    seed = secrets.randbelow(2**32) if args.seed is None else args.seed
    try:
        check_node()
        jobs = _judge.load_jobs(args.jobs.absolute())
        engine = check_venv(venv)
        if any(job.memory_expect for job in jobs):
            check_scopes()
        tiers = {tier: build_tier(tier, corpus.absolute()) for tier in {job.tier for job in jobs}}
        values = {tier: _watch.source_values(folder) for tier, folder in tiers.items()}
        refusals = {tier: RefusalSet.build(found) for tier, found in values.items()}
        if any(refusal.is_empty() for refusal in refusals.values()):
            raise SetupRefused("a tier holds no source value to look for in the output")
        new_private_dir(work)
    except (
        SetupRefused,
        _judge.JobTableRefused,
        synthea.SubsetRefused,
        fetch.FetchRefused,
        ManifestError,
    ) as refused:
        print(f"refused: {refused}", file=sys.stderr)
        return 2
    except OSError as error:
        print(f"refused: setup failed ({type(error).__name__})", file=sys.stderr)
        return 2
    try:
        judged = run_jobs(
            jobs, tiers, refusals, work, venv, concurrency=args.concurrency, seed=seed
        )
        keep = {name for job in judged if job["failed"] for name in (job["id"], job["project"])}
        document = _judge.results_document(
            judged,
            seed=seed,
            concurrency=args.concurrency,
            host=NODE,
            engine_version=engine,
            refusal_values={tier: len(found) for tier, found in values.items()},
            data_removed=drop_data(work, keep),
        )
        record = (json.dumps(document, indent=2) + "\n").encode("utf-8")
        publish_private_once(work / RESULTS, record)
    except BaseException:  # without a record nobody can use the data of these runs
        drop_data(work)
        raise
    for job in judged:
        print(f"{job['id']}: {', '.join(job['failed']) or 'passed'}")
    return 0 if document["passed"] else 1


def _stop(number: int, frame: object) -> NoReturn:
    sys.exit(128 + number)


def entry(argv: Sequence[str] | None = None) -> NoReturn:
    """`main` as a program: a stop signal unwinds like an error, so running jobs are stopped."""
    for number in (signal.SIGINT, signal.SIGTERM):
        signal.signal(number, _stop)
    sys.exit(main(argv))


if __name__ == "__main__":
    entry()
