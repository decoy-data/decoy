"""AT-28, review rounds 2 and 3: the output gate, the key scan, the pass identity and the replay
binary of the matrix runner. The helpers and the `world` fixture are in `test_runner.py`."""

from __future__ import annotations

import csv
import dataclasses
import io
import json
import os

import pytest
from scripts.qa import repro
from scripts.qa.matrix import cases, cells, checks, runner
from scripts.qa.matrix.checks import Execution
from scripts.qa.sweep import read_needles
from scripts.qa.textio import Refused
from tests.unit.qa.test_runner import (
    GEN,
    ITEM,
    MASK,
    PAIR,
    bugs,
    bundle,
    entry,
    good,
    install,
    masked,
    runlist,
    source_rows,
    stub,
    table,
    through,
)
from tests.unit.qa.test_runner import world as _world

world = _world  # the fixture, shared with `test_runner.py`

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


# Review round 3 (Codex R3 at 609b1f4e) --------------------------------------------------------


def test_r3_1_a_direct_replay_runs_the_verified_binary_not_the_first_decoy_on_path(
    world, tmp_path, monkeypatch, capsys
) -> None:
    needle = read_needles((world.folder / "needles.txt").read_text())[0].decode()
    buggy = stub(tmp_path, "buggy", retain=True, leak=False, needle=needle)
    fixed = stub(tmp_path, "fixed", retain=False, leak=False, needle=needle)
    runner.run_matrix(
        world, runlist(MASK, entry(0, threads="--threads 1")), through(tmp_path, buggy)
    )
    (bug,) = bugs(world)
    other = tmp_path / "other"
    other.mkdir()
    monkeypatch.setenv("PATH", f"{install(tmp_path, buggy)}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv(runner.CASES_ENV, str(world.folder / runner.CASES_DIR))
    monkeypatch.setenv(runner.BUNDLE_ENV, str(install(other, fixed)))
    monkeypatch.delenv(cases.SHIM_ENV, raising=False)
    assert runner.main(["--replay", bug["coordinate"]]) == 0
    assert capsys.readouterr().out == "not recurred\n"


def test_r3_2_a_vault_or_out_dir_delivery_that_is_not_where_it_belongs_is_a_finding(world) -> None:
    rows = source_rows(world)

    def execute(cell) -> Execution:
        out = {"people.csv": masked(rows)}
        if cell.position == 2:
            out = {"out/people.csv": masked(rows)}  # delivered where --out-dir says
        if cell.position == 3:
            out = {"out/people.csv": masked(rows), "vault.bin": b"v"}
        return Execution(0, "", "", out)

    blob = runlist(
        MASK,
        entry(0, vault="--vault"),  # no vault written
        entry(1, output="--out-dir"),  # the table is at the work root, not in out/
        entry(2, output="--out-dir"),
        entry(3, output="--out-dir", vault="--vault"),
    )
    states = {"mask-000": "fail", "mask-001": "fail", "mask-002": "pass", "mask-003": "pass"}
    assert runner.run_matrix(world, blob, execute) == states
    assert sorted(b["signature"] for b in bugs(world)) == ["recurred I4", "recurred I4"]


def test_r3_3_a_duplicate_or_unexpected_csv_header_name_is_an_i5_finding(world) -> None:
    def execute(cell) -> Execution:
        header = ["customers_id", "label", "label" if cell.position == 0 else "extra"]
        rows = [[i, "A", "A"] for i in range(200)]
        return Execution(0, "", "", {"customers.csv": csv_of(header, rows)})

    states = runner.run_matrix(world, runlist(GEN, entry(0, GEN), entry(1, GEN)), execute)
    assert states == {"generate-000": "fail", "generate-001": "fail"}
    assert sorted(b["signature"] for b in bugs(world)) == ["recurred I5"] * 2


def csv_of(header: list[str], rows: list[list]) -> bytes:
    buf = io.StringIO(newline="")
    out = csv.writer(buf, lineterminator="\n")
    out.writerow(header)
    out.writerows(rows)
    return buf.getvalue().encode()


def test_r3_4_a_pass_secret_in_a_generated_cell_is_an_i7_finding(world) -> None:
    run = dataclasses.replace(world, secrets=(b"pass-secret-0042",))

    def execute(cell) -> Execution:
        rows = [[i, "pass-secret-0042" if i == 3 else "A"] for i in range(200)]
        return Execution(0, "", "", {"customers.csv": csv_of(["customers_id", "label"], rows)})

    assert runner.run_matrix(run, runlist(GEN, entry(0, GEN)), execute) == {"generate-000": "fail"}
    assert [b["signature"] for b in bugs(run)] == ["recurred I7"]


def test_r3_4_a_binary_cell_is_scanned_as_the_bytes_it_holds() -> None:
    key = bytes([1, 2, 3, 250, 251, 252, 253, 254])
    leaked = checks._secret_scan(Execution(0, "", "", {}), {"t": [{"c": key}]}, [key])
    assert [(v.invariant, v.kind) for v in leaked] == [("I7", "key")]
    assert checks._secret_scan(Execution(0, "", "", {}), {"t": [{"c": b"other"}]}, [key]) == []


def test_r3_4_a_planted_marker_in_a_passthrough_column_is_not_a_pass_secret() -> None:
    needles = [b"qamark0042", b"real-pass-secret"]
    assert runner.secrets_of(needles) == (b"real-pass-secret",)


# Review round 4 (Codex R4 at b8d126dd) --------------------------------------------------------

RUN = "out/pipeline/20260101T000000000000Z-0a0b0c0d"


def test_r4_1_a_work_root_copy_does_not_stand_in_for_the_documented_run_folder(
    world, tmp_path
) -> None:
    work = tmp_path / "work"
    (work / RUN).mkdir(parents=True)  # the documented folder, left empty
    (work / cells.PIPELINE).write_text("{}")
    rows = source_rows(world)
    (work / "people.csv").write_bytes(masked(rows))  # a valid copy in the wrong place
    cell = runner.make_cell(world, "mask", entry(0), "0" * 64)
    files, extra, run, _ = runner._collect(work, cell)
    assert (files, run) == ({}, RUN)
    ex = Execution(0, "", "", files, extra=extra, run=run)
    source = checks.read_source(cell, world.corpus)
    found = checks.judge(cell, ex, world.needles, world.refusal, source=source)
    kinds = {(v.invariant, v.kind) for v in found}
    assert {("I4", "missing-output"), ("I4", "misplaced-output")} <= kinds


def test_r4_1_two_run_folders_or_none_leave_the_tables_missing(world, tmp_path) -> None:
    cell = runner.make_cell(world, "mask", entry(0), "0" * 64)
    work, empty = tmp_path / "work", tmp_path / "empty"
    for folder in (work, empty):
        folder.mkdir()
        (folder / cells.PIPELINE).write_text("{}")
    for name in ("20260101T000000000000Z-0a0b0c0d", "20260101T000000000000Z-1a1b1c1d"):
        (work / "out/pipeline" / name).mkdir(parents=True)
        (work / "out/pipeline" / name / "people.csv").write_bytes(b"x\n")
    assert runner._collect(work, cell)[2] == cells.NO_RUN
    assert runner._collect(empty, cell)[2] == cells.NO_RUN
    other = tmp_path / "other"  # a run folder under another pipeline name is not this cell's
    other.mkdir()
    (other / "out/other/20260101T000000000000Z-0a0b0c0d").mkdir(parents=True)
    (other / "out/other/20260101T000000000000Z-0a0b0c0d/people.csv").write_bytes(b"x\n")
    (other / cells.PIPELINE).write_text("{}")
    files, extra, run, _ = runner._collect(other, cell)
    assert (files, run) == ({}, cells.NO_RUN) and list(extra) == [
        "out/other/20260101T000000000000Z-0a0b0c0d/people.csv"
    ]


def test_r4_2_a_delivered_parquet_is_scanned_next_to_an_empty_same_name_file(
    world, tmp_path
) -> None:
    import pyarrow as pa
    import pyarrow.parquet as pq

    work = tmp_path / "work"
    (work / RUN).mkdir(parents=True)
    (work / cells.PIPELINE).write_text("{}")
    delivered = pa.table({"id": [1]}).replace_schema_metadata({b"note": b"pass-secret-0042"})
    pq.write_table(delivered, work / RUN / "people.parquet")
    (work / "people.parquet").write_bytes(b"")  # same name, empty, elsewhere
    cell = runner.make_cell(world, "mask", entry(0, target_format="parquet"), "0" * 64)
    files, extra, run, _ = runner._collect(work, cell)
    assert set(files) == {f"{RUN}/people.parquet"} and "people.parquet" in extra
    ex = Execution(0, "", "", files, extra=extra, run=run)
    assert checks._secret_scan(ex, {}, [b"pass-secret-0042"])


# Review round 6 (Codex R6 at 5a21398a) --------------------------------------------------------


@pytest.mark.parametrize("sibling", ["out/other/20260101T000000000000Z-0a0b0c0d", "out/other"])
def test_r6_an_empty_or_pipeline_only_sibling_under_out_is_misplaced_output(
    world, tmp_path, sibling
) -> None:
    work = tmp_path / "work"
    (work / RUN).mkdir(parents=True)
    (work / cells.PIPELINE).write_text("{}")
    cell = runner.make_cell(world, "mask", entry(0), "0" * 64)
    (work / RUN / "people.csv").write_bytes(masked(source_rows(world)))
    files, extra, run, stray = runner._collect(work, cell)
    assert stray == ()  # the documented layout alone is clean, with the CLI's own files
    (work / "out/pipeline/PIPELINE").write_text("pipeline.yaml\n")
    (work / "out/pipeline/LATEST").write_text(RUN.rsplit("/", 1)[1])
    assert runner._collect(work, cell)[3] == ()
    (work / sibling).mkdir(parents=True, exist_ok=True)
    if sibling == "out/other":
        (work / sibling / "PIPELINE").write_text("pipeline.yaml\n")
    files, extra, run, stray = runner._collect(work, cell)
    assert stray and all(s.startswith("out/other") for s in stray)
    ex = Execution(0, "", "", files, extra=extra, run=run, stray=stray)
    source = checks.read_source(cell, world.corpus)
    found = checks.judge(cell, ex, world.needles, world.refusal, source=source)
    assert ("I4", "misplaced-output") in {(v.invariant, v.kind) for v in found}


# Review round 7 (Codex R7 at eb88af83) --------------------------------------------------------


def test_r7_1_the_layout_inventory_covers_a_real_one_table_run(world, tmp_path) -> None:
    import subprocess
    import sys

    cell = runner.make_cell(world, "generate", entry(0, GEN), "0" * 64)
    work = tmp_path / "work"
    work.mkdir()
    (work / cells.PIPELINE).write_text(cell.config_text())
    env = {**os.environ, "HOME": str(work), "DECOY_HOME": str(work / "home")}
    done = subprocess.run(
        [sys.executable, "-m", "decoy", *cell.argv, "--no-native"],
        cwd=work, env=env, capture_output=True, check=False,
    )  # fmt: skip
    assert done.returncode == 0, done.stderr[-300:]
    files, _, run, stray = runner._collect(work, cell)
    assert stray == () and run != cells.NO_RUN and f"{run}/customers.csv" in files


def test_r7_2_a_preview_that_leaves_a_stray_folder_is_still_an_i4(world) -> None:
    cell = runner.make_cell(world, "generate", entry(0, GEN, rows="--rows 100"), "0" * 64)
    ex = Execution(0, "preview rows\n", "", {}, stray=("out/other",))
    found = checks.judge(cell, ex, world.needles, world.refusal)
    assert ("I4", "misplaced-output") in {(v.invariant, v.kind) for v in found}


def test_r7_3_a_key_in_a_time_txt_inside_the_run_folder_is_found(world, tmp_path) -> None:
    work = tmp_path / "work"
    (work / RUN).mkdir(parents=True)
    (work / cells.PIPELINE).write_text("{}")
    (work / RUN / "time.txt").write_bytes(b"leak pass-secret-0042")
    cell = runner.make_cell(world, "mask", entry(0), "0" * 64)
    files, extra, run, _ = runner._collect(work, cell)
    assert f"{RUN}/time.txt" in extra
    ex = Execution(0, "", "", files, extra=extra, run=run)
    assert checks._secret_scan(ex, {}, [b"pass-secret-0042"])
