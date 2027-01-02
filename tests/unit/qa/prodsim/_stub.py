"""The stub venv, node tools and helpers that the prod-sim tests share.

The stub `decoy` reads what to do from its pipeline file and tells the serial pass from the burst
pass by the folder it runs in. It keeps run folders, `LATEST` and a library as the CLI does. It
gives the envelope the backend evidence a current engine writes, so the harness is tested without a
native companion and without real data. The stub `systemd-run` and `systemctl` set no real limit.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import pytest
from scripts.qa.prodsim import _watch, run
from scripts.qa.sweep import RefusalSet

SOURCE_VALUE = "Zebulon-Quux-7781"
RUN_ID = "20260101T000000000000Z-abcdef01"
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
if "--explain-plan" in args:
    held = os.environ.get("STUB_LIMIT", "")
    memory = {{"need_bytes": 7, "limit_bytes": plan.get("plan_limit", int(held) if held.isdigit() else 0)}}
    body = {{"memory": memory, "memory_notice_due": plan.get("plan_due", True)}}
    print(json.dumps({{"execution_plan": body}}) if "plan_garbage" not in plan else "not json")
    sys.exit(plan.get("plan_rc", 0))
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
stamp = time.strftime("%Y%m%dT%H%M%S", time.gmtime()) + f"{{time.time_ns() // 1000 % 1000000:06d}}Z"
ident = plan.get("run_id") or f"{{stamp}}-{{invocation.replace('-', '')[:8]}}"
out = here / "out" / plan.get("name", pathlib.Path(name).stem) / ident
out.mkdir(parents=True, exist_ok="run_id" in plan)
(out / "_decoy_publication.json").write_text("{{}}")
if plan.get("extra_file"):
    (out / "other.csv").write_text("x")
if plan.get("stray_folder"):
    (out.parent / "0-stray").mkdir()
body = "FIRST\\nx" + hashlib.sha256((key + source).encode()).hexdigest() + "\\n"
if plan.get("echo"):
    body = "FIRST\\n" + source + "\\n"
if burst and plan.get("burst_differs"):
    body += "x"
output = plan.get("output", "patients.csv")
(out / output).write_text(body)
if plan.get("unreadable"):
    (out / output).chmod(0)
if burst and plan.get("overwrites_serial"):
    [old] = (here.parent.parent.parent / "serial" / here.parent.name).glob("project/out/*/*Z-*/patients.csv")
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
if limit and "dies" in plan:
    os.kill(os.getpid(), plan["dies"]) if plan["dies"] < 128 else sys.exit(plan["dies"])
rc = plan.get("rc", 0)
delivery = {{"state": plan.get("state", "delivered"), "output": output}}
rows_out = plan.get("burst_rows_out", 1) if burst else plan.get("rows_out", 1)
row = {{"name": "patients", "delivery": delivery, "rows_out": rows_out, "row_errors": 0}}
tables = [] if plan.get("no_tables") else [row]
tables += plan.get("more_tables", [])
result = {{"status": "succeeded" if rc == 0 else "failed",
           "exit_code": plan.get("exit_code", rc), "route": route,
           "warnings": plan.get("warnings", []),
           "tables": tables, "invocation_id": invocation}}
summary = [{{"name": "patients", "rows": plan.get("summary_rows", 1)}}]
doc = {{"output_dir": plan.get("output_dir", str(out)), "result": result, "note": plan.get("note")}}
doc["tables"] = summary
store.mkdir(parents=True, exist_ok=True)
kinds = plan.get("records", ["evidence", "run-result"])
for at, kind in enumerate(kinds):
    row = {{"kind": kind, "invocation_id": plan.get("recorded_as", invocation)}}
    row["id"], row["links"] = f"{{ident}}-{{kind}}", []
    said = plan.get("records_say_source")
    job = temp.parent.name
    if said in (True, job) or (said == "burst" and burst):
        row["note"] = source
    if plan.get("records_say_key"):
        row["note"] = key
    if kind == "run-result":
        row["links"] = [{{"rel": "evidence", "id": f"{{ident}}-evidence"}}]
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
[ -e "{root}/ignores" ] && limit=max
# The probe at the start gets what it asks for, so only a job meets the other limit.
[ -e "{root}/applies" ] && [ "$limit" != 1073741824 ] && limit=$(cat "{root}/applies")
echo "$limit" > "{root}/scopes/$unit/memory.max"
STUB_LIMIT="$limit" exec "$@"
"""
SYSTEMCTL = """#!/bin/sh
for unit in "$@"; do :; done
[ -d "{root}/scopes/$unit" ] && echo "/scopes/$unit"
exit 0
"""


def script(path: Path, text: str) -> None:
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
    script(venv / "bin/python", stub)
    # A `decoy` script left over from another venv: the harness must never run it.
    script(venv / "bin/decoy", f"#!{sys.executable}\nraise SystemExit(9)\n")
    return venv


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
            column = {"name": "FIRST", "strategy": "hash", "type": "faker"}
            table = {"name": "patients", "columns": [column], "generate_columns": [column]}
            table["row_count"] = 1
            sources = {"patients": {"path": "./patients.csv"}}
            config = {"targets": {"patients": target}, "tables": [table], "sources": sources}
            config |= plan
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


def refused(folder: Path, code: int, capsys: pytest.CaptureFixture[str]) -> str:
    assert code == 2 and not (folder / "work").exists()
    return capsys.readouterr().err


def both(*words: str) -> set[str]:
    return {f"{side}-{word}" for side in ("serial", "burst") for word in words}


def failed_jobs(folder: Path) -> dict[str, set[str]]:
    return {job["id"]: set(job["failed"]) for job in results(folder)["jobs"]}


def state_of(surface: str, text: str, *values: str) -> str:
    return _watch.capture_state(surface, text, RefusalSet.build(values), "k" * 64, 10_000)


def record_pair(ident: str, linked: str | None = None) -> list[dict[str, Any]]:
    """The two records of one run; `linked` is the run whose evidence the result record names."""
    link = {"rel": "evidence", "id": f"evidence-{linked or ident}"}
    return [
        {"invocation_id": ident, "kind": "evidence", "id": f"evidence-{ident}", "links": []},
        {"invocation_id": ident, "kind": "run-result", "id": f"result-{ident}", "links": [link]},
    ]
