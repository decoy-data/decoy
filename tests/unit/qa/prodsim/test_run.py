"""Prod-sim, driven through its command line with a stub venv whose Python is a stub `decoy`.

The stub reads what to do from its pipeline file and tells the serial pass from the burst pass by
the folder it runs in. It keeps run folders, `LATEST` and a library as the CLI does. It gives the envelope the backend evidence a current engine writes, so the
harness is tested without a native companion and without real data.
"""

from __future__ import annotations

import hashlib
import json
import os
import signal
import subprocess
import sys
import textwrap
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import psutil
import pytest
from scripts.bench import supervise
from scripts.qa.corpus import fetch, synthea
from scripts.qa.prodsim import _isolation, _judge, _memory, _watch, run
from scripts.qa.sweep import RefusalSet
from tests.unit.qa.test_synthea_subset import bundle_bytes, small_rows, use_tier

SOURCE_VALUE = "Zebulon-Quux-7781"
STUB = """#!{python}
import fcntl, hashlib, json, os, pathlib, subprocess, sys, time, uuid

assert sys.argv[1] == "-P"
if sys.argv[2] == "-c":
    print(json.dumps({versions}))
    sys.exit(0)
assert sys.argv[2:4] == ["-m", "decoy"]
del sys.argv[1:4]
if sys.argv[1] == "info":
    print(json.dumps({{"native_companion": {{"present": {companion}, "ok": {companion}}}}}))
    sys.exit(0)
store = pathlib.Path(".decoy/library/objects")
if sys.argv[1] == "library":
    assert "KEY" not in "".join(os.environ)
    assert sys.argv[2:] == ["fsck"]
    sys.exit(1 if (store / "unsound").exists() else 0)
name, args = sys.argv[2], sys.argv[3:]
plan = json.loads(pathlib.Path(name).read_text())
here = pathlib.Path.cwd()
burst = here.parent.parent.name == "burst"
source = pathlib.Path("patients.csv").read_text().split()[1]
mode = args[args.index("--mode") + 1]
if mode == "mask":
    assert args[args.index("--mask-secret") + 1] == "env:DECOY_PRODSIM_MASK_SECRET"
    key = os.environ["DECOY_PRODSIM_MASK_SECRET"]
else:
    assert "--key-label" in args and "--mask-secret" not in args
    key = os.environ["DECOY_MASTER_KEY"]
assert key not in args
if "hang" in plan:
    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)"])
    pids = pathlib.Path(plan["hang"])
    (pids / ("burst" if burst else "serial")).write_text(f"{{os.getpid()}} {{child.pid}}")
    time.sleep(120)
if "meet" in plan and burst:
    # Wait for the other job of the burst: this ends well only when both run at once.
    folder, other = pathlib.Path(plan["meet"]), plan["other"]
    (folder / here.parent.name).write_text("here")
    end = time.monotonic() + 30
    while not (folder / other).exists():
        if time.monotonic() > end:
            sys.exit(3)
        time.sleep(0.02)
temp = pathlib.Path(os.environ["TMPDIR"])
if not plan.get("no_scratch"):
    (temp / "spill").write_text("x")
    end = time.monotonic() + 30
    while not (temp.parent / "seen").exists():  # the harness has counted the file
        assert time.monotonic() < end
        time.sleep(0.01)
    if not plan.get("leaves_temp"):
        (temp / "spill").unlink()
invocation = plan.get("invocation") or str(uuid.uuid4())
ident = plan.get("run_id") or f"{{time.time_ns():020d}}-{{invocation[:8]}}"
out = here / "out" / pathlib.Path(name).stem / ident
out.mkdir(parents=True, exist_ok="run_id" in plan)
(out / "_decoy_publication.json").write_text("{{}}")
if plan.get("extra_file"):
    (out / "other.csv").write_text("x")
if plan.get("stray_folder"):
    (out.parent / "0-stray").mkdir()
body = hashlib.sha256((key + source).encode()).hexdigest()
if burst and plan.get("burst_differs"):
    body += "x"
output = plan.get("output", "patients.csv")
(out / output).write_text(body)
if plan.get("unreadable"):
    (out / output).chmod(0)
if burst and plan.get("overwrites_serial"):
    [old] = (here.parent.parent.parent / "serial" / here.parent.name).glob("project/out/*/0*/patients.csv")
    old.write_text(body + "x")
    (out / output).write_text(body + "x")
route = {{
    "execution_mode": "chunked", "compiled_kernel_ran": True,
    "executed_backends": ["rust_companion"], "backend_mix": "compiled",
    "native": {{"applicable": True, "state": "native"}},
}}
route.update(plan.get("route", {{}}))
for gone in plan.get("drop", []):
    del route[gone]
if plan.get("leak"):
    route = {{
        "execution_mode": source, "compiled_kernel_ran": source, "executed_backends": [source],
        "backend_mix": source, "native": {{"state": source}},
    }}
    print(source, file=sys.stderr)
if plan.get("prints_key"):
    print(json.dumps({{"key": key}}), file=sys.stderr)
if plan.get("locks_folder"):
    (here / "locked").mkdir()
    (here / "locked/copy.csv").write_text(source)
    (here / "locked").chmod(0o500)
if "says" in plan:
    print("note", plan["says"], file=sys.stderr)
limit = os.environ.get("STUB_LIMIT")
for line in plan.get("notices", []) if limit else []:
    print(line.format(limit=limit), file=sys.stderr)
if limit and "dies" in plan:
    os.kill(os.getpid(), plan["dies"]) if plan["dies"] < 128 else sys.exit(plan["dies"])
rc = plan.get("rc", 0)
delivery = {{"state": plan.get("state", "delivered"), "output": output}}
tables = [] if plan.get("no_tables") else [{{"name": "patients", "delivery": delivery}}]
tables += plan.get("more_tables", [])
result = {{"status": "succeeded" if rc == 0 else "failed",
           "exit_code": plan.get("exit_code", rc), "route": route,
           "tables": tables, "invocation_id": invocation}}
doc = {{"output_dir": plan.get("output_dir", str(out)), "result": result, "note": plan.get("note")}}
store.mkdir(parents=True, exist_ok=True)
kinds = plan.get("records", ["evidence", "run-result"])
for at, kind in enumerate(kinds):
    row = {{"kind": kind, "invocation_id": plan.get("recorded_as", invocation)}}
    (store / f"{{ident}}-{{at}}.json").write_text(json.dumps(row))
if plan.get("foreign_record"):
    (store / "foreign.json").write_text('{{"kind": "evidence", "invocation_id": "another"}}')
if "library" in plan:
    (store / plan["library"]).write_text("not a record")
with open(out.parent / ".lock", "w") as lock:
    fcntl.flock(lock, fcntl.LOCK_EX)
    latest, link = out.parent / "LATEST", out.parent / "current"
    if not latest.exists() or latest.read_text().strip() < ident:
        latest.write_text(ident + "\\n")
        link.unlink(missing_ok=True)
        link.symlink_to(ident)
    if plan.get("old_link"):
        link.unlink()
        link.symlink_to("0-other")
print(json.dumps(doc))
print("." * plan.get("noise", 0), file=sys.stderr)
sys.exit(rc)
"""


# As systemd does it: the command replaces the tool, and a folder of the scope holds the limit.
SYSTEMD_RUN = """#!/bin/sh
for word in "$@"; do
    case "$word" in
        --) break ;;
        --unit=*) unit="${{word#--unit=}}" ;;
        MemoryMax=*) limit="${{word#MemoryMax=}}" ;;
    esac
done
while [ "$1" != "--" ]; do shift; done
shift
[ -e "{root}/refuses" ] && exit 1
mkdir -p "{root}/scopes/$unit"
if [ -e "{root}/unlimited" ]; then echo max; else echo "$limit"; fi > "{root}/scopes/$unit/memory.max"
STUB_LIMIT="$limit" exec "$@"
"""
SYSTEMCTL = """#!/bin/sh
for unit in "$@"; do :; done
[ -d "{root}/scopes/$unit" ] && echo "/scopes/$unit"
exit 0
"""


def _script(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    path.chmod(0o755)


def make_venv(
    folder: Path, *, companion: bool = True, engine: str | None = None, cli: str | None = None
) -> Path:
    venv = folder / "venv"
    versions = {
        "cli": cli or str(run.ROOT / "src/decoy/__init__.py"),
        "engine": engine or run.engine_pin(),
    }
    stub = STUB.format(python=sys.executable, companion=companion, versions=versions)
    _script(venv / "bin/python", stub)
    # A `decoy` script left over from another venv: the harness must never run it.
    _script(venv / "bin/decoy", f"#!{sys.executable}\nraise SystemExit(9)\n")
    return venv


@pytest.fixture
def node(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """This host accepted as the test node, with one tiny tier. Returns the scratch folder.

    The real counter runs, and then tells the stub that it saw its temp file, so that no test
    depends on how often a loaded host takes a sample."""
    count = _watch.PeakFiles.__call__

    def count_and_tell(self: _watch.PeakFiles) -> None:
        count(self)
        if self.peak:
            (self.folder.parent / "seen").touch()

    monkeypatch.setattr(_watch.PeakFiles, "__call__", count_and_tell)
    mark = tmp_path / "cgroup.controllers"
    mark.write_text("memory")
    tier = tmp_path / "tier"
    tier.mkdir()
    (tier / "patients.csv").write_text(f"FIRST\n{SOURCE_VALUE}\n")
    monkeypatch.setattr(run, "CGROUP_V2", mark)
    _script(tmp_path / "bin/systemd-run", SYSTEMD_RUN.format(root=tmp_path))
    _script(tmp_path / "bin/systemctl", SYSTEMCTL.format(root=tmp_path))
    monkeypatch.setenv("PATH", f"{tmp_path / 'bin'}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setattr(run.socket, "gethostname", lambda: run.NODE)
    monkeypatch.setattr(run, "build_tier", lambda name, corpus: tier)
    return tmp_path


def write_table(folder: Path, *rows: dict[str, Any]) -> Path:
    """A job table; each row may carry `plan`, what the stub does for that job."""
    lines = []
    for number, given in enumerate(rows, 1):
        row = {
            "id": f"job-{number}",
            "tier": "m",
            "uses_scratch": True,
            "mode": "mask",
            "expect_exit": 0,
            "expect_route": "chunked",
            "expect_kernel": True,
            **given,
        }
        plan = row.pop("plan", {})
        row.setdefault("pipeline", f"p{number}.yaml")
        if "/" not in row["pipeline"]:
            target = {"path": "./" + plan.get("output", "patients.csv")}
            config = {"targets": {"patients": target}, **plan}
            (folder / row["pipeline"]).write_text(json.dumps(config))
        lines += ["[[jobs]]", *(f"{k} = {json.dumps(v)}" for k, v in row.items() if v is not None)]
    path = folder / "jobs.toml"
    path.write_text("\n".join(lines) + "\n")
    return path


def start(folder: Path, *rows: dict[str, Any], venv: Path | None = None, workers: int = 2) -> int:
    argv = ["--jobs", str(write_table(folder, *rows)), "--work", str(folder / "work")]
    argv += ["--native-venv", str(venv or make_venv(folder)), "--seed", "7"]
    return run.main([*argv, "--concurrency", str(workers)])


def left_in(folder: Path) -> set[str]:
    """Every file below a work folder, but for the mark of the `node` fixture."""
    files = (p for p in folder.rglob("*") if not p.is_dir() and p.name != "seen")
    return {p.relative_to(folder).as_posix() for p in files}


def results(folder: Path) -> dict[str, Any]:
    return json.loads((folder / "work" / run.RESULTS).read_text())


def failed(folder: Path) -> list[str]:
    return results(folder)["jobs"][0]["failed"]


# --- a passing run ----------------------------------------------------------------------------


def test_equal_runs_pass_and_the_record_holds_the_evidence(node: Path) -> None:
    assert start(node, {}, {"mode": "generate"}) == 0
    doc = results(node)
    assert (doc["passed"], doc["seed"], doc["concurrency"]) == (True, 7, 2)
    assert doc["engine_version"] == run.engine_pin()
    assert [job["id"] for job in doc["jobs"]] == ["job-1", "job-2"]
    for job in doc["jobs"]:
        assert job["failed"] == [] and job["digest_match"] and job["result_match"]
        for side in (job["serial"], job["burst"]):
            assert side["exit"] == 0 and side["reason"] is None
            assert side["route"] == "chunked" and side["compiled_kernel_ran"] is True
            assert side["executed_backends"] == ["rust_companion"]
            assert side["backend_mix"] == "compiled" and side["native_state"] == "native"
            assert type(side["wall_s"]) is float and type(side["peak_rss_bytes"]) is int
            assert side["scratch_peak_files"] == 1
            assert side["captures"] == {"stdout": "kept", "stderr": "kept"}
    assert doc["refusal_values"] == {"m": 1}


def test_the_burst_runs_jobs_at_the_same_time(node: Path) -> None:
    meet = node / "meet"
    meet.mkdir()
    rows = [{"plan": {"meet": str(meet), "other": other}} for other in ("job-2", "job-1")]
    assert start(node, *rows, workers=2) == 0


# --- what must fail ---------------------------------------------------------------------------


def test_a_burst_output_that_differs_from_the_serial_one_fails(node: Path) -> None:
    assert start(node, {"plan": {"burst_differs": True}}) == 1
    assert failed(node) == ["repeat-data"]
    assert results(node)["jobs"][0]["digest_match"] is False


def test_a_burst_job_cannot_change_what_it_is_compared_with(node: Path) -> None:
    assert start(node, {"plan": {"overwrites_serial": True}}) == 1
    assert failed(node) == ["repeat-data"]


def test_a_capture_over_the_limit_fails(node: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(_judge, "CAPTURE_LIMIT", 5000)
    assert start(node, {"plan": {"noise": 6000}}) == 1
    assert results(node)["jobs"][0]["serial"]["reason"] == "output-too-large"


@pytest.mark.parametrize("code", [False, 0.0, "0", None])
def test_an_exit_code_of_another_type_fails(node: Path, code: object) -> None:
    assert start(node, {"plan": {"exit_code": code}}) == 1
    assert {"serial-exit", "burst-exit"} <= set(failed(node))


def test_a_wrong_exit_fails(node: Path) -> None:
    assert start(node, {"plan": {"rc": 1}}) == 1
    assert failed(node)[:2] == ["serial-exit", "burst-exit"]
    side = results(node)["jobs"][0]["serial"]
    assert (side["exit"], side["reason"]) == (1, "unexpected-exit")


@pytest.mark.parametrize(
    ("plan", "check"),
    [
        ({"route": {"compiled_kernel_ran": False}}, "kernel"),
        ({"route": {"compiled_kernel_ran": None}}, "kernel"),
        ({"route": {"compiled_kernel_ran": 1}}, "kernel"),
        ({"drop": ["compiled_kernel_ran"]}, "kernel"),
        ({"drop": ["executed_backends"]}, "backends"),
        ({"drop": ["backend_mix"]}, "backends"),
        ({"route": {"executed_backends": ["another"]}}, "backends"),
        ({"route": {"backend_mix": "another"}}, "backends"),
        ({"route": {"execution_mode": "sequential"}}, "route"),
        ({"state": "none"}, "outputs"),
        ({"output_dir": "/"}, "outputs"),
        ({"unreadable": True}, "outputs"),
        # A table that was not delivered, or one listed twice, beside the declared one.
        ({"more_tables": [{"name": "b", "delivery": {"state": "failed"}}]}, "outputs"),
        ({"more_tables": [{"name": "patients", "delivery": {"state": "failed"}}]}, "outputs"),
        ({"targets": {"encounters": {"path": "patients.csv"}}}, "outputs"),
        # The run delivers one of the two files its pipeline declares.
        ({"targets": {"a": {"path": "patients.csv"}, "b": {"path": "b.csv"}}}, "outputs"),
    ],
)
def test_a_run_that_misses_its_row_fails(node: Path, plan: dict[str, Any], check: str) -> None:
    assert start(node, {"plan": plan}) == 1
    assert {f"serial-{check}", f"burst-{check}"} <= set(failed(node))


def test_missing_kernel_evidence_fails_a_row_that_expects_no_kernel_too(node: Path) -> None:
    row = {"expect_kernel": False, "kernel_note": "passthrough only"}
    assert start(node, {**row, "plan": {"drop": ["compiled_kernel_ran"]}}) == 1
    assert failed(node) == ["serial-kernel", "burst-kernel"]


def test_a_null_backend_mix_is_evidence(node: Path) -> None:
    quiet = {"compiled_kernel_ran": False, "executed_backends": [], "backend_mix": None}
    row = {"expect_kernel": False, "kernel_note": "passthrough only", "plan": {"route": quiet}}
    assert start(node, row) == 0


def test_two_runs_with_no_output_are_not_a_match(node: Path) -> None:
    assert start(node, {"plan": {"no_tables": True}}) == 1
    assert "repeat-data" in failed(node)


def _gone(pid: int) -> bool:
    try:
        return psutil.Process(pid).status() == psutil.STATUS_ZOMBIE
    except psutil.NoSuchProcess:
        return True


def _wait_until(ready: Callable[[], bool]) -> None:
    for _ in range(1500):
        if ready():
            return
        time.sleep(0.02)
    raise AssertionError("it did not happen in 30 seconds")


def _pids(path: Path) -> list[int]:
    return [int(word) for word in path.read_text().split()] if path.is_file() else []


@pytest.mark.serial  # a timeout on the wall clock: a loaded host may not start the stub in time
def test_a_job_past_its_timeout_is_killed_with_its_children(node: Path) -> None:
    pids = node / "pids"
    pids.mkdir()
    assert start(node, {"timeout_s": 3, "plan": {"hang": str(pids)}}) == 1
    for side in ("serial", "burst"):
        assert results(node)["jobs"][0][side]["reason"] == "timeout"
        job_and_child = _pids(pids / side)
        assert len(job_and_child) == 2
        _wait_until(lambda found=job_and_child: all(map(_gone, found)))


@pytest.mark.parametrize("number", [signal.SIGTERM, signal.SIGINT])
def test_a_stopped_harness_stops_its_jobs(node: Path, number: signal.Signals) -> None:
    pids = node / "pids"
    pids.mkdir()
    table = write_table(node, {"plan": {"hang": str(pids)}}, {})
    args = ["--jobs", str(table), "--work", str(node / "work"), "--native-venv"]
    args += [str(make_venv(node))]
    # The program itself, with this host accepted as the node.
    program = f"""
        import pathlib, socket
        from scripts.qa.prodsim import run
        socket.gethostname = lambda: run.NODE
        run.CGROUP_V2 = pathlib.Path({str(node / "cgroup.controllers")!r})
        run.build_tier = lambda name, corpus: pathlib.Path({str(node / "tier")!r})
        run.entry({args!r})
    """
    harness = subprocess.Popen(
        [sys.executable, "-c", textwrap.dedent(program)],
        cwd=run.ROOT,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        _wait_until(lambda: len(_pids(pids / "serial")) == 2)
        harness.send_signal(number)
        assert harness.wait(timeout=30) != 0
    finally:
        harness.kill()
    _wait_until(lambda: all(map(_gone, _pids(pids / "serial"))))
    assert not (node / "work/serial/job-2/stdout").exists()  # the queued job never started
    # No copy of the data is left, only what the killed job had printed.
    assert left_in(node / "work") == {"serial/job-1/stdout", "serial/job-1/stderr"}


@pytest.mark.parametrize("unreadable", [False, True])
def test_no_source_value_reaches_the_record_or_the_console(
    node: Path, unreadable: bool, capsys: pytest.CaptureFixture[str]
) -> None:
    plan = {"leak": True, "output": f"{SOURCE_VALUE}.csv", "unreadable": unreadable}
    assert start(node, {"plan": plan}) == 1
    side = results(node)["jobs"][0]["serial"]
    # The stub did print the value, so its absence below is the harness's doing.
    assert side["captures"] == {"stdout": "source-value", "stderr": "source-value"}
    shown = capsys.readouterr()
    record = (node / "work" / run.RESULTS).read_text()
    assert SOURCE_VALUE not in record + shown.out + shown.err
    assert side["route"] == _judge.UNRECOGNIZED


# --- isolation: what the jobs of a pass may do to each other ----------------------------------


def failed_jobs(folder: Path) -> dict[str, set[str]]:
    return {job["id"]: set(job["failed"]) for job in results(folder)["jobs"]}


def both(*words: str) -> set[str]:
    return {f"{side}-{word}" for side in ("serial", "burst") for word in words}


def shared(**plan: object) -> list[dict[str, Any]]:
    """Two jobs in one project. The rows share a pipeline, so they share its plan."""
    row = {"project": "together", "pipeline": "p1.yaml", "plan": plan}
    return [row, row]


def test_jobs_that_share_a_project_pass_when_each_keeps_to_its_own_run(node: Path) -> None:
    assert start(node, *shared(), {}) == 0
    assert [job["project"] for job in results(node)["jobs"]] == ["together", "together", "job-3"]


def test_two_jobs_that_write_one_run_folder_fail(node: Path) -> None:
    assert start(node, *shared(run_id="0-abcdef01", invocation="abcdef01-2"), {}) == 1
    found = failed_jobs(node)
    assert both("run-id") <= found["job-1"] and both("run-id") <= found["job-2"]
    assert found["job-3"] == set()


def test_a_run_folder_of_another_pipeline_fails(node: Path) -> None:
    (node / "out").mkdir()
    job = _judge.load_jobs(write_table(node, {}))[0]
    for name, own in (("p1", True), ("p2", False)):
        stated = {"output_dir": str(node / "out" / name / "0-abcdef01")}
        assert (_judge._run_folder(job, stated, node) is not None) is own


def test_a_run_folder_with_the_id_of_another_run_fails(node: Path) -> None:
    # As when two jobs report each other's folder: every id is used once, by the wrong job.
    assert start(node, {"plan": {"run_id": "0-abcdef01"}}, {}) == 1
    assert failed_jobs(node) == {"job-1": both("run-id"), "job-2": set()}


@pytest.mark.parametrize("plan", [{"extra_file": True}, {"stray_folder": True}])
def test_a_file_or_folder_that_is_nobodys_fails(node: Path, plan: dict[str, Any]) -> None:
    assert start(node, {"plan": plan}, {}) == 1
    assert failed_jobs(node) == {"job-1": both("run-files"), "job-2": set()}


def test_latest_must_name_the_newest_clean_run(node: Path) -> None:
    project = node / "project"
    newest, older = (_verdict(project, name) for name in ("2-new", "1-old"))
    runs = {"new": newest, "old": older}
    for latest, current, wrong in [
        ("2-new", "2-new", False),
        ("1-old", "1-old", True),
        ("2-new", "1-old", True),
        ("", "2-new", True),
    ]:
        (project / "out/p/LATEST").write_text(latest + "\n")
        (project / "out/p/current").unlink(missing_ok=True)
        (project / "out/p/current").symlink_to(current)
        assert _isolation._latest_is_wrong(runs) is wrong
    (project / "out/p/LATEST").unlink()
    assert _isolation._latest_is_wrong(runs)


def _verdict(project: Path, name: str) -> _judge.Verdict:
    folder = project / "out/p" / name
    folder.mkdir(parents=True)
    return _judge.Verdict({}, (), {}, folder, {"patients.csv": b"x"})


def test_a_job_that_lost_its_delivery_does_not_blame_its_neighbour(node: Path) -> None:
    folder = _verdict(node / "together/project", "1-a").folder
    assert folder is not None
    (folder / "patients.csv").write_text("x")
    (folder.parent / "2-not-delivered").mkdir()
    (folder.parent / "LATEST").write_text(folder.name)
    (folder.parent / "current").symlink_to(folder.name)
    envelopes = [{"result": {"invocation_id": ident}} for ident in ("a", "b")]
    kept = _judge.Verdict({}, (), envelopes[0], folder, {"patients.csv": b"x"})
    lost = _judge.Verdict({}, ("exit",), envelopes[1], None, {})
    rows = [("a", "evidence"), ("a", "run-result"), ("b", "run-result")]
    records = [{"invocation_id": ident, "kind": kind} for ident, kind in rows]
    jobs = _judge.load_jobs(write_table(node, *shared()))
    verdicts = {"job-1": kept, "job-2": lost}
    for sound, words in ((True, ()), (False, ("library",))):
        state = {"together": _isolation.LibraryState(sound, records)}
        judged = _isolation.judge_pass(jobs, verdicts, node, state)
        assert {job: v.failed for job, v in judged.items()} == {
            "job-1": words,
            "job-2": ("exit", *words),
        }


def test_a_link_to_another_run_fails(node: Path) -> None:
    assert start(node, {"plan": {"old_link": True}}) == 1
    assert set(failed(node)) == both("latest")


@pytest.mark.parametrize(
    ("plan", "word"),
    [
        ({"records": ["evidence"]}, "record-pair"),
        ({"records": ["evidence", "run-result", "run-result"]}, "record-pair"),
        ({"recorded_as": "another-run"}, "record-pair"),
        ({"foreign_record": True}, "record-pair"),
        ({"library": "torn.json"}, "record-pair"),
        ({"library": "unsound"}, "library"),
    ],
)
def test_a_library_without_one_sound_record_pair_per_job_fails(
    node: Path, plan: dict[str, Any], word: str
) -> None:
    assert start(node, {"plan": plan}, {}) == 1
    assert failed_jobs(node) == {"job-1": both(word), "job-2": set()}


def test_a_temp_file_left_behind_fails_and_names_its_job(node: Path) -> None:
    assert start(node, {}, {"plan": {"leaves_temp": True}}) == 1
    assert failed_jobs(node) == {"job-1": set(), "job-2": both("temp-empty")}


def test_a_temp_file_that_comes_after_its_job_ended_counts(node: Path) -> None:
    (node / "late").write_text("x")
    use = _watch.TempUse(node, private=True, peak_files=1)
    assert _watch.temp_problems(use, uses_scratch=True) == ("temp-empty",)


def test_a_scratch_job_that_wrote_no_temp_file_fails(node: Path) -> None:
    idle = {"plan": {"no_scratch": True}}
    assert start(node, idle, {**idle, "uses_scratch": False}) == 1
    assert failed_jobs(node) == {"job-1": both("temp-used"), "job-2": set()}
    assert results(node)["jobs"][0]["serial"]["scratch_peak_files"] == 0


def test_a_temp_folder_that_others_can_read_fails(
    node: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    make = run.make_private_dir

    def make_open(path: Path) -> None:
        make(path)
        if path.name == "tmp" and path.parent.name == "job-1":
            path.chmod(0o755)

    monkeypatch.setattr(run, "make_private_dir", make_open)
    assert start(node, {}, {}) == 1
    assert failed_jobs(node) == {"job-1": both("temp-private"), "job-2": set()}


@pytest.mark.parametrize("row", [{"uses_scratch": False}, {"tier": "s"}])
def test_a_table_without_a_large_scratch_job_is_refused(
    node: Path, row: dict[str, Any], capsys: pytest.CaptureFixture[str]
) -> None:
    assert "uses_scratch" in _refused(node, start(node, row), capsys)


@pytest.mark.parametrize("row", [{"tier": "l"}, {"pipeline": "p2.yaml"}])
def test_jobs_of_one_project_must_share_a_tier_and_a_pipeline(
    node: Path, row: dict[str, Any], capsys: pytest.CaptureFixture[str]
) -> None:
    one, two = shared()
    assert "share a tier" in _refused(node, start(node, one, {**two, **row}), capsys)


# --- memory: a burst run under a limit of its own ----------------------------------------------

NOTICE = "Memory fit not proven: lower bound 0 bytes, budget 7 bytes, host limit {limit} bytes."


def limited(*notices: str, **plan: object) -> dict[str, Any]:
    route = {"execution_mode": "sequential"}
    row = {"expect_route": "sequential", "memory_limit_peaks": 2}
    return {**row, "plan": {"route": route, "notices": list(notices), **plan}}


def test_a_limited_run_that_states_its_own_limit_passes(node: Path) -> None:
    assert start(node, limited("another line", NOTICE), {}) == 0
    job, other = results(node)["jobs"]
    limit = 2 * job["serial"]["peak_rss_bytes"]
    assert job["memory_limit_peaks"] == 2 and limit > 0
    assert job["burst"]["scope_memory_max_bytes"] == limit
    assert job["burst"]["notice_host_limit_bytes"] == limit
    for free in (job["serial"], other["burst"]):  # no limit, so nothing to record
        assert "scope_memory_max_bytes" not in free


def test_the_words_of_the_notice_may_change(node: Path) -> None:
    line = "Memory fit not proven: at least 0, planned 7, and the host has {limit}"
    assert start(node, limited(line)) == 0


@pytest.mark.parametrize(
    "notices",
    [
        [],
        [NOTICE, NOTICE],
        [f"note: {NOTICE}"],
        ["Memory fit not proven: budget 7 bytes, host limit {limit} bytes."],
        [f"{NOTICE} Row 3."],
    ],
)
def test_a_limited_run_without_one_readable_notice_fails(node: Path, notices: list[str]) -> None:
    assert start(node, limited(*notices)) == 1
    assert failed(node) == ["burst-memory-notice", "burst-memory-limit"]


def test_a_notice_with_another_limit_fails(node: Path) -> None:
    assert start(node, limited(NOTICE.format(limit=46284652544))) == 1
    assert failed(node) == ["burst-memory-limit"]
    assert results(node)["jobs"][0]["burst"]["notice_host_limit_bytes"] == 46284652544


def test_a_scope_that_did_not_take_the_limit_fails(node: Path) -> None:
    (node / "unlimited").touch()
    assert start(node, limited(NOTICE)) == 1
    assert failed(node) == ["burst-memory-limit"]
    assert results(node)["jobs"][0]["burst"]["scope_memory_max_bytes"] is None


@pytest.mark.parametrize("dies", [int(signal.SIGKILL), 137])
def test_a_kill_under_the_limit_is_a_setup_fault(node: Path, dies: int) -> None:
    assert start(node, limited(NOTICE, dies=dies)) == 1
    assert failed(node)[0] == "burst-exit"
    assert results(node)["jobs"][0]["burst"]["reason"] == "setup: memory limit too tight"


def test_another_end_under_the_limit_is_not_a_setup_fault(node: Path) -> None:
    assert start(node, limited(NOTICE, dies=int(signal.SIGSEGV))) == 1
    assert results(node)["jobs"][0]["burst"]["reason"] == "signal"


def test_the_harness_timeout_is_not_taken_for_the_limit() -> None:
    ended = supervise.Supervised(("x",), -int(signal.SIGKILL), True, 1, 1, 0, "", "", None)
    assert not _memory.was_killed(ended)


def test_a_node_that_cannot_limit_a_job_is_refused(
    node: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (node / "refuses").touch()
    assert "memory limit" in _refused(node, start(node, limited(NOTICE)), capsys)


@pytest.mark.parametrize(
    ("row", "word"),
    [
        ({"args": ["--quiet"]}, "--quiet"),
        ({"args": ["--chunked"]}, "forced route"),
        ({"expect_route": "chunked"}, "sequential"),
        ({"tier": "s"}, "tier m or l"),
        ({"mode": "generate"}, "tier m or l"),
        ({"memory_limit_peaks": 0}, "positive"),
        ({"memory_limit_peaks": True}, "wrong type"),
    ],
)
def test_a_row_that_could_not_show_the_notice_is_refused(
    node: Path, row: dict[str, Any], word: str, capsys: pytest.CaptureFixture[str]
) -> None:
    assert word in _refused(node, start(node, {}, {**limited(NOTICE), **row}), capsys)


# --- captured output and what stays on disk ---------------------------------------------------


def test_a_stream_with_a_source_value_is_reported_and_not_kept(node: Path) -> None:
    assert start(node, {"plan": {"says": f"row {SOURCE_VALUE.upper()}"}}) == 1
    assert set(failed(node)) == both("captures")
    captures = results(node)["jobs"][0]["serial"]["captures"]
    assert captures == {"stdout": "kept", "stderr": "source-value"}
    for side in ("serial", "burst"):
        assert (node / "work" / side / "job-1/stdout").is_file()
        assert not (node / "work" / side / "job-1/stderr").exists()


def test_a_stream_with_the_key_is_reported_and_not_kept(node: Path) -> None:
    assert start(node, {"plan": {"prints_key": True}}) == 1
    captures = results(node)["jobs"][0]["serial"]["captures"]
    assert set(failed(node)) == both("captures")
    assert captures == {"stdout": "kept", "stderr": "key"}
    assert not (node / "work/serial/job-1/stderr").exists()


def _state(surface: str, text: str, *values: str) -> str:
    return _watch.capture_state(surface, text, RefusalSet.build(values), "k" * 64, 10_000)


def test_a_number_is_a_count_unless_the_document_holds_it_as_text() -> None:
    assert _state("stdout", json.dumps({"rows": 2138}), "2138") == "kept"
    assert _state("stdout", json.dumps({"zip": "2138"}), "2138") == "source-value"


def test_a_number_in_a_plain_line_is_not_taken_for_a_count() -> None:
    assert _state("stdout", "patient ZIP: 02138\n", "02138") == "source-value"


def test_a_json_line_in_a_mixed_log_is_decoded() -> None:
    log = "started\n" + json.dumps({"first": "Zo\u00eb"}) + "\n"
    assert _state("stderr", log, "Zo\u00eb") == "source-value"
    assert _state("stderr", log, "Zelda") == "kept"


@pytest.mark.parametrize("value", ["Zo\u00eb-Quux-1", "Zebulon-Quux-7781"])
def test_a_json_escape_does_not_hide_a_source_value(node: Path, value: str) -> None:
    (node / "tier/patients.csv").write_text(f"FIRST\n{value}\n", encoding="utf-8")
    assert start(node, {"plan": {"note": f"first\n{value}"}}) == 1
    assert set(failed(node)) == both("captures")


def test_a_tier_with_no_source_value_is_refused(
    node: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (node / "tier/patients.csv").write_text("FIRST other\n")
    assert "source value" in _refused(node, start(node, {}), capsys)


def test_a_passing_run_leaves_its_record_and_its_logs_only(node: Path) -> None:
    assert start(node, *shared(), {}) == 0
    logs = {f"{s}/job-{n}/{t}" for s in ("serial", "burst") for n in (1, 2, 3) for t in run.STREAMS}
    assert left_in(node / "work") == {run.RESULTS, *logs}


def test_a_failing_run_keeps_the_data_of_the_failing_job_only(node: Path) -> None:
    assert start(node, {}, {"plan": {"leaves_temp": True}}, *shared_after_two()) == 1
    left = left_in(node / "work")
    assert {f"{side}/job-2/project/patients.csv" for side in ("serial", "burst")} <= left
    assert "burst/job-2/tmp/spill" in left
    others = {name for name in left if "/job-2/" not in name}
    assert {name.rpartition("/")[2] for name in others} == {run.RESULTS, *run.STREAMS}


def test_a_run_that_cannot_remove_the_data_does_not_pass(
    node: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert start(node, {"plan": {"locks_folder": True}}) == 1
    doc = results(node)
    assert (doc["passed"], doc["data_removed"], failed(node)) == (False, False, [])
    assert "could not be removed" in capsys.readouterr().err
    for locked in (node / "work").rglob("locked"):
        locked.chmod(0o700)  # for the cleanup of the test itself


def shared_after_two() -> list[dict[str, Any]]:
    return [{**row, "pipeline": "p3.yaml"} for row in shared()]


# --- setup refusals: exit 2, and no job starts ------------------------------------------------


def _refused(folder: Path, code: int, capsys: pytest.CaptureFixture[str]) -> str:
    assert code == 2 and not (folder / "work").exists()
    return capsys.readouterr().err


def test_another_host_is_refused(
    node: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(run.socket, "gethostname", lambda: "elsewhere")
    assert run.NODE in _refused(node, start(node, {}), capsys)


def test_a_host_without_cgroup_v2_is_refused(
    node: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(run, "CGROUP_V2", node / "absent")
    assert "cgroup" in _refused(node, start(node, {}), capsys)


@pytest.mark.parametrize(
    ("change", "word"),
    [
        ({"companion": False}, "companion"),
        ({"engine": "0.0.1"}, "engine"),
        ({"cli": "/site-packages/decoy/__init__.py"}, "checkout"),
    ],
)
def test_a_venv_that_would_not_test_the_native_route_is_refused(
    node: Path, change: dict[str, Any], word: str, capsys: pytest.CaptureFixture[str]
) -> None:
    assert word in _refused(node, start(node, {}, venv=make_venv(node, **change)), capsys)


def test_a_missing_venv_is_refused(node: Path, capsys: pytest.CaptureFixture[str]) -> None:
    _refused(node, start(node, {}, venv=node / "absent"), capsys)


def test_a_used_work_folder_is_refused(node: Path) -> None:
    (node / "work").mkdir()
    assert start(node, {}) == 2
    assert list((node / "work").iterdir()) == []


@pytest.mark.parametrize(
    ("row", "word"),
    [
        ({"args": ["--no-native"]}, "--no-native"),
        ({"args": ["--mode=generate"]}, "--mode"),
        ({"args": ["-mgenerate"]}, "long option"),
        ({"args": [1]}, "strings"),
        ({"expect_kernel": None}, "expect_kernel"),
        ({"expect_kernel": 1}, "expect_kernel"),
        ({"expect_kernel": False}, "kernel_note"),
        ({"expect_exit": 1}, "clean exit"),
        ({"expect_route": "fast"}, "route"),
        ({"tier": "xl"}, "tier"),
        ({"mode": "both"}, "mode"),
        ({"timeout_s": 0}, "timeout_s"),
        ({"project": "../up"}, "project"),
        ({"project": "job-1"}, "name of a job"),
        ({"uses_scratch": 1}, "uses_scratch"),
        ({"surprise": 1}, "unknown field"),
        ({"pipeline": "../p.yaml"}, "pipeline"),
        ({"id": "../up"}, "id"),
        ({"id": "job-1\n"}, "id"),
        ({"id": "job-1"}, "twice"),
        ({"plan": {"targets": {}}}, "targets"),
        ({"plan": {"targets": {"a": {"path": "/tmp/a.csv"}}}}, "targets"),
        ({"plan": {"targets": {"a": {"path": "b/../a.csv"}}}}, "targets"),
        ({"plan": {"targets": {"a": {"type": "file"}}}}, "targets"),
    ],
)
def test_a_bad_job_row_is_refused(
    node: Path, row: dict[str, Any], word: str, capsys: pytest.CaptureFixture[str]
) -> None:
    (node.parent / "p.yaml").write_text("{}")
    assert word in _refused(node, start(node, {}, row), capsys)


def test_an_empty_job_table_is_refused(node: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert "rows" in _refused(node, start(node), capsys)


def test_the_committed_job_table_covers_what_it_must() -> None:
    jobs = _judge.load_jobs(run.ROOT / "docs/qa/prodsim/jobs.toml")
    assert {(job.mode, job.tier) for job in jobs} == {(m, t) for m in _judge.MODES for t in "sml"}
    routes = {job.expect_route for job in jobs}
    assert routes == {"full_frame", "chunked", "out_of_core", "sequential"}
    assert {Path(name).suffix for job in jobs for name in job.outputs.values()} == {
        ".csv",
        ".parquet",
    }
    assert sum(bool(job.project) for job in jobs) == 4
    assert {job.tier for job in jobs if job.memory_limit_peaks} == {"m", "l"}


# --- the tiers and the vocabulary -------------------------------------------------------------


def test_a_tier_is_built_once_and_a_changed_copy_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    use_tier(monkeypatch, synthea.Tier(2, None))
    data = bundle_bytes(small_rows())
    item = synthea.source_item(fetch.DEFAULT_MANIFEST)
    pinned = type(item)(**{**vars(item), "sha256": hashlib.sha256(data).hexdigest()})
    bundle = tmp_path / "bundle.zip"
    bundle.write_bytes(data)
    monkeypatch.setattr(synthea, "source_item", lambda manifest: pinned)
    monkeypatch.setattr(fetch, "fetch_item", lambda item, out: bundle)

    folder = run.build_tier("t", tmp_path)
    before = (folder / "patients.csv").stat().st_ino
    assert run.build_tier("t", tmp_path) == folder
    assert (folder / "patients.csv").stat().st_ino == before
    (folder / "patients.csv").write_text("Id,DEATHDATE\n")
    with pytest.raises(synthea.SubsetRefused, match="digests"):
        run.build_tier("t", tmp_path)


def _enum(schema: dict[str, Any], node: dict[str, Any]) -> set[str]:
    """Every word a schema node allows, through references, unions and arrays."""
    found = {word for word in node.get("enum", []) if word is not None}
    if "const" in node:
        found.add(node["const"])
    if "$ref" in node:
        found |= _enum(schema, schema["$defs"][node["$ref"].rpartition("/")[2]])
    for part in [*node.get("anyOf", []), *([node["items"]] if "items" in node else [])]:
        found |= _enum(schema, part)
    return found


def test_the_shown_words_are_the_engines_own() -> None:
    from decoy_engine.run_result import RunResult

    schema = RunResult.model_json_schema()
    route = schema["$defs"]["Route"]["properties"]
    assert _enum(schema, route["execution_mode"]) == _judge.ROUTES
    native = schema["$defs"]["NativeRoute"]["properties"]
    assert _enum(schema, native["state"]) == _judge.NATIVE_STATES
    if "executed_backends" in route:  # an engine release that reports backend evidence
        assert _enum(schema, route["executed_backends"]) == _judge.BACKENDS
        assert _enum(schema, route["backend_mix"]) == _judge.BACKEND_MIXES
