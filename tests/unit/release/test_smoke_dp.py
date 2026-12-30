"""The release check that a private fit runs in the finished bundle, for each result.

The bundle is a stub: canned answers of the launcher and of the slot interpreter. The measuring
code runs for real once, against this environment's engine, so a renamed engine name fails here.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest
from packaging_tools import candidate as cand
from packaging_tools import smoke_dp, smoke_extras, smoke_install
from packaging_tools._verified_install import StepFailed
from typer.testing import CliRunner

from decoy.__main__ import app

ROW = "a" * 64
OTHER = "b" * 64
X86 = "linux-x86_64"
OTHERS = ("linux-aarch64", "macos-arm64")


def _done(rc: int = 0, out: str = "") -> subprocess.CompletedProcess:
    return subprocess.CompletedProcess([], rc, out, "")


def _measured(certified: object, fingerprint: object = ROW) -> subprocess.CompletedProcess:
    return _done(0, json.dumps({"fingerprint": fingerprint, "certified": certified}))


def _refusal(code: str, rc: int = 3) -> subprocess.CompletedProcess:
    return _done(rc, json.dumps({"command": "fit", "status": "error", "error": "x", "code": code}))


def _snapshot(fingerprint: object = ROW, **changed) -> dict:
    """The parts of a DP snapshot the check reads. ``changed`` replaces members of `dp`."""
    dp = {
        "schema": "dps-marginal/v3",
        "epsilon_total": 0.9,
        "delta_total": 1e-6,
        "provenance": {"fingerprint": fingerprint},
    }
    return {"columns": {"note": {"kind": "categorical"}}, "dp": {**dp, **changed}}


class Bundle(smoke_extras.ExtraChecks):
    """The installed bundle, reduced to what the step asks of it. ``snapshot`` is the fingerprint
    the fit records, or None when it writes no file."""

    def __init__(self, root: Path, target: str, fit, measured, snapshot: str | None) -> None:
        self.root, self.target = root, target
        self.fit, self.measured, self.snapshot = fit, measured, snapshot
        self.fits: list[tuple[str, ...]] = []

    def _workdir(self, name: str) -> Path:
        path = self.root / name
        path.mkdir()
        return path

    def _decoy(self, *args: str, cwd: Path) -> subprocess.CompletedProcess:
        self.fits.append(args)
        assert (cwd / args[1]).is_file()
        if self.snapshot is not None:
            text = json.dumps(_snapshot(self.snapshot))
            Path(args[args.index("-o") + 1]).write_text(text, encoding="utf-8")
        return self.fit

    def _slot_run(self, *args: str, cwd: Path) -> subprocess.CompletedProcess:
        assert args == ("-c", smoke_dp._MEASURE)
        return self.measured


def _bundle(root: Path, target: str = X86, **answers) -> Bundle:
    defaults = {"fit": _done(0, "{}"), "measured": _measured(True), "snapshot": ROW}
    return Bundle(root, target, **{**defaults, **answers})


def _code(bundle: Bundle) -> str:
    with pytest.raises(StepFailed) as caught:
        bundle.dp_fit()
    return caught.value.code


def _uncertified(root: Path) -> Bundle:
    return _bundle(
        root, fit=_refusal("dp_stack_uncertified"), measured=_measured(False), snapshot=None
    )


def test_a_certified_bundle_that_writes_a_dp_snapshot_passes(tmp_path, capsys) -> None:
    bundle = _bundle(tmp_path)
    bundle.dp_fit()
    assert f"dp_fit: certified, fingerprint {ROW}" in capsys.readouterr().err
    assert "--epsilon" in bundle.fits[0] and "--json" in bundle.fits[0]


def test_a_bundle_with_no_certified_row_fails_a_release_with_its_own_code(tmp_path, capsys) -> None:
    assert _code(_uncertified(tmp_path)) == "smoke_dp_not_certified"
    assert f"dp_fit: not certified yet, fingerprint {ROW}" in capsys.readouterr().err


@pytest.mark.parametrize("target", OTHERS)
def test_the_other_platforms_must_refuse_by_platform(tmp_path, target: str) -> None:
    refused = _refusal("dp_platform_uncertified")
    _bundle(tmp_path, target, fit=refused, measured=None, snapshot=None).dp_fit()


@pytest.mark.parametrize("target", OTHERS)
@pytest.mark.parametrize(
    ("fit", "snapshot"),
    [
        (_done(0, "{}"), ROW),
        (_refusal("dp_stack_uncertified"), None),
        (_refusal("dp_platform_uncertified", rc=1), None),
        (_refusal("dp_platform_uncertified"), ROW),
        (_done(3, "Traceback"), None),
        (_done(3, "[]"), None),
    ],
    ids=["admitted", "stack-code", "exit-1", "snapshot-written", "not-json", "not-an-object"],
)
def test_any_other_answer_there_fails(tmp_path, target: str, fit, snapshot) -> None:
    bundle = _bundle(tmp_path, target, fit=fit, measured=None, snapshot=snapshot)
    assert _code(bundle) == "smoke_dp_fit_failed"


@pytest.mark.parametrize(
    "answers",
    [
        {"fit": _refusal("dp_stack_uncertified"), "snapshot": None},
        {"fit": _done(1, "{}")},
        {"snapshot": None},
        {"snapshot": OTHER},
        {"measured": _measured(False)},
        {"measured": _measured(False), "fit": _refusal("dp_platform_uncertified")},
        {"measured": _done(1, "")},
        {"measured": _done(0, "not json")},
        {"measured": _measured("yes")},
        {"measured": _measured(True, "/home/someone")},
        {"measured": _measured(True, None)},
    ],
    ids=[
        "row-but-refused", "row-but-exit-1", "no-snapshot", "snapshot-of-another-set",
        "no-row-but-admitted", "no-row-and-platform-code", "measure-failed", "measure-not-json",
        "certified-not-a-bool", "fingerprint-is-text", "no-fingerprint",
    ],
)  # fmt: skip
def test_an_x86_bundle_whose_two_answers_disagree_fails(tmp_path, answers) -> None:
    assert _code(_bundle(tmp_path, **answers)) == "smoke_dp_fit_failed"


_ID_TOO = {"note": {"kind": "categorical"}, "id": {"kind": "categorical"}}


@pytest.mark.parametrize(
    "written",
    [
        [],
        {},
        {"dp": 1},
        {"dp": {"provenance": {"fingerprint": ROW}}},
        _snapshot(schema="distribution-snapshot/v2"),
        _snapshot(schema=3),
        _snapshot(schema="dps-marginal/"),
        _snapshot(epsilon_total=0),
        _snapshot(epsilon_total=1.5),
        _snapshot(epsilon_total="1"),
        _snapshot(epsilon_total=True),
        _snapshot(delta_total=0.1),
        _snapshot(delta_total=None),
        _snapshot(provenance=[]),
        _snapshot(fingerprint=None),
        {**_snapshot(), "columns": {}},
        {**_snapshot(), "columns": _ID_TOO},
        {**_snapshot(), "columns": {"note": {"kind": "numeric"}}},
    ],
)
def test_a_file_that_is_not_the_private_release_fails(tmp_path, written) -> None:
    text = json.dumps(written)
    bundle = _bundle(tmp_path)
    write = bundle._decoy

    def other(*args: str, cwd: Path):
        done = write(*args, cwd=cwd)
        Path(args[args.index("-o") + 1]).write_text(text, encoding="utf-8")
        return done

    bundle._decoy = other
    assert _code(bundle) == "smoke_dp_fit_failed"


def test_a_snapshot_that_is_not_utf8_fails(tmp_path) -> None:
    path = tmp_path / "s.json"
    path.write_bytes(json.dumps({**_snapshot(), "x": "?"}).encode().replace(b"?", b"\xff"))
    assert smoke_dp._snapshot_fingerprint(path) == ""


def test_both_release_modes_run_the_step_before_the_slot_is_verified() -> None:
    for steps in (cand.SMOKE_STEPS, cand.PUBLISHED_STEPS):
        assert steps.index("dp_fit") < steps.index("slot_verify")


def test_the_measuring_code_reads_the_real_engine() -> None:
    run = subprocess.run(
        [sys.executable, "-I", "-c", smoke_dp._MEASURE], capture_output=True, text=True, check=False
    )
    fingerprint, certified = smoke_dp._measure(run)
    assert len(fingerprint) == 64 and isinstance(certified, bool)


# --- the build smoke -------------------------------------------------------------------------


def _build_case(tmp_path, monkeypatch, outcome) -> tuple[list[str], list[tuple]]:
    checks: list[tuple] = []

    def check_unpacked(target, launcher, python, work):
        assert target == X86 and work.is_dir()
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    monkeypatch.setattr(smoke_dp, "check_unpacked", check_unpacked)
    notes = smoke_install._dp_case(
        tmp_path, tmp_path / "decoy", tmp_path, lambda *a: checks.append(a)
    )
    return notes, checks


def test_the_build_smoke_reports_a_missing_row_and_does_not_fail(
    tmp_path, monkeypatch, capsys
) -> None:
    result = smoke_dp.DpResult(smoke_dp.NOT_CERTIFIED, ROW)
    notes, checks = _build_case(tmp_path, monkeypatch, result)
    assert notes == ["case1.dp_fit not certified yet"] and checks == []
    assert f"[NOTE] case1.dp_fit -- not certified yet, fingerprint {ROW}" in capsys.readouterr().out


def test_the_build_smoke_passes_a_certified_bundle_and_fails_a_broken_fit(
    tmp_path, monkeypatch
) -> None:
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    certified = smoke_dp.DpResult(smoke_dp.CERTIFIED, ROW)
    notes, checks = _build_case(tmp_path / "a", monkeypatch, certified)
    assert notes == [] and checks == [("case1.dp_fit", True, f"certified, fingerprint {ROW}")]
    notes, checks = _build_case(tmp_path / "b", monkeypatch, StepFailed("smoke_dp_fit_failed"))
    assert notes == [] and checks == [("case1.dp_fit", False, "smoke_dp_fit_failed")]


# --- the command for an unpacked stage --------------------------------------------------------


@pytest.fixture
def stage(tmp_path, monkeypatch) -> Path:
    """An unpacked stage whose launcher and interpreter are scripts, on a faked x86-64 host."""
    from decoy.distribution import targets

    monkeypatch.setattr(targets, "detect_target", lambda: X86)
    root = tmp_path / "stage"
    (root / "python" / "bin").mkdir(parents=True)
    refusal = json.dumps({"code": "dp_stack_uncertified"})
    measured = json.dumps({"fingerprint": ROW, "certified": False})
    for path, body in (
        (root / "decoy", f"env > \"$HOME/../env\"\necho '{refusal}'\nexit 3\n"),
        (root / "python" / "bin" / "python3", f'[ "$1 $2" = "-I -B" ] && echo \'{measured}\'\n'),
    ):
        path.write_text("#!/bin/sh\n" + body, encoding="utf-8")
        path.chmod(0o755)
    monkeypatch.setattr(smoke_dp.tempfile, "tempdir", str(tmp_path))
    return root


def test_the_stage_command_uses_the_release_rule(stage, tmp_path, monkeypatch, capsys) -> None:
    monkeypatch.setenv("DECOY_HOME", "/elsewhere")
    monkeypatch.setenv("PYTHONPATH", "src")
    assert smoke_dp.main(["--stage", str(stage), "--target", X86]) == 1
    assert "dp_fit: FAIL smoke_dp_not_certified" in capsys.readouterr().err
    child = (tmp_path / "env").read_text(encoding="utf-8")
    assert "DECOY_HOME" not in child and "PYTHONPATH" not in child
    assert "PYTHONDONTWRITEBYTECODE=1" in child


@pytest.mark.parametrize("stream", ["1", "2"])
def test_output_that_is_not_utf8_is_a_failed_check_not_a_crash(stage, capsys, stream) -> None:
    said = json.dumps({"code": "dp_stack_uncertified"})
    broken = f"#!/bin/sh\nprintf '\\377' >&{stream}\necho '{said}'\nexit 3\n"
    (stage / "decoy").write_text(broken, encoding="utf-8")
    assert smoke_dp.main(["--stage", str(stage), "--target", X86]) == 1
    assert "dp_fit: FAIL smoke_dp_fit_failed" in capsys.readouterr().err


def test_a_launcher_that_cannot_start_is_a_failed_check(stage, capsys) -> None:
    (stage / "decoy").chmod(0o600)
    assert smoke_dp.main(["--stage", str(stage), "--target", X86]) == 1
    assert "dp_fit: FAIL smoke_dp_fit_failed" in capsys.readouterr().err


def test_the_stage_command_passes_a_certified_stage(stage, monkeypatch, capsys) -> None:
    result = smoke_dp.DpResult(smoke_dp.CERTIFIED, ROW)
    monkeypatch.setattr(smoke_dp, "check_unpacked", lambda *a: result)
    assert smoke_dp.main(["--stage", str(stage), "--target", X86]) == 0
    assert "dp_fit: pass" in capsys.readouterr().err


def test_the_stage_command_refuses_a_foreign_target_or_a_folder_with_no_bundle(
    stage, tmp_path, capsys
) -> None:
    assert smoke_dp.main(["--stage", str(stage), "--target", "macos-arm64"]) == 2
    assert smoke_dp.main(["--stage", str(tmp_path), "--target", X86]) == 2
    assert "usage:" in capsys.readouterr().err


def test_the_fit_it_runs_is_one_the_cli_accepts(tmp_path, monkeypatch) -> None:
    """The stub answers any command line, so the real CLI reads this one: it may refuse only
    the install (exit 3), never the flags."""
    bundle = _bundle(tmp_path)
    bundle.dp_fit()
    (source,) = tmp_path.rglob("input.csv")
    monkeypatch.chdir(source.parent)
    result = CliRunner().invoke(app, list(bundle.fits[0]))
    assert result.exit_code in {0, 3}, result.output
