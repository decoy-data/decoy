"""AT-28: the matrix runner files each violation through the real writer, replays it from a fresh
home through `repro.run`, and keeps its cell ids and run list honest.

Cells run through an injected executor, or through a stand-in `decoy` script on PATH, so no real
long run starts. Mutation M11: `runner.py` drops a violation without calling `findings.write`."""

from __future__ import annotations

import csv
import dataclasses
import hashlib
import io
import json
import sys
from pathlib import Path

import pytest

if sys.version_info >= (3, 11):
    import tomllib
else:
    import tomli as tomllib

from scripts.qa import findings, passes, repro
from scripts.qa.corpus import generate
from scripts.qa.corpus.manifest import load_manifest
from scripts.qa.matrix import cases, plan, runner
from scripts.qa.matrix.checks import Execution
from scripts.qa.sweep import RefusalSet, read_needles
from scripts.qa.textio import Refused

ROOT = Path(__file__).resolve().parents[3]
SEED = 7
ITEM = "single-csv-s"
SPEC = f"""
pass_id = "pass-1"
platform = "linux-x86_64"
bundle_digest = "sha256:00ab"
cli_version = "1.0.0"
engine_version = "1.0.0"
corpus_seed = {SEED}
corpus_items = ["{ITEM}"]

[[testers]]
id = "l1-lib"
layer = "L1"
persona = ""
group = "library"
brief = "checklist-pass"
checklist_group = "LIB"
"""
MASK = next(m for m in plan.load(ROOT / "docs/qa/matrix.toml") if m.name == "mask")
GEN = next(m for m in plan.load(ROOT / "docs/qa/matrix.toml") if m.name == "generate")
TEXT = ("name", "email", "note")


def entry(index: int, matrix: plan.Matrix = MASK, **over: str) -> dict:
    values = {p: v[0] for p, v in matrix.parameters.items()}
    if matrix is MASK:
        values |= {
            "source": "csv",
            "size_tier": "S",
            "subset": "no subset block",
            "mask_secret": "env: ref",
            "target_format": "csv",
        }
    return {"index": index, "expect": "pass", "values": values | over, "ignored_flag_checks": []}


def runlist(matrix: plan.Matrix, *entries: dict) -> bytes:
    return json.dumps({"matrix": matrix.name, "runs": list(entries)}).encode()


def table(rows: list[dict]) -> bytes:
    buf = io.StringIO(newline="")
    out = csv.DictWriter(buf, list(rows[0]), lineterminator="\n")
    out.writeheader()
    out.writerows(rows)
    return buf.getvalue().encode()


@pytest.fixture
def world(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    corpus, docs, run_root = tmp_path / "corpus", tmp_path / "docs", tmp_path / "runs"
    items = {i.id: i for i in load_manifest(findings.MANIFEST)}
    generate.generate_item(items[ITEM], corpus, SEED)
    docs.mkdir()
    (docs / "cli-reference.md").write_text("line\n")
    run_root.mkdir(mode=0o700)
    passes.init(passes.load_spec(SPEC), run_root, corpus, docs)
    run = runner.load_pass("pass-1", run_root, tmp_path / "found", corpus, "tok-1")
    # `1` and `M` are in the refusal set: a fixed text field must not trip on a flag or a tier.
    run = dataclasses.replace(run, refusal=RefusalSet.build(["1", "M"]))
    return run


def source_rows(run: runner.Pass) -> list[dict]:
    return list(csv.DictReader((run.corpus / ITEM / "people.csv").open(newline="")))


def masked(rows: list[dict], *, retain: bool = False) -> bytes:
    out = []
    for r in rows:
        new = dict(r)
        for col in TEXT:
            new[col] = "H" + hashlib.sha1(r[col].encode()).hexdigest()[:12]
        if retain:
            new["name"] = r["name"]
        out.append(new)
    return table(out)


def good(run: runner.Pass, *, retain_on_threads_1: bool = False):
    rows = source_rows(run)

    def execute(cell) -> Execution:
        if cell.matrix == "generate":
            return Execution(
                0,
                "",
                "",
                {"customers.csv": table([{"customers_id": i, "label": "A"} for i in range(200)])},
            )
        retain = retain_on_threads_1 and "--threads" in cell.argv and "1" in cell.argv
        return Execution(0, "", "", {"people.csv": masked(rows, retain=retain)})

    return execute


def records(run: runner.Pass) -> dict[str, dict]:
    folder = run.findings_root / "pass-1"
    found = {p.name: tomllib.loads(p.read_text()) for p in folder.glob("l4-*.toml")}
    return {n: r for n, r in found.items() if ".results." not in n}


def bugs(run: runner.Pass) -> list[dict]:
    return [r for r in records(run).values() if r.get("kind") == "bug"]


def test_a_clean_run_files_no_bug_and_marks_the_cell_pass(world) -> None:
    states = runner.run_matrix(world, runlist(MASK, entry(0)), good(world))
    assert states == {"mask-000": "pass"}
    assert bugs(world) == []
    assert {r["kind"] for r in records(world).values()} == {"performance"}


def planted_run(world, tmp_path_factory=None) -> dict[str, str]:
    needle = read_needles((world.folder / "needles.txt").read_text())[0].decode()
    base = good(world, retain_on_threads_1=True)

    def execute(cell) -> Execution:
        ex = base(cell)
        if cell.matrix == "generate":
            return dataclasses.replace(ex, stderr=f"note: {needle}\n")
        return ex

    mask = runlist(MASK, entry(0, threads="--threads 1"))
    return runner.run_matrix(world, mask, execute)


def test_an_i1_retained_marker_and_an_i7_marker_are_filed_through_the_real_writer(world) -> None:
    assert planted_run(world) == {"mask-000": "fail"}
    (bug,) = bugs(world)
    assert (bug["layer"], bug["signature"], bug["config"]) == ("L4", "recurred I1", "mask-000")
    assert bug["corpus_item"] == ITEM and cases.CASE_ID.fullmatch(bug["coordinate"])
    script = (world.findings_root / "pass-1" / f"{bug['id']}.repro.sh").read_bytes()
    assert script == cases.render_replay(bug["coordinate"])
    # the sheet links the failing cell to its finding
    sheet = next((world.findings_root / "pass-1" / "results").glob("*.toml"))
    assert bug["id"] in sheet.read_text()


def test_a_generate_i7_marker_is_filed_with_the_no_input_identity(world) -> None:
    needle = read_needles((world.folder / "needles.txt").read_text())[0].decode()
    ok = good(world)

    def execute(cell) -> Execution:
        return dataclasses.replace(ok(cell), stderr=f"x {needle}")

    assert runner.run_matrix(world, runlist(GEN, entry(0, GEN)), execute) == {
        "generate-000": "fail"
    }
    (bug,) = bugs(world)
    assert (bug["corpus_item"], bug["signature"]) == (cases.NO_INPUT, "recurred I7")
    assert bug["coordinate"].startswith("g")


def test_a_candidate_supplied_copy_of_the_rendered_script_is_refused(world) -> None:
    planted_run(world)
    (bug,) = bugs(world)
    candidate = {
        k: bug[k]
        for k in (
            "id",
            "kind",
            "command",
            "config",
            "expected",
            "actual",
            "exit",
            "signature",
            "coordinate",
            "route",
            "tier",
        )
    }
    candidate["id"] = "l4-aaaaaaaaaaaa"
    script = cases.render_replay(bug["coordinate"])
    ctx = world.context(_cell(world), bug=True)
    with pytest.raises(Refused):  # the fixed text holds `m`, which the refusal set holds
        findings.write(
            world.findings_root,
            "pass-1",
            candidate,
            world.needles,
            world.refusal,
            context=ctx,
            artifacts={"repro.sh": script},
        )
    with pytest.raises(Refused):  # a host-rendered script may not come with a candidate's own
        findings.write(
            world.findings_root,
            "pass-1",
            candidate,
            world.needles,
            world.refusal,
            context=ctx,
            artifacts={"repro.sh": script},
            replay_case=bug["coordinate"],
        )


def _cell(world):
    return runner.make_cell(world, "mask", entry(0), "0" * 64)


def test_a_case_identity_for_generate_input_is_refused_on_a_mask_record(world) -> None:
    candidate = {
        "id": "l4-bbbbbbbbbbbb",
        "kind": "bug",
        "command": "decoy run",
        "config": "mask-000",
        "expected": "I1 holds",
        "actual": "I1 x",
        "exit": 0,
        "signature": "recurred I1",
        "coordinate": "g" + "0" * 16,
    }
    mask_ctx = world.context(_cell(world), bug=True)
    no_input = dataclasses.replace(mask_ctx, corpus_item=cases.NO_INPUT)
    case = candidate["coordinate"]
    with pytest.raises(Refused):  # a generate case on a manifest item
        findings.write(
            world.findings_root,
            "pass-1",
            candidate,
            world.needles,
            world.refusal,
            context=mask_ctx,
            replay_case=case,
        )
    candidate["coordinate"] = case = "m" + "0" * 16
    with pytest.raises(Refused):  # no-input on a mask case
        findings.write(
            world.findings_root,
            "pass-1",
            candidate,
            world.needles,
            world.refusal,
            context=no_input,
            replay_case=case,
        )


def test_a_refused_cell_that_exits_zero_is_an_i6_finding(world) -> None:
    e = entry(0) | {"expect": "refused"}
    assert runner.run_matrix(world, runlist(MASK, e), good(world)) == {"mask-000": "fail"}
    assert [b["signature"] for b in bugs(world)] == ["recurred I6"]


def test_an_ignored_flag_pair_with_one_changed_byte_is_an_i3_finding(world) -> None:
    e = entry(0, chunked="--chunked", threads="--threads 4") | {
        "ignored_flag_checks": ["mask-chunked-threads-output-equal"]
    }
    rows = source_rows(world)

    def execute(cell) -> Execution:
        data = masked(rows)
        return Execution(
            0, "", "", {"people.csv": data if "--threads" in cell.argv else data + b" "}
        )

    assert runner.run_matrix(world, runlist(MASK, e), execute) == {"mask-000": "fail"}
    assert {b["signature"] for b in bugs(world)} == {"recurred I3"}


def test_a_timeout_is_a_stall_event_and_no_finding(world) -> None:
    def stuck(cell) -> Execution:
        return Execution(-9, "", "", {}, timed_out=True)

    assert runner.run_matrix(world, runlist(MASK, entry(0)), stuck) == {"mask-000": "blocked"}
    assert bugs(world) == []
    (event,) = (world.findings_root / "pass-1" / "events").glob("*.toml")
    assert tomllib.loads(event.read_text())["event"] == "stall"


def test_a_second_run_list_for_the_same_pass_is_refused(world) -> None:
    runner.run_matrix(world, runlist(MASK, entry(0)), good(world))
    with pytest.raises(Refused):
        runner.run_matrix(world, runlist(MASK, entry(0), entry(1)), good(world))


def test_tier_filters_before_the_cell_limit_and_keeps_positions(world) -> None:
    other = entry(1, size_tier="M")
    states = runner.run_matrix(
        world, runlist(MASK, other, entry(2), entry(3)), good(world), tier="S", limit=1
    )
    assert list(states) == ["mask-002"]


# Replay through repro.run -------------------------------------------------------------------

FAKE = """
import csv, hashlib, json, os, sys
argv = sys.argv[1:]
config = json.load(open("pipeline.yaml"))
out = argv[argv.index("--out-dir") + 1] if "--out-dir" in argv else "out"
os.makedirs(out, exist_ok=True)
RETAIN = {retain}
if not config["sources"]:
    sys.stderr.write("note: {needle}\\n" if {leak} else "")
    with open(out + "/customers.csv", "w", newline="") as f:
        w = csv.writer(f, lineterminator="\\n")
        w.writerow(["customers_id", "label"])
        w.writerows([[i, "A"] for i in range(200)])
    sys.exit(0)
for table in config["tables"]:
    src = config["sources"][table["name"]]["path"]
    rows = list(csv.DictReader(open(src, newline="")))
    hashed = [c["name"] for c in table["columns"] if c["strategy"] == "hash"]
    for r in rows:
        for c in hashed:
            if not (RETAIN and c == "name" and "--threads" in argv and "1" in argv):
                r[c] = "H" + hashlib.sha1(r[c].encode()).hexdigest()[:12]
    with open(out + "/" + table["name"] + ".csv", "w", newline="") as f:
        w = csv.DictWriter(f, list(rows[0]), lineterminator="\\n")
        w.writeheader()
        w.writerows(rows)
"""


def through(tmp_path: Path, script: Path):
    prefix = [str(install(tmp_path, script))]

    def execute(cell) -> Execution:
        return runner.subprocess_execute(cell, timeout=120, path_prefix=prefix)

    return execute


def stub(tmp_path: Path, name: str, *, retain: bool, leak: bool, needle: str) -> Path:
    path = tmp_path / f"{name}.py"
    path.write_text(FAKE.format(retain=retain, leak=leak, needle=needle))
    return path


def install(tmp_path: Path, script: Path) -> Path:
    bindir = tmp_path / "bin"
    bindir.mkdir(exist_ok=True)
    wrapper = bindir / "decoy"
    wrapper.write_text(f'#!/bin/sh\nexec {sys.executable} {script} "$@"\n')
    wrapper.chmod(0o700)
    return bindir


def replay_result(world, tmp_path: Path, bug: dict, script: Path) -> repro.Result:
    text = (world.findings_root / "pass-1" / f"{bug['id']}.repro.sh").read_text()
    command = ["sh", "-c", text.replace("python", sys.executable, 1)]
    env = {"PYTHONPATH": str(ROOT), runner.CASES_ENV: str(world.folder / runner.CASES_DIR)}
    return repro.run(
        command,
        bug["exit"],
        f"recurred {bug['signature'].split()[-1]}",
        real=[sys.executable, str(script)],
        replay=True,
        extra_env=env,
    )


def test_both_bugs_replay_from_a_fresh_home_and_only_the_unfixed_stub_recurs(
    world, tmp_path: Path
) -> None:
    needle = read_needles((world.folder / "needles.txt").read_text())[0].decode()
    buggy = stub(tmp_path, "buggy", retain=True, leak=True, needle=needle)
    fixed = stub(tmp_path, "fixed", retain=False, leak=False, needle=needle)
    execute = through(tmp_path, buggy)
    mask = entry(0, threads="--threads 1")
    assert runner.run_matrix(world, runlist(MASK, mask), execute) == {"mask-000": "fail"}
    by_item = {b["corpus_item"]: b for b in bugs(world)}
    assert set(by_item) == {ITEM}
    assert replay_result(world, tmp_path, by_item[ITEM], buggy) == repro.Result(True, "recurred")
    assert replay_result(world, tmp_path, by_item[ITEM], fixed) == repro.Result(
        False, "not recurred"
    )


def test_the_generate_bug_replays_with_a_witness(world, tmp_path: Path) -> None:
    needle = read_needles((world.folder / "needles.txt").read_text())[0].decode()
    buggy = stub(tmp_path, "buggy", retain=False, leak=True, needle=needle)
    fixed = stub(tmp_path, "fixed", retain=False, leak=False, needle=needle)
    execute = through(tmp_path, buggy)
    assert runner.run_matrix(world, runlist(GEN, entry(0, GEN)), execute) == {
        "generate-000": "fail"
    }
    (bug,) = bugs(world)
    assert bug["corpus_item"] == cases.NO_INPUT
    assert replay_result(world, tmp_path, bug, buggy) == repro.Result(True, "recurred")
    assert replay_result(world, tmp_path, bug, fixed) == repro.Result(False, "not recurred")


def test_the_replay_refuses_an_index_that_does_not_match_its_case(world, tmp_path: Path) -> None:
    runner.run_matrix(world, runlist(MASK, entry(0)), good(world))
    index = world.folder / runner.CASES_DIR
    (case_file,) = index.glob("*.json")
    doc = json.loads(case_file.read_text())
    doc["entry"]["index"] = 5
    case_file.write_text(json.dumps(doc))
    with pytest.raises(Refused):
        runner.replay(case_file.stem, index, good(world))
