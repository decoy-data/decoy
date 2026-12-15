"""AT-8 (calibration part) of PERF-GUIDE S3c: `calibrate.py`, and the SUBSET-MASK reference rules.

The cases run the installed dev CLI on the 1k SUBSET-MASK pipeline. 1k is not a campaign size, so
each test adds it to the scenario for the test only. The host class check is replaced by a pass,
because a CI node is not a benchmark box.
"""

from __future__ import annotations

import dataclasses
import json
import sys
from pathlib import Path

import pytest
from scripts.bench import _attempt as at
from scripts.bench import _guard, _limits, calibrate
from scripts.bench import fixtures as fx
from scripts.bench import run as bench_run
from scripts.bench import scenarios as sc

ROWS = sc.SUBSET_1K_ROWS
LAUNCHER = f"{sys.executable} -m decoy"


@pytest.fixture(scope="module")
def fixture_dir(tmp_path_factory) -> Path:
    return fx.write_fixture(tmp_path_factory.mktemp("fx"), ("customers", "orders"), ROWS)


@pytest.fixture(scope="module")
def fixture_root(fixture_dir) -> Path:
    return fixture_dir.parent


@pytest.fixture(autouse=True)
def one_k_cell(monkeypatch):
    monkeypatch.setitem(
        sc.SCENARIOS,
        "SUBSET-MASK",
        dataclasses.replace(sc.SCENARIOS["SUBSET-MASK"], sizes=("1k",)),
    )
    # The bench itself keeps the product's default (native on, so a missing companion fails the
    # run loudly). CI has no companion, so these real-CLI runs switch it off.
    real_arguments = at.run_arguments
    monkeypatch.setattr(
        at, "run_arguments", lambda sid, pipeline: [*real_arguments(sid, pipeline), "--no-native"]
    )
    monkeypatch.setattr(_limits, "check_host", lambda machine, facts: [])
    monkeypatch.setattr(_limits, "class_check", lambda *a, **k: ({}, lambda resources: []))


def _argv(tmp_path, fixture_root, **over) -> list[str]:
    args = {
        "--decoy": LAUNCHER,
        "--size": "1k",
        "--class": "Small",
        "--campaign": "c1",
        "--host": "h1",
        "--records": str(tmp_path / "records"),
        "--fixtures": str(fixture_root),
    }
    args.update(over)
    return [part for pair in args.items() for part in pair]


def _record(tmp_path) -> Path:
    return (
        tmp_path
        / "records"
        / "c1"
        / "calibration"
        / "SUBSET-MASK"
        / "1k"
        / "h1"
        / "calibration.json"
    )


def _files(tmp_path) -> list[Path]:
    root = tmp_path / "records"
    return [p for p in root.rglob("*") if p.is_file()] if root.exists() else []


def test_calibration_writes_the_frozen_digest_and_no_timing(tmp_path, fixture_root):
    assert calibrate.main(_argv(tmp_path, fixture_root)) == 0
    doc = json.loads(_record(tmp_path).read_text())
    assert doc["digest"] == sc.SUBSET_1K_DIGEST
    assert (doc["schema"], doc["size"], doc["rows"], doc["provisional"]) == (1, "1k", ROWS, True)
    assert doc["cli_version"] and doc["engine_version"] and doc["commit"]
    assert not any("wall" in k or "rss" in k or "mem" in k for k in doc)
    assert _files(tmp_path) == [_record(tmp_path)]  # nothing else, in particular no cell folder
    assert not any(tmp_path.glob("records/c1/SUBSET-MASK"))


def test_a_second_calibration_for_the_same_key_is_refused_before_any_run(
    tmp_path, fixture_root, monkeypatch
):
    assert calibrate.main(_argv(tmp_path, fixture_root)) == 0
    first = _record(tmp_path).read_text()

    def boom(*args, **kwargs):
        raise AssertionError("a run started")

    monkeypatch.setattr(at, "run_invocation", boom)
    monkeypatch.setattr(at, "validate_pipeline", boom)
    assert calibrate.main(_argv(tmp_path, fixture_root)) == 2
    assert _record(tmp_path).read_text() == first


def test_a_failed_pair_set_writes_nothing(tmp_path, fixture_root, monkeypatch, capsys):
    monkeypatch.setitem(_guard.CHECKS, "pair_set", lambda session: False)
    assert calibrate.main(_argv(tmp_path, fixture_root)) == 1
    assert _files(tmp_path) == []
    assert "guard failed: pair_set" in capsys.readouterr().err


def test_a_failed_calibration_can_be_repeated(tmp_path, fixture_root, monkeypatch):
    with monkeypatch.context() as patch:
        patch.setitem(_guard.CHECKS, "pair_set", lambda session: False)
        assert calibrate.main(_argv(tmp_path, fixture_root)) == 1
    assert calibrate.main(_argv(tmp_path, fixture_root)) == 0


def test_calibration_leaves_no_scratch(tmp_path, fixture_root, monkeypatch):
    made = []
    real = calibrate.tempfile.mkdtemp

    def record(*args, **kwargs):
        made.append(real(*args, **kwargs))
        return made[-1]

    monkeypatch.setattr(calibrate.tempfile, "mkdtemp", record)
    assert calibrate.main(_argv(tmp_path, fixture_root)) == 0
    assert made and not Path(made[0]).exists()


def test_calibration_uses_the_shared_setup(tmp_path, fixture_root, monkeypatch):
    calls = []
    real = at.prepared_attempt
    monkeypatch.setattr(at, "prepared_attempt", lambda *a, **k: calls.append(1) or real(*a, **k))
    assert calibrate.main(_argv(tmp_path, fixture_root)) == 0
    assert calls == [1]


def test_an_unknown_size_is_a_usage_error(tmp_path, fixture_root):
    with pytest.raises(SystemExit) as stop:
        calibrate.main(_argv(tmp_path, fixture_root, **{"--size": "5M"}))
    assert stop.value.code == 2


# --- run.py and the reference ------------------------------------------------------------------


def _run_argv(tmp_path, fixture_root, *extra) -> list[str]:
    return [
        "--provisional", "--decoy", LAUNCHER, "--cell", "SUBSET-MASK/1k", "--class", "Small",
        "--campaign", "c1", "--host", "h1", "--records", str(tmp_path / "records"),
        "--fixtures", str(fixture_root), *extra,
    ]  # fmt: skip


def test_a_subset_cell_without_a_reference_exits_2_and_creates_no_started_json(
    tmp_path, fixture_root
):
    with pytest.raises(SystemExit) as stop:
        bench_run.main(_run_argv(tmp_path, fixture_root))
    assert stop.value.code == 2
    assert not list((tmp_path / "records").rglob("started.json"))


def test_a_reference_must_be_64_lowercase_hex(tmp_path, fixture_root):
    for bad in ("abc", "A" * 64, "g" * 64):
        with pytest.raises(SystemExit) as stop:
            bench_run.main(_run_argv(tmp_path, fixture_root, "--subset-reference", bad))
        assert stop.value.code == 2


def test_another_scenario_needs_no_reference(tmp_path, fixture_root):
    parser = bench_run.build_parser()
    args = parser.parse_args(
        ["--provisional", "--decoy", "x", "--cell", "MASK/1M", "--class", "Small"]
    )
    bench_run._check_mode_arguments(parser, args)  # does not exit


def _attempt(tmp_path, fixture_dir, reference, *, timed_runs=0):
    key = {"campaign": "c1", "scenario": "SUBSET-MASK", "size": "1k", "cls": "Small", "host": "h1"}
    return at.run_attempt(
        tmp_path / "records",
        key,
        fixture_dir=fixture_dir,
        scratch=tmp_path / "scratch",
        launcher=LAUNCHER.split(),
        commit="deadbeef",
        provisional=True,
        rows=ROWS,
        check=_guard.make_check("SUBSET-MASK", subset_reference=reference),
        timed_runs=timed_runs,
    )


def test_a_wrong_reference_ends_not_measured_at_the_warmup_and_records_no_reference(
    tmp_path, fixture_dir
):
    doc = _attempt(tmp_path, fixture_dir, "0" * 64, timed_runs=2)
    assert (doc["state"], doc["reason"]) == ("not_measured", "guard failed: subset_rows")
    assert [i["kind"] for i in doc["invocations"]] == ["warmup"]
    assert not list((tmp_path / "records").rglob("calibration*"))


def test_the_matching_reference_qualifies_the_warmup(tmp_path, fixture_dir):
    doc = _attempt(tmp_path, fixture_dir, sc.SUBSET_1K_DIGEST, timed_runs=1)
    assert doc["state"] == "ok"
    assert {i["facts"]["subset_digest"] for i in doc["invocations"]} == {sc.SUBSET_1K_DIGEST}
