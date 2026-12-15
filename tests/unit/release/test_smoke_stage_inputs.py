"""The smoke builds through `_rel_inputs.stage` and names any input that is missing."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest
from packaging_tools import smoke_stage
from tests.unit.release._stage_fixture import load_rel_inputs, make_interpreter_archive


@pytest.fixture
def inputs():
    rel = load_rel_inputs()
    return rel, rel.read_inputs()


def _python(tmp_path: Path, version: str = "Python 3.12.16") -> Path:
    return make_interpreter_archive(tmp_path, tmp_path / "ctl", version=version)


def _wheels(tmp_path: Path, inputs_) -> Path:
    wheels = tmp_path / "wheels"
    wheels.mkdir()
    (wheels / inputs_.ner_model.asset).write_bytes(b"x")
    return wheels


@pytest.fixture(autouse=True)
def _tools(monkeypatch):
    monkeypatch.setattr(shutil, "which", lambda name: f"/usr/bin/{name}")


def test_a_complete_set_of_inputs_reports_nothing_missing(tmp_path, inputs):
    _, spec = inputs
    python = _python(tmp_path, f"Python {spec.python}")
    assert smoke_stage.missing_stage_input(spec, python, _wheels(tmp_path, spec)) is None


def test_a_missing_archive_is_named(tmp_path, inputs):
    _, spec = inputs
    missing = smoke_stage.missing_stage_input(
        spec, tmp_path / "none.tar.gz", _wheels(tmp_path, spec)
    )
    assert missing is not None and "--python-archive" in missing and spec.python in missing


def test_a_missing_model_wheel_is_named(tmp_path, inputs):
    _, spec = inputs
    python = _python(tmp_path, f"Python {spec.python}")
    wheels = _wheels(tmp_path, spec)
    (wheels / spec.ner_model.asset).unlink()
    missing = smoke_stage.missing_stage_input(spec, python, wheels)
    assert missing is not None and spec.ner_model.asset in missing


def test_missing_bash_or_uv_is_named(tmp_path, inputs, monkeypatch):
    _, spec = inputs
    monkeypatch.setattr(shutil, "which", lambda name: None)
    missing = smoke_stage.missing_stage_input(
        spec, _python(tmp_path, f"Python {spec.python}"), _wheels(tmp_path, spec)
    )
    assert missing is not None and "uv" in missing


def test_the_build_exits_with_the_missing_input_named_and_writes_nothing(tmp_path, inputs, capsys):
    _, spec = inputs
    python = tmp_path / "none.tar.gz"
    code = smoke_stage.main(
        [
            *("--version", "0.1.0", "--target", "linux-x86_64"),
            *("--python-archive", str(python), "--wheels", str(_wheels(tmp_path, spec))),
            *("--out", str(tmp_path / "out")),
        ]
    )
    assert code == 2
    err = capsys.readouterr().err
    assert "missing" in err and spec.python in err
    assert not (tmp_path / "out").exists()
