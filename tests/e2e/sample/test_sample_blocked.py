"""A post-scan block removes the sample folder and exits 4 (SAMPLE SC3: AT-C6b).

Three routes block a run: the engine raises `PostScanBlockedError`, `--post-validate-enforce` has
failed checks, and an applicable report is missing (requested by `post_scan.integrity`, or
implied by a relationship). Every case runs in both delivery modes: `strict` (the folder lock) and
`in_place` (a host without the lock, forced here), and in human and `--json` output.
"""

from __future__ import annotations

import json
from pathlib import Path
from unittest import mock

import pytest
import yaml

from decoy.cli.io import DeliverySink
from decoy.cli.run import _deliver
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
        res = run(yml, "--sample", "5", "--post-validate-enforce", *output)

    _clean(res, root, tmp_path, before)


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
    flags = ["--post-validate-enforce"] if route == "enforced" else []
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
