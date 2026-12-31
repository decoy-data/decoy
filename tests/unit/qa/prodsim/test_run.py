"""Prod-sim, driven through its command line with a stub venv whose Python is a stub `decoy`."""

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
from scripts.qa.prodsim import _isolation, _judge, _watch, run
from tests.unit.qa.prodsim._stub import (
    RUN_ID,
    SOURCE_VALUE,
    both,
    failed,
    failed_jobs,
    left_in,
    make_venv,
    record_pair,
    refused,
    results,
    start,
    state_of,
    write_table,
)
from tests.unit.qa.test_synthea_subset import bundle_bytes, small_rows, use_tier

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


def shared(**plan: object) -> list[dict[str, Any]]:
    """Two jobs in one project. The rows share a pipeline, so they share its plan."""
    row = {"project": "together", "pipeline": "p1.yaml", "plan": plan}
    return [row, row]


def test_jobs_that_share_a_project_pass_when_each_keeps_to_its_own_run(node: Path) -> None:
    assert start(node, *shared(), {}) == 0
    assert [job["project"] for job in results(node)["jobs"]] == ["together", "together", "job-3"]


def test_two_jobs_that_write_one_run_folder_fail(node: Path) -> None:
    assert start(node, *shared(run_id=RUN_ID, invocation="abcdef01-2"), {}) == 1
    found = failed_jobs(node)
    assert both("run-id") <= found["job-1"] and both("run-id") <= found["job-2"]
    assert found["job-3"] == set()


def test_a_run_folder_of_another_pipeline_fails(node: Path) -> None:
    (node / "out").mkdir()
    job = _judge.load_jobs(write_table(node, {}))[0]
    for name, own in (("p1", True), ("p2", False)):
        stated = {"output_dir": str(node / "out" / name / RUN_ID)}
        assert (_judge._run_folder(job, stated, node) is not None) is own


def test_a_run_folder_with_the_id_of_another_run_fails(node: Path) -> None:
    # As when two jobs report each other's folder: every id is used once, by the wrong job.
    assert start(node, {"plan": {"run_id": RUN_ID}}, {}) == 1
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
    folder = _verdict(node / "together/project", "20260101T000000000000Z-aaaaaaaa").folder
    assert folder is not None
    (folder / "patients.csv").write_text("x")
    (folder.parent / "2-not-delivered").mkdir()
    (folder.parent / "LATEST").write_text(folder.name)
    (folder.parent / "current").symlink_to(folder.name)
    envelopes = [{"result": {"invocation_id": ident}} for ident in ("aaaaaaaa", "bbbbbbbb")]
    kept = _judge.Verdict({}, (), envelopes[0], folder, {"patients.csv": b"x"})
    lost = _judge.Verdict({}, ("exit",), envelopes[1], None, {})
    records = [*record_pair("aaaaaaaa"), record_pair("bbbbbbbb")[1]]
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
    # A record that is missing or cannot be read was not searched for source values either.
    unread = plan in (
        {"records": ["evidence"]},
        {"library": "torn.json"},
        {"recorded_as": "another-run"},
    )
    words = both(word) | ({"output-i1-text", "output-i1-text-burst"} if unread else set())
    assert failed_jobs(node) == {"job-1": words, "job-2": set()}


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
    assert "uses_scratch" in refused(node, start(node, row), capsys)


@pytest.mark.parametrize("row", [{"tier": "l"}, {"pipeline": "p2.yaml"}])
def test_jobs_of_one_project_must_share_a_tier_and_a_pipeline(
    node: Path, row: dict[str, Any], capsys: pytest.CaptureFixture[str]
) -> None:
    one, two = shared()
    assert "share a tier" in refused(node, start(node, one, {**two, **row}), capsys)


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


def test_a_number_is_a_count_unless_the_document_holds_it_as_text() -> None:
    assert state_of("stdout", json.dumps({"rows": 2138}), "2138") == "kept"
    assert state_of("stdout", json.dumps({"zip": "2138"}), "2138") == "source-value"


def test_a_number_in_a_plain_line_is_not_taken_for_a_count() -> None:
    assert state_of("stdout", "patient ZIP: 02138\n", "02138") == "source-value"


def test_a_json_line_in_a_mixed_log_is_decoded() -> None:
    log = "started\n" + json.dumps({"first": "Zo\u00eb"}) + "\n"
    assert state_of("stderr", log, "Zo\u00eb") == "source-value"
    assert state_of("stderr", log, "Zelda") == "kept"


@pytest.mark.parametrize("value", ["Zo\u00eb-Quux-1", "Zebulon-Quux-7781"])
def test_a_json_escape_does_not_hide_a_source_value(node: Path, value: str) -> None:
    (node / "tier/patients.csv").write_text(f"FIRST\n{value}\n", encoding="utf-8")
    assert start(node, {"plan": {"note": f"first\n{value}"}}) == 1
    assert set(failed(node)) == both("captures")


def test_a_tier_with_no_source_value_is_refused(
    node: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (node / "tier/patients.csv").write_text("FIRST other\n")
    assert "source value" in refused(node, start(node, {}), capsys)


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


def test_another_host_is_refused(
    node: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(run.socket, "gethostname", lambda: "elsewhere")
    assert run.NODE in refused(node, start(node, {}), capsys)


def test_a_host_without_cgroup_v2_is_refused(
    node: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(run, "CGROUP_V2", node / "absent")
    assert "cgroup" in refused(node, start(node, {}), capsys)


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
    assert word in refused(node, start(node, {}, venv=make_venv(node, **change)), capsys)


def test_a_missing_venv_is_refused(node: Path, capsys: pytest.CaptureFixture[str]) -> None:
    refused(node, start(node, {}, venv=node / "absent"), capsys)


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
    assert word in refused(node, start(node, {}, row), capsys)


def test_an_empty_job_table_is_refused(node: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert "rows" in refused(node, start(node), capsys)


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
