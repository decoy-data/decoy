"""A post-scan block removes the sample folder and exits 4 (SAMPLE SC3: AT-C6b).

Three routes block a run: the engine raises `PostScanBlockedError`, `--post-validate-enforce` has
failed checks, and a requested report is missing. A sample's folder goes through the one strict
sink since DELIV C2b, so these cases run in the strict mode; the in-place tail in `_flow` keeps
its own discard (see the late-failure case) for hosts without the folder lock.
"""

from __future__ import annotations

import json
from pathlib import Path
from unittest import mock

import pytest
import yaml

from decoy.cli.run import _deliver
from tests.e2e.integrity._fixtures import blocked_error
from tests.e2e.sample._support import home_env, project, run, scratch_dirs, snapshot


@pytest.fixture(autouse=True)
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    home_env(monkeypatch, tmp_path / "home")
    return tmp_path / "home"


def _post_scan(yml: Path) -> None:
    cfg = yaml.safe_load(yml.read_text(encoding="utf-8"))
    cfg["post_scan"] = {"integrity": True}
    yml.write_text(yaml.safe_dump(cfg), encoding="utf-8")


def _withhold(*_args, **_kwargs) -> bool:
    return True


def _body(res) -> dict:
    return json.loads(res.output[res.output.index("{") :])


def _clean(res, root: Path, tmp_path: Path, before) -> None:
    assert res.exit_code == 4, res.output[-800:]
    assert scratch_dirs(root) == []
    assert snapshot(root, tmp_path / "elsewhere", skip=root / ".decoy" / "scratch") == before
    assert "sample-" not in res.output  # no path of the removed folder is named
    assert "example.com" not in res.output


def test_an_engine_block_exits_4_and_names_no_path(tmp_path: Path) -> None:
    root, yml = project(tmp_path)
    _post_scan(yml)
    from tests.e2e.sample._support import init_library

    init_library(root)
    before = snapshot(root, tmp_path / "elsewhere", skip=root / ".decoy" / "scratch")

    with mock.patch("decoy_engine.run_pipeline", side_effect=blocked_error()):
        res = run(yml, "--sample", "5", "--json")

    _clean(res, root, tmp_path, before)
    assert _body(res)["post_scan"]["report"] is None


def test_a_missing_report_exits_4(tmp_path: Path) -> None:
    root, yml = project(tmp_path)
    from tests.e2e.sample._support import init_library

    init_library(root)
    before = snapshot(root, tmp_path / "elsewhere", skip=root / ".decoy" / "scratch")

    with mock.patch.object(_deliver, "_gate_withholds", _withhold):
        res = run(yml, "--sample", "5", "--json")

    _clean(res, root, tmp_path, before)


def test_failed_enforced_checks_exit_4(tmp_path: Path) -> None:
    root, yml = project(tmp_path)
    from tests.e2e.sample._support import init_library

    init_library(root)
    before = snapshot(root, tmp_path / "elsewhere", skip=root / ".decoy" / "scratch")

    with mock.patch.object(_deliver, "_enforced", _withhold):
        res = run(yml, "--sample", "5", "--post-validate-enforce", "--json")

    _clean(res, root, tmp_path, before)


def test_a_late_report_failure_exits_3_and_keeps_no_folder(tmp_path: Path) -> None:
    root, yml = project(tmp_path)
    _post_scan(yml)

    with mock.patch("decoy.cli.run._deliver.write_run_report", return_value="disk says no"):
        res = run(yml, "--sample", "5", "--json")

    assert res.exit_code == 3, res.output[-600:]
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


def test_an_engine_block_prints_no_report_line_or_warning(tmp_path: Path) -> None:
    root, yml = project(tmp_path)
    _post_scan(yml)

    with mock.patch("decoy_engine.run_pipeline", side_effect=blocked_error()):
        res = run(yml, "--sample", "5")

    assert res.exit_code == 4, res.output[-600:]
    assert "was not written" not in res.output  # nothing tried to publish a report
    assert scratch_dirs(root) == []
    assert not list(root.rglob("*.post-scan.json"))
