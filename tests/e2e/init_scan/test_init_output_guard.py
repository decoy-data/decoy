"""INIT-SCAN-SCAFFOLD C3a: every `decoy init` write passes the one output guard.

An output that resolves onto an input (`init.output_is_input`) or is a symlink
(`init.output_symlink`) is refused before any byte is written, for every output file, with or
without `--yes`, and with no inputs at all. A pipeline name is never an input.
"""

from __future__ import annotations

import os
from pathlib import Path
from unittest import mock

import pytest
from typer.testing import CliRunner

from decoy.__main__ import app

runner = CliRunner()
posix = pytest.mark.skipif(os.name != "posix", reason="symlinks")


def _init(*args: str, input: str | None = None):
    return runner.invoke(app, ["init", *args], input=input)


@pytest.fixture
def workdir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.chdir(tmp_path)
    (tmp_path / "people.csv").write_text(
        "id,v\n" + "\n".join(f"{i},{i}.5" for i in range(40)) + "\n"
    )
    return tmp_path


def test_a_preset_layout_file_is_not_overwritten(workdir: Path) -> None:
    (workdir / "schema.yaml").write_text("columns: []\n")
    result = _init(
        "people.csv", "--format", "fixed-width", "--layout", "schema.yaml", "--preset", "minimal",
        "--yes", "-o", "schema.yaml",
    )  # fmt: skip
    assert result.exit_code == 1 and "init.output_is_input" in result.stderr
    assert (workdir / "schema.yaml").read_text() == "columns: []\n"


def test_the_wizard_refuses_an_input_typed_at_its_prompt(workdir: Path) -> None:
    (workdir / "x.csv").write_text("a,b\n1,2\n")
    result = _init("--preset", "minimal", "-o", "x.csv", "--yes", input="x.csv\n\n")
    assert result.exit_code == 1 and "init.output_is_input" in result.stderr
    assert (workdir / "x.csv").read_text() == "a,b\n1,2\n"


def test_generate_refuses_a_second_input_that_is_the_snapshot(workdir: Path) -> None:
    (workdir / "people.snapshot.json").write_text("{}")
    with mock.patch("decoy.cli.gen._scaffold.fit_exact_snapshot") as fit:
        result = _init(
            "people.csv", "people.snapshot.json", "--preset", "generate", "--yes", "-o",
            "pipeline.yaml",
        )  # fmt: skip
    assert result.exit_code == 1 and "init.output_is_input" in result.stderr
    fit.assert_not_called()
    assert (workdir / "people.snapshot.json").read_text() == "{}"
    assert not (workdir / "pipeline.yaml").exists()


@posix
@pytest.mark.parametrize("flags", [["--yes"], []])
@pytest.mark.parametrize("dangling", [False, True])
def test_a_preset_without_a_source_refuses_a_symlinked_output(
    workdir: Path, flags: list[str], dangling: bool
) -> None:
    target = workdir / "real.yaml"
    if not dangling:
        target.write_text("keep")
    (workdir / "current.yaml").symlink_to(target)
    result = _init("--preset", "minimal", *flags, "--json", "-o", "current.yaml")
    assert result.exit_code == 1 and "init.output_symlink" in result.output
    assert (not target.exists()) if dangling else target.read_text() == "keep"


@posix
def test_generate_refuses_a_symlinked_snapshot(workdir: Path) -> None:
    real = workdir / "elsewhere.json"
    real.write_text("keep")
    (workdir / "people.snapshot.json").symlink_to(real)
    result = _init("people.csv", "--preset", "generate", "--yes", "-o", "pipeline.yaml")
    assert result.exit_code == 1 and "init.output_symlink" in result.stderr
    assert real.read_text() == "keep"
    assert not (workdir / "pipeline.yaml").exists()


def test_a_pipeline_name_is_not_an_input(workdir: Path) -> None:
    result = _init(
        "pipeline", "--source", "people.csv", "--preset", "minimal", "--json", "-o", "pipeline"
    )
    assert result.exit_code == 0, result.output
    assert (workdir / "pipeline").is_file()
