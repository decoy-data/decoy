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

from scripts.qa import findings, passes, repro, results, session_record
from scripts.qa.corpus import generate
from scripts.qa.corpus.manifest import load_manifest
from scripts.qa.matrix import cases, cells, checks, plan, runner
from scripts.qa.matrix.checks import Execution
from scripts.qa.sweep import RefusalSet, read_needles
from scripts.qa.textio import Refused

ROOT = Path(__file__).resolve().parents[3]
SEED = 7
ITEM = "single-csv-s"
FWF = "single-fixed-width-s"
SPEC = f"""
pass_id = "pass-1"
platform = "linux-x86_64"
bundle_digest = "sha256:00ab"
cli_version = "1.0.0"
engine_version = "1.0.0"
corpus_seed = {SEED}
corpus_items = ["{ITEM}", "{FWF}"]

[[testers]]
id = "l1-lib"
layer = "L1"
persona = ""
group = "library"
brief = "checklist-pass"
checklist_group = "LIB"
corpus_item = "{ITEM}"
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


def bundle(tmp_path: Path) -> Path:
    """A bundle whose `decoy` names the version the pass saved."""
    folder = tmp_path / "bundle"
    folder.mkdir(exist_ok=True)
    (folder / "decoy").write_text('#!/bin/sh\necho "decoy 1.0.0"\n')
    (folder / "decoy").chmod(0o700)
    return folder


@pytest.fixture
def world(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    corpus, docs, run_root = tmp_path / "corpus", tmp_path / "docs", tmp_path / "runs"
    items = {i.id: i for i in load_manifest(findings.MANIFEST)}
    generate.generate_item(items[ITEM], corpus, SEED)
    generate.generate_item(items[FWF], corpus, SEED)
    docs.mkdir()
    (docs / "cli-reference.md").write_text("line\n")
    run_root.mkdir(mode=0o700)
    passes.init(passes.load_spec(SPEC), run_root, corpus, docs)
    run = runner.load_pass(
        "pass-1", run_root, tmp_path / "found", "tok-1", bundle(tmp_path) / "decoy"
    )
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
            0,
            "",
            "",
            {"people.csv": data if "--threads" in cell.argv else data.replace(b"H", b"G", 1)},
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
if argv == ["--version"]:
    print("decoy 1.0.0")
    sys.exit(0)
config = json.load(open("pipeline.yaml"))
out = argv[argv.index("--out-dir") + 1] if "--out-dir" in argv else "out"
os.makedirs(out, exist_ok=True)
RETAIN = {retain}
if {echo}:
    sys.stderr.write("key=" + os.environ.get("DECOY_QA_MASK_SECRET", "") + "\\n")
os.makedirs(out, exist_ok=True)
open(out + "/LATEST", "w").write(os.urandom(8).hex())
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
    decoy = str(install(tmp_path, script) / "decoy")

    def execute(cell) -> Execution:
        return runner.subprocess_execute(cell, timeout=120, decoy=decoy)

    return execute


def stub(
    tmp_path: Path, name: str, *, retain: bool, leak: bool, needle: str, echo: bool = False
) -> Path:
    path = tmp_path / f"{name}.py"
    path.write_text(FAKE.format(retain=retain, leak=leak, needle=needle, echo=echo))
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
    env = {
        "PYTHONPATH": str(ROOT),
        runner.CASES_ENV: str(world.folder / runner.CASES_DIR),
        runner.BUNDLE_ENV: str(install(tmp_path, script)),
    }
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
        runner.replay(case_file.stem, index, bundle(tmp_path) / "decoy", good(world))


# Review round 1 (Codex R1 at 3e3b8e73) --------------------------------------------------------

PAIR = ["mask-chunked-threads-output-equal"]


def l4_candidate(coordinate: str, ident: str = "l4-aaaaaaaaaaaa") -> dict:
    return {
        "id": ident, "kind": "bug", "command": "decoy run", "config": "mask-000",
        "expected": "I1 holds", "actual": "I1 same-row", "exit": 0,
        "signature": "recurred I1", "coordinate": coordinate,
    }  # fmt: skip


def test_an_l4_repro_is_only_ever_the_host_template(world) -> None:
    planted_run(world)
    (bug,) = bugs(world)
    folder = world.findings_root / "pass-1"
    # A genuine host script reads back even though the refusal set holds `m` (its fixed text is
    # never rescanned) ...
    findings.check_stored(folder, bug["id"], world.needles, world.refusal, None)
    # ... a caller-supplied L4 script is refused at write, and an altered one at read.
    ctx = world.context(_cell(world), bug=True)
    with pytest.raises(Refused):
        findings.write(
            world.findings_root, "pass-1", l4_candidate(bug["coordinate"]), world.needles,
            world.refusal, context=ctx, artifacts={"repro.sh": b"decoy run\n"},
        )  # fmt: skip
    (folder / f"{bug['id']}.repro.sh").write_bytes(b"decoy run\n")
    with pytest.raises(Refused):
        findings.check_stored(folder, bug["id"], world.needles, world.refusal, None)


def test_a_case_shaped_coordinate_on_a_non_l4_record_is_scanned_for_values(world) -> None:
    coordinate = "m" + "a" * 16
    refusal = RefusalSet.build([coordinate])
    ctx = findings.HarnessContext(
        tester="l4", layer="L2", persona="", group="run", platform="linux-x86_64",
        cli_version="1.0.0", engine_version="1.0.0", bundle_digest="sha256:00ab", corpus_item=ITEM,
    )  # fmt: skip
    with pytest.raises(Refused):
        findings.write(
            world.findings_root, "pass-1", l4_candidate(coordinate), world.needles, refusal,
            context=ctx, artifacts={"repro.sh": b"decoy run\n"},
        )  # fmt: skip


def test_the_sheet_and_the_findings_pass_the_stored_checks(world) -> None:
    planted_run(world)
    session_record.open_store(world.findings_root, world.folder)  # paired before the first write
    sheet = next((world.findings_root / "pass-1" / "results").glob("*.toml"))
    ident = sheet.name.removesuffix(".results.toml")
    scope = session_record.stored_sheet_scope(world.folder, world.findings_root, ident)
    assert results.read_stored(sheet.read_bytes(), scope, world.needles)["mask-000"][0] == "fail"
    for record in records(world).values():
        findings.check_stored(
            world.findings_root / "pass-1", record["id"], world.needles, world.refusal, None
        )  # fmt: skip


@pytest.mark.parametrize("bad", ["../runs/pass-1", "pass-1/", "..", "pass-1/../pass-1"])
def test_a_pass_argument_that_leaves_the_run_root_is_refused(world, bad: str) -> None:
    with pytest.raises(Refused):
        runner.load_pass(
            bad,
            world.folder.parent,
            world.findings_root,
            "tok-1",
            bundle(world.folder.parent.parent) / "decoy",
        )
    with pytest.raises(Refused):
        runner.load_pass(
            str(world.folder),
            world.folder.parent,
            world.findings_root,
            "tok-1",
            bundle(world.folder.parent.parent) / "decoy",
        )


def test_a_cell_cannot_use_an_item_outside_the_saved_pass_or_a_path_lookup(world, tmp_path) -> None:
    with pytest.raises(cells.CellError):
        runner.make_cell(world, "mask", entry(0, source="tsv"), "0" * 64)  # not a saved item
    assert runner.bundle_binary(tmp_path) is None
    (tmp_path / "decoy").write_text("#!/bin/sh\n")
    assert runner.bundle_binary(tmp_path) is None  # not executable
    (tmp_path / "decoy").chmod(0o700)
    assert runner.bundle_binary(tmp_path) == (tmp_path / "decoy").resolve()


def test_the_repro_command_verifies_an_l4_finding(world, tmp_path, monkeypatch, capsys) -> None:
    needle = read_needles((world.folder / "needles.txt").read_text())[0].decode()
    buggy = stub(tmp_path, "buggy", retain=True, leak=False, needle=needle)
    fixed = stub(tmp_path, "fixed", retain=False, leak=False, needle=needle)
    execute = through(tmp_path, buggy)
    assert runner.run_matrix(world, runlist(MASK, entry(0, threads="--threads 1")), execute)
    (bug,) = bugs(world)
    record = world.findings_root / "pass-1" / f"{bug['id']}.toml"
    cases_dir = ["--cases", str(world.folder / runner.CASES_DIR)]
    args = ["--record", str(record), *cases_dir, "--bundle", str(install(tmp_path, buggy))]
    assert repro.main(args) == 0
    assert capsys.readouterr().out.strip() == "recurred"
    other = tmp_path / "other"
    other.mkdir()
    args = ["--record", str(record), *cases_dir, "--bundle", str(install(other, fixed))]
    assert repro.main(args) == 1
    assert capsys.readouterr().out.strip() == "not recurred"


def test_a_partner_timeout_keeps_the_crash_of_the_first_run(world) -> None:
    pair = entry(0, chunked="--chunked", threads="--threads 4") | {"ignored_flag_checks": PAIR}

    def execute(cell) -> Execution:
        if "--threads" in cell.argv:
            return Execution(3, "", "", {})  # a crash with no refusal text
        return Execution(-9, "", "", {}, timed_out=True)

    assert runner.run_matrix(world, runlist(MASK, pair), execute) == {"mask-000": "fail"}
    assert [b["signature"] for b in bugs(world)] == ["recurred I6"]
    assert len(list((world.findings_root / "pass-1" / "events").glob("*.toml"))) == 1


def test_a_fixed_width_source_is_read_and_a_bad_output_is_a_finding(world) -> None:
    cell = runner.make_cell(world, "mask", entry(0, source="fixed-width"), "0" * 64)
    source = checks.read_source(cell, world.corpus)["people"]
    ok = lambda c: Execution(0, "", "", {"people.csv": masked(source)})  # noqa: E731
    assert runner.run_matrix(world, runlist(MASK, entry(0, source="fixed-width")), ok) == {
        "mask-000": "pass"
    }


def test_an_unreadable_output_is_a_finding_not_an_abort(tmp_path, world) -> None:
    bad = lambda c: Execution(0, "", "", {"people.parquet": b"not parquet"})  # noqa: E731
    states = runner.run_matrix(world, runlist(MASK, entry(0, target_format="parquet")), bad)
    assert states == {"mask-000": "fail"}
    assert [b["signature"] for b in bugs(world)] == ["recurred I5"]


def typed_parquet(rows: list[dict], *, age_as_text: bool) -> bytes:
    import pyarrow as pa
    import pyarrow.parquet as pq

    cols: dict[str, list] = {}
    for name in rows[0]:
        values = [r[name] for r in rows]
        if name in ("id", "age"):
            values = [int(v) for v in values]
            values = [str(v) for v in values] if name == "age" and age_as_text else values
        if name == "balance":
            values = [float(v) for v in values]
        cols[name] = values
    sink = io.BytesIO()
    pq.write_table(pa.table(cols), sink)
    return sink.getvalue()


def test_missing_outputs_orphan_keys_and_wrong_types_are_findings(world) -> None:
    rows = [dict(r) for r in csv.DictReader(io.StringIO(masked(source_rows(world)).decode()))]

    def execute(cell) -> Execution:
        if cell.position == 0:
            return Execution(0, "", "", {})  # exit 0 and no configured table
        return Execution(
            0, "", "", {"people.parquet": typed_parquet(rows, age_as_text=cell.position == 2)}
        )

    parquet = {"target_format": "parquet"}
    blob = runlist(MASK, entry(0, **parquet), entry(1, **parquet), entry(2, **parquet))
    states = runner.run_matrix(world, blob, execute)
    assert states == {"mask-000": "fail", "mask-001": "pass", "mask-002": "fail"}
    assert sorted(b["signature"] for b in bugs(world)) == ["recurred I4", "recurred I5"]


def test_a_generated_table_that_is_missing_or_orphaned_is_a_finding(world) -> None:
    def table(rows: int, parent: int) -> bytes:
        return csv_bytes(
            ["orders_id", "label", "customers_id"], [[i, "A", parent] for i in range(rows)]
        )

    def customers() -> bytes:
        return csv_bytes(["customers_id", "label"], [[i, "A"] for i in range(200)])

    def execute(cell) -> Execution:
        if cell.position == 0:
            return Execution(0, "", "", {})
        return Execution(0, "", "", {"customers.csv": customers(), "orders.csv": table(200, 9999)})

    both = {"tables": "parent and child"}
    blob = runlist(GEN, entry(0, GEN, **both), entry(1, GEN, **both))
    assert runner.run_matrix(world, blob, execute) == {
        "generate-000": "fail",
        "generate-001": "fail",
    }
    assert sorted(b["signature"] for b in bugs(world)) == ["recurred I2", "recurred I4"]


def csv_bytes(header: list[str], rows: list[list]) -> bytes:
    buf = io.StringIO(newline="")
    out = csv.writer(buf, lineterminator="\n")
    out.writerow(header)
    out.writerows(rows)
    return buf.getvalue().encode()


def test_a_healthy_pair_in_the_default_run_folder_files_no_i3_bug(world, tmp_path) -> None:
    """The real executor, a stand-in decoy that writes a fresh `LATEST` each run: only the
    configured data outputs are compared, so identical data is no difference."""
    needle = read_needles((world.folder / "needles.txt").read_text())[0].decode()
    good_stub = stub(tmp_path, "good", retain=False, leak=False, needle=needle)
    pair = entry(0, chunked="--chunked", threads="--threads 4") | {"ignored_flag_checks": PAIR}
    states = runner.run_matrix(world, runlist(MASK, pair), through(tmp_path, good_stub))
    assert states == {"mask-000": "pass"}
    assert bugs(world) == []


def test_a_cell_key_echoed_to_stderr_is_a_finding(world, tmp_path) -> None:
    needle = read_needles((world.folder / "needles.txt").read_text())[0].decode()
    echo = stub(tmp_path, "echo", retain=False, leak=False, needle=needle, echo=True)
    states = runner.run_matrix(world, runlist(MASK, entry(0)), through(tmp_path, echo))
    assert states == {"mask-000": "fail"}
    assert [b["signature"] for b in bugs(world)] == ["recurred I7"]


# Review round 2 (Codex R2 at bfc20c7e) --------------------------------------------------------


def manifest(stamp: str, rows: int = 1) -> bytes:
    """A valid evidence manifest whose run-specific fields differ from run to run."""
    doc = {
        "schema_version": "cli-local-1", "run_timestamp": stamp, "pipeline_path": f"/w{stamp}/p",
        "pipeline_fingerprint": "f", "input_fingerprints": {}, "output_fingerprints": {},
        "row_counts": {"people": rows}, "manifest_hash": "h",
    }  # fmt: skip
    return json.dumps(doc).encode()


def only_bug(run: runner.Pass, blob: bytes, entries: dict, execute) -> list[str]:
    assert runner.run_matrix(run, blob, execute) == entries
    return sorted(b["signature"] for b in bugs(run))


def test_r2_1_the_runner_refuses_a_binary_or_snapshot_that_is_not_the_pass(world, tmp_path) -> None:
    other = tmp_path / "other"
    other.mkdir()
    (other / "decoy").write_text('#!/bin/sh\necho "decoy 9.9.9"\n')
    (other / "decoy").chmod(0o700)
    with pytest.raises(Refused):  # another release's executable
        runner.load_pass(
            "pass-1", world.folder.parent, world.findings_root, "tok-1", other / "decoy"
        )
    (world.corpus / ITEM / "people.csv").write_bytes(b"changed\n")
    with pytest.raises(Refused):  # a snapshot file replaced after init
        runner.load_pass(
            "pass-1", world.folder.parent, world.findings_root, "tok-1", bundle(tmp_path) / "decoy"
        )


def test_r2_2_the_repro_command_resolves_a_relative_cases_path(
    world, tmp_path, monkeypatch, capsys
) -> None:
    needle = read_needles((world.folder / "needles.txt").read_text())[0].decode()
    buggy = stub(tmp_path, "buggy", retain=True, leak=False, needle=needle)
    mask = entry(0, threads="--threads 1")
    assert runner.run_matrix(world, runlist(MASK, mask), through(tmp_path, buggy))
    (bug,) = bugs(world)
    record = world.findings_root / "pass-1" / f"{bug['id']}.toml"
    monkeypatch.chdir(world.folder.parent)
    args = ["--record", str(record), "--cases", "pass-1/matrix-cases"]
    assert repro.main([*args, "--bundle", str(install(tmp_path, buggy))]) == 0
    assert capsys.readouterr().out.strip() == "recurred"
    assert "pass_dir" not in next((world.folder / runner.CASES_DIR).glob("*.json")).read_text()


def test_r2_3_a_ragged_csv_row_is_an_i5_finding_and_the_next_cell_runs(world) -> None:
    rows = source_rows(world)

    def execute(cell) -> Execution:
        blob = masked(rows)
        if cell.position == 0:  # one data row with a surplus field
            head, first, rest = blob.split(b"\n", 2)
            blob = b"\n".join([head, first + b",x", rest])
        return Execution(0, "", "", {"people.csv": blob})

    blob = runlist(MASK, entry(0), entry(1))
    states = {"mask-000": "fail", "mask-001": "pass"}
    assert only_bug(world, blob, states, execute) == ["recurred I5"]


def test_r2_4_a_missing_column_or_evidence_file_is_a_finding(world) -> None:
    rows = source_rows(world)

    def execute(cell) -> Execution:
        if cell.position == 0:  # a masked table that lost a column
            return Execution(0, "", "", {"people.csv": table([{"id": r["id"]} for r in rows])})
        if cell.position == 1:  # evidence asked for and never written
            return Execution(0, "", "", {"people.csv": masked(rows)})
        return Execution(0, "", "", {"people.csv": masked(rows), "evidence.json": b"{}"})

    ev = {"evidence": "--evidence-out"}
    blob = runlist(MASK, entry(0), entry(1, **ev), entry(2, **ev))
    states = {"mask-000": "fail", "mask-001": "fail", "mask-002": "fail"}
    assert only_bug(world, blob, states, execute) == ["recurred I4", "recurred I5", "recurred I5"]


def test_r2_6_healthy_evidence_pair_files_no_i3_or_i7_bug(world) -> None:
    rows = source_rows(world)
    seen = iter("abcd")

    def execute(cell) -> Execution:
        files = {"people.csv": masked(rows), "evidence.json": manifest(next(seen))}
        return Execution(0, "", "", files)

    pair = entry(0, chunked="--chunked", threads="--threads 4", evidence="--evidence-out")
    pair["ignored_flag_checks"] = PAIR
    assert only_bug(world, runlist(MASK, pair), {"mask-000": "pass"}, execute) == []


def test_r2_7_a_cell_key_in_a_data_cell_is_an_i7_finding(world) -> None:
    rows = source_rows(world)

    def execute(cell) -> Execution:
        leaked = [{**r, "note": next(iter(cell.env.values()))} for r in masked_rows(rows)]
        return Execution(0, "", "", {"people.csv": table(leaked)})

    assert only_bug(world, runlist(MASK, entry(0)), {"mask-000": "fail"}, execute) == [
        "recurred I7"
    ]


def masked_rows(rows: list[dict]) -> list[dict]:
    return list(csv.DictReader(io.StringIO(masked(rows).decode(), newline="")))


def test_r2_8_a_second_invocation_that_stalls_again_still_saves_its_sheet(world) -> None:
    def stuck(cell) -> Execution:
        return Execution(-9, "", "", {}, timed_out=True)

    blob = runlist(MASK, entry(0), entry(1))
    assert runner.run_matrix(world, blob, stuck, limit=1) == {"mask-000": "blocked"}
    assert runner.run_matrix(world, blob, stuck, limit=2) == {
        "mask-000": "blocked",
        "mask-001": "blocked",
    }
    assert len(list((world.findings_root / "pass-1" / "events").glob("*.toml"))) == 3


def test_a_subset_cell_is_blocked_until_its_rows_are_matched(world, monkeypatch) -> None:
    real = runner.make_cell
    monkeypatch.setattr(
        runner, "make_cell", lambda *a, **k: dataclasses.replace(real(*a, **k), subset=True)
    )
    assert runner.run_matrix(world, runlist(MASK, entry(0)), good(world)) == {"mask-000": "blocked"}


def test_a_checker_that_raises_blocks_the_cell_instead_of_passing_it(world, monkeypatch) -> None:
    def broken(*a, **k):
        raise TypeError("cannot read")

    monkeypatch.setattr(checks, "judge", broken)
    assert runner.run_matrix(world, runlist(MASK, entry(0)), good(world)) == {"mask-000": "blocked"}
