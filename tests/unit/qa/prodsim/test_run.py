"""Prod-sim, driven through its command line with a stub venv whose Python is a stub `decoy`.

The stub reads what to do from its pipeline file and tells the serial pass from the burst pass by
the folder it runs in. It gives the envelope the backend evidence a current engine writes, so the
harness is tested without a native companion and without real data.
"""

from __future__ import annotations

import hashlib
import json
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
from scripts.qa.corpus import fetch, synthea
from scripts.qa.prodsim import _judge, run
from tests.unit.qa.test_synthea_subset import bundle_bytes, small_rows, use_tier

SOURCE_VALUE = "Zebulon-Quux-7781"
STUB = """#!{python}
import hashlib, json, os, pathlib, subprocess, sys, time

assert sys.argv[1] == "-P"
if sys.argv[2] == "-c":
    print(json.dumps({versions}))
    sys.exit(0)
assert sys.argv[2:4] == ["-m", "decoy"]
del sys.argv[1:4]
if sys.argv[1] == "info":
    print(json.dumps({{"native_companion": {{"present": {companion}, "ok": {companion}}}}}))
    sys.exit(0)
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
out = here / "out" / "p" / ("run-burst" if burst else "run-serial")
out.mkdir(parents=True)
body = hashlib.sha256((key + source).encode()).hexdigest()
if burst and plan.get("burst_differs"):
    body += "x"
output = plan.get("output", "patients.csv")
(out / output).write_text(body)
if plan.get("unreadable"):
    (out / output).chmod(0)
if burst and plan.get("overwrites_serial"):
    [old] = (here.parent.parent.parent / "serial" / here.parent.name).glob("project/out/p/*/*")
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
rc = plan.get("rc", 0)
delivery = {{"state": plan.get("state", "delivered"), "output": output}}
tables = [] if plan.get("no_tables") else [{{"name": "patients", "delivery": delivery}}]
tables += plan.get("more_tables", [])
result = {{"status": "succeeded" if rc == 0 else "failed",
           "exit_code": plan.get("exit_code", rc), "route": route,
           "tables": tables, "invocation_id": str(os.getpid())}}
doc = {{"output_dir": plan.get("output_dir", str(out)), "code": source, "result": result}}
print(json.dumps(doc))
print("." * plan.get("noise", 0), file=sys.stderr)
sys.exit(rc)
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
    """This host accepted as the test node, with one tiny tier. Returns the scratch folder."""
    mark = tmp_path / "cgroup.controllers"
    mark.write_text("memory")
    tier = tmp_path / "tier"
    tier.mkdir()
    (tier / "patients.csv").write_text(f"FIRST\n{SOURCE_VALUE}\n")
    monkeypatch.setattr(run, "CGROUP_V2", mark)
    monkeypatch.setattr(run.socket, "gethostname", lambda: run.NODE)
    monkeypatch.setattr(run, "build_tier", lambda name, corpus: tier)
    return tmp_path


def write_table(folder: Path, *rows: dict[str, Any]) -> Path:
    """A job table; each row may carry `plan`, what the stub does for that job."""
    lines = []
    for number, given in enumerate(rows, 1):
        row = {
            "id": f"job-{number}",
            "tier": "s",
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


@pytest.mark.parametrize("unreadable", [False, True])
def test_no_source_value_reaches_the_record_or_the_console(
    node: Path, unreadable: bool, capsys: pytest.CaptureFixture[str]
) -> None:
    plan = {"leak": True, "output": f"{SOURCE_VALUE}.csv", "unreadable": unreadable}
    assert start(node, {"plan": plan}) == 1
    # The stub did print the value, so its absence below is the harness's doing.
    assert SOURCE_VALUE in (node / "work/serial/job-1/stderr").read_text()
    shown = capsys.readouterr()
    record = (node / "work" / run.RESULTS).read_text()
    assert SOURCE_VALUE not in record + shown.out + shown.err
    assert results(node)["jobs"][0]["serial"]["route"] == _judge.UNRECOGNIZED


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
