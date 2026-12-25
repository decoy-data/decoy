"""AT-D1: the command registry and its one error boundary."""

from __future__ import annotations

import subprocess
import sys
import types
from pathlib import Path

import pytest
from packaging_tools.verified_install import StepFailed
from tests.unit.release._rel_loader import load_rel
from tests.unit.release._stage_fixture import ROOT

SENTINEL = "SENTINEL-do-not-print"
SCRIPT = ROOT / "scripts" / "release" / "release_pipeline.py"
COMMANDS = ROOT / "scripts" / "release" / "rel_commands"


@pytest.fixture
def pipeline():
    return load_rel("release_pipeline")


def _plant(monkeypatch, pipeline, tmp_path: Path, run, add_arguments=lambda parser: None) -> None:
    """Make `boom` the only command, with `run` as its body."""
    (tmp_path / "boom_now.py").write_text("", encoding="utf-8")
    module = types.ModuleType("rel_commands.boom_now")
    module.add_arguments = add_arguments  # type: ignore[attr-defined]
    module.run = run  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "rel_commands.boom_now", module)
    monkeypatch.setattr(pipeline, "COMMANDS_DIR", tmp_path)


def _raising(error: BaseException):
    def run(args: object) -> int:
        raise error

    return run


@pytest.mark.parametrize(
    "argv",
    [[], ["nope"], ["boom_now"], ["--help-me"], [SENTINEL]],
    ids=["none", "unknown", "underscore-form", "option", "value"],
)
def test_an_unknown_command_is_usage(monkeypatch, pipeline, tmp_path, capsys, argv) -> None:
    _plant(monkeypatch, pipeline, tmp_path, lambda args: 0)
    assert pipeline.main(argv) == 2
    out, err = capsys.readouterr()
    assert "boom-now" in err and SENTINEL not in out + err


def test_a_command_is_its_file_name(monkeypatch, pipeline, tmp_path) -> None:
    _plant(monkeypatch, pipeline, tmp_path, lambda args: 0)
    assert pipeline.main(["boom-now"]) == 0


def test_a_bad_option_is_usage_and_is_not_echoed(monkeypatch, pipeline, tmp_path, capsys) -> None:
    _plant(monkeypatch, pipeline, tmp_path, lambda args: 0)
    assert pipeline.main(["boom-now", "--token", SENTINEL]) == 2
    out, err = capsys.readouterr()
    assert "usage" in err and SENTINEL not in out + err


@pytest.mark.parametrize(
    ("error", "line"),
    [
        (RuntimeError(SENTINEL), "release_pipeline: release_tool_failed (RuntimeError)"),
        (ValueError(SENTINEL), "release_pipeline: release_tool_failed (ValueError)"),
        (StepFailed(SENTINEL), "release_pipeline: release_tool_failed (StepFailed)"),
        (SystemExit(SENTINEL), "release_pipeline: release_tool_failed (SystemExit)"),
        (StepFailed("release_off_main"), "release_pipeline: release_off_main"),
        (ValueError("candidate_schema"), "release_pipeline: candidate_schema"),
        (RuntimeError("candidate_schema"), "release_pipeline: release_tool_failed (RuntimeError)"),
    ],
    ids=["runtime", "value", "unregistered", "exit", "code", "value-code", "other-type"],
)
def test_a_failure_prints_a_code_and_a_type_only(
    monkeypatch, pipeline, tmp_path, capsys, error, line
) -> None:
    _plant(monkeypatch, pipeline, tmp_path, _raising(error))
    assert pipeline.main(["boom-now"]) == 1
    out, err = capsys.readouterr()
    assert err.splitlines() == [line] and out == ""


def test_an_import_failure_is_inside_the_boundary(monkeypatch, pipeline, tmp_path, capsys) -> None:
    (tmp_path / "no_such_module.py").write_text("", encoding="utf-8")
    monkeypatch.setattr(pipeline, "COMMANDS_DIR", tmp_path)
    assert pipeline.main(["no-such-module"]) == 1
    assert capsys.readouterr().err.splitlines() == [
        "release_pipeline: release_tool_failed (ModuleNotFoundError)"
    ]


def test_every_command_file_has_both_functions(pipeline) -> None:
    import importlib

    stems = sorted(p.stem for p in COMMANDS.glob("*.py") if p.stem != "__init__")
    assert "preflight" in stems
    for stem in stems:
        module = importlib.import_module(f"rel_commands.{stem}")
        assert callable(module.add_arguments) and callable(module.run), stem


def test_the_script_runs_and_imports_no_command_and_no_signer_for_usage() -> None:
    probe = (
        "import runpy, sys\n"
        f"sys.path.insert(0, {str(SCRIPT.parent)!r})\n"
        "import release_pipeline\n"
        "assert release_pipeline.main(['nope']) == 2\n"
        "bad = [m for m in sys.modules if m.startswith('rel_commands.')"
        " or m in ('_rel_key', '_rel_signset', 'packaging_tools.sign_release')]\n"
        "sys.exit('\\n'.join(bad) if bad else 0)\n"
    )
    done = subprocess.run([sys.executable, "-c", probe], capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    ran = subprocess.run([sys.executable, str(SCRIPT), "nope"], capture_output=True, text=True)
    assert ran.returncode == 2 and "preflight" in ran.stderr
