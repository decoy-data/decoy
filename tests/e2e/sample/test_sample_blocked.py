"""A post-scan block removes the sample folder and exits 4 (SAMPLE SC3: AT-C6b).

Three routes block a run: the engine raises `PostScanBlockedError`, `--check-output-enforce` has
failed checks, and an applicable report is missing (requested by `post_scan.integrity`, or
implied by a relationship). Every case runs in both delivery modes: `strict` (the folder lock) and
`in_place` (a host without the lock, forced here), and in human and `--json` output.
"""

from __future__ import annotations

import json
from pathlib import Path
from unittest import mock

import pandas as pd
import pytest
import yaml

from decoy.cli.io import DeliverySink
from decoy.cli.run import _deliver
from tests.csv_sources import file_source
from tests.e2e.integrity._fixtures import blocked_error
from tests.e2e.sample._support import home_env, project, run, scratch_dirs, snapshot


@pytest.fixture(autouse=True)
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    home_env(monkeypatch, tmp_path / "home")
    return tmp_path / "home"


@pytest.fixture(autouse=True, params=["strict", "in_place"])
def mode(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> str:
    """Both delivery modes. `in_place` is a host with no folder lock, as Windows is."""
    if request.param == "in_place":
        monkeypatch.setattr("decoy._private_file.advisory_lock_available", lambda: False)
    return request.param


@pytest.fixture(params=[["--json"], []], ids=["json", "human"])
def output(request: pytest.FixtureRequest) -> list[str]:
    return request.param


def _post_scan(yml: Path) -> None:
    cfg = yaml.safe_load(yml.read_text(encoding="utf-8"))
    cfg["post_scan"] = {"integrity": True}
    yml.write_text(yaml.safe_dump(cfg), encoding="utf-8")


def _withhold(*_args, **_kwargs) -> bool:
    return True


def _body(res) -> dict:
    return json.loads(res.output[res.output.index("{") :])


def _no_report():
    """The engine runs and returns no post-scan report, as if it had skipped the suite."""
    import decoy_engine

    real = decoy_engine.run_pipeline

    def run_without_report(*args, **kwargs):
        result = real(*args, **kwargs)
        result.quality_metrics.pop("post_scan_integrity", None)
        return result

    return mock.patch("decoy_engine.run_pipeline", run_without_report)


def _clean(res, root: Path, tmp_path: Path, before) -> None:
    assert res.exit_code == 4, res.output[-800:]
    assert scratch_dirs(root) == []
    assert snapshot(root, tmp_path / "elsewhere", skip=root / ".decoy" / "scratch") == before
    assert "sample-" not in res.output  # no path of the removed folder is named
    assert "scratch" not in res.output
    for cell in ("example.com", "parents_out", "children_out"):
        assert cell not in res.output, cell  # no planted cell or table output location


def _prepared(tmp_path: Path, *, integrity: bool = False):
    from tests.e2e.sample._support import init_library

    root, yml = project(tmp_path)
    if integrity:
        _post_scan(yml)
    init_library(root)
    before = snapshot(root, tmp_path / "elsewhere", skip=root / ".decoy" / "scratch")
    return root, yml, before


def test_an_engine_block_exits_4_and_names_no_path(tmp_path: Path, output: list[str]) -> None:
    root, yml, before = _prepared(tmp_path, integrity=True)

    with (
        mock.patch("decoy_engine.run_pipeline", side_effect=blocked_error()),
        mock.patch("decoy.cli.io._integrity_report._write") as direct,
        mock.patch.object(DeliverySink, "publish_blocked_report") as side,
    ):
        res = run(yml, "--sample", "5", *output)

    _clean(res, root, tmp_path, before)
    assert direct.call_count == 0 and side.call_count == 0  # no direct or side publication
    assert not list(root.rglob("*.post-scan.json"))
    if output:
        assert _body(res)["post_scan"]["report"] is None
    else:
        assert "was not written" not in res.output


def test_a_missing_report_exits_4(tmp_path: Path, output: list[str]) -> None:
    root, yml, before = _prepared(tmp_path, integrity=True)

    with _no_report():
        res = run(yml, "--sample", "5", *output)

    _clean(res, root, tmp_path, before)


def test_a_missing_report_of_a_relationship_only_config_exits_4(
    tmp_path: Path, output: list[str]
) -> None:
    """`post_scan.integrity` is unset, but the config declares a relationship, so the gate
    applies and a run that produced no report is blocked."""
    root, yml, before = _prepared(tmp_path)

    with _no_report():
        res = run(yml, "--sample", "5", *output)

    _clean(res, root, tmp_path, before)


def test_failed_enforced_checks_exit_4(tmp_path: Path, output: list[str]) -> None:
    root, yml, before = _prepared(tmp_path)

    with mock.patch.object(_deliver, "_enforced", _withhold):
        res = run(yml, "--sample", "5", "--check-output-enforce", *output)

    _clean(res, root, tmp_path, before)


def test_a_withheld_sample_shows_every_column_warning_alike(tmp_path: Path) -> None:
    """The CLI's own warning about a column goes the way of the engine's: both stay in the output."""
    root, yml = project(tmp_path)
    parents, children = pd.read_csv(root / "parents.csv"), pd.read_csv(root / "children.csv")
    parents.to_parquet(root / "parents.parquet", index=False)
    children.assign(visit="2024-03-01", mrn="").to_csv(root / "children.csv", index=False)
    cfg = yaml.safe_load(yml.read_text(encoding="utf-8"))
    del cfg["relationships"]
    cfg["sources"]["parents"] = file_source(root / "parents.parquet", "parquet")
    shift = {"min_days": -30, "max_days": 30, "date_format": "%Y-%m-%d", "group_by": "mrn"}
    cfg["tables"][1]["columns"] += [
        {"name": "mrn", "strategy": "passthrough"},
        {"name": "visit", "strategy": "date_shift", "namespace": "d", "provider_config": shift},
    ]
    yml.write_text(yaml.safe_dump(cfg), encoding="utf-8")

    with mock.patch.object(_deliver, "_enforced", _withhold):
        res = run(yml, "--sample", "5", "--check-output-enforce", "--json")

    assert res.exit_code == 4, res.output[-800:]
    assert scratch_dirs(root) == []
    shown = {w["code"]: (w["table"], w["column"]) for w in _body(res)["warnings"]}
    assert shown["date_shift_group_value_empty"] == ("children", "visit")
    assert shown["namespace_key_types_differ"] == ("parents", "id")


def test_a_late_report_failure_exits_3_and_keeps_no_folder(
    tmp_path: Path, output: list[str]
) -> None:
    root, yml = project(tmp_path)
    _post_scan(yml)

    # The strict route stages the report in `_deliver`; the in-place tail writes it in `_flow`.
    with (
        mock.patch("decoy.cli.run._deliver.write_run_report", return_value="disk says no") as a,
        mock.patch("decoy.cli.run._flow.write_run_report", return_value="disk says no") as b,
    ):
        res = run(yml, "--sample", "5", *output)

    assert res.exit_code == 3, res.output[-600:]
    assert a.call_count + b.call_count >= 1  # the write was attempted, after the table output
    assert scratch_dirs(root) == []


@pytest.mark.parametrize("route", ["enforced", "missing"])
def test_a_blocked_run_never_calls_the_report_writer(tmp_path: Path, route: str) -> None:
    root, yml = project(tmp_path)
    _post_scan(yml)
    flags = ["--check-output-enforce"] if route == "enforced" else []
    name = "_enforced" if route == "enforced" else "_gate_withholds"

    with (
        mock.patch.object(_deliver, name, _withhold),
        mock.patch("decoy.cli.run._flow.write_run_report", return_value="disk says no") as late,
        mock.patch("decoy.cli.run._deliver.write_run_report", return_value="no") as staged,
    ):
        res = run(yml, "--sample", "5", *flags, "--json")

    assert res.exit_code == 4, res.output[-600:]
    assert late.call_count == 0 and staged.call_count == 0
    assert scratch_dirs(root) == []


CANARY = "CANARY42"


def _planted(*, drop_report: bool):
    """The engine runs for real, then its quality metrics carry a source-value prefix in every
    place a renderer might copy (the shape of a `truncate` column whose short value fails a check
    while another input supplies the prefix)."""
    import decoy_engine

    real = decoy_engine.run_pipeline

    def run_planted(*args, **kwargs):
        result = real(*args, **kwargs)
        metrics = result.quality_metrics
        metrics["failed_checks"] = [{"code": "unmasked_value", "message": f"{CANARY}-long"}]
        metrics["quality_summary"] = {"sampled_values": [CANARY], "note": CANARY}
        metrics["execution_plan"] = {"note": CANARY}
        metrics["fidelity_reports"] = [{"note": CANARY}]
        if drop_report:
            metrics.pop("post_scan_integrity", None)
        return result

    return mock.patch("decoy_engine.run_pipeline", run_planted)


@pytest.mark.parametrize("route", ["engine", "enforced", "missing"])
def test_a_blocked_sample_prints_no_source_value(
    tmp_path: Path, output: list[str], route: str
) -> None:
    """The blocked run's whole output (stdout and stderr, JSON or human) carries a fixed set of
    value-free fields: no quality summary, check message or other report payload."""
    root, yml, _before = _prepared(tmp_path, integrity=route == "engine")
    flags = ["--check-output-enforce"] if route != "engine" else []

    if route == "engine":
        patch = mock.patch(
            "decoy_engine.run_pipeline", side_effect=blocked_error(leak=f"{CANARY}-long")
        )
    else:
        patch = _planted(drop_report=route == "missing")
    with patch:
        res = run(yml, "--sample", "5", *flags, *output)

    assert res.exit_code == 4, res.output[-600:]
    assert CANARY not in res.output
    assert scratch_dirs(root) == []
    if output and route != "engine":
        assert _body(res)["report"] == {
            "failed_checks": [{"code": "unmasked_value"}],
            "check_output_enforce": True,
        }
