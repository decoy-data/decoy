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


def test_a_layout_file_is_not_overwritten(workdir: Path) -> None:
    (workdir / "schema.yaml").write_text("columns: []\n")
    result = _init(
        "people.csv", "--format", "fixed-width", "--layout", "schema.yaml", "--yes", "-o",
        "schema.yaml",
    )  # fmt: skip
    assert result.exit_code == 1 and "init.output_is_input" in result.stderr
    assert (workdir / "schema.yaml").read_text() == "columns: []\n"


def test_the_wizard_refuses_an_input_typed_at_its_prompt(workdir: Path) -> None:
    (workdir / "x.yaml").write_text("a,b\n1,2\n")
    result = _init("--preset", "minimal", "-o", "x.yaml", "--yes", input="x.yaml\n\n")
    assert result.exit_code == 1 and "init.output_is_input" in result.stderr
    assert (workdir / "x.yaml").read_text() == "a,b\n1,2\n"


def test_generate_refuses_a_second_input_that_is_the_snapshot(workdir: Path) -> None:
    (workdir / "people.snapshot.json").write_text("{}")
    with mock.patch("decoy.cli.gen._scaffold.fit_exact_snapshot") as fit:
        result = _init(
            "people.csv", "people.snapshot.json", "--preset", "generate", "--has-header", "--yes", "-o",
            "pipeline.yaml",
        )  # fmt: skip
    assert result.exit_code == 2 and "usage.init_generate_one_file" in result.stderr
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
    result = _init(
        "people.csv", "--preset", "generate", "--has-header", "--yes", "-o", "pipeline.yaml"
    )
    assert result.exit_code == 1 and "init.output_symlink" in result.stderr
    assert real.read_text() == "keep"
    assert not (workdir / "pipeline.yaml").exists()


def test_a_pipeline_name_is_not_an_input(workdir: Path) -> None:
    result = _init(
        "pipeline", "--source", "people.csv", "--preset", "minimal", "--json", "-o", "pipeline.yaml"
    )
    assert result.exit_code == 0, result.output
    assert (workdir / "pipeline.yaml").is_file()


def test_the_wizard_default_input_is_not_a_valid_output_name(workdir: Path) -> None:
    """The template's default input is a `.csv`. Since C5b a `-o` name must end in a pipeline
    suffix, so naming that file as the output is refused by kind before anything is asked."""
    (workdir / "data").mkdir()
    csv = workdir / "data" / "input.csv"
    csv.write_text("a,b\n1,2\n")
    result = _init("--preset", "minimal", "--yes", "-o", "data/input.csv", input="\n\n")
    assert result.exit_code == 1 and "init.output_kind" in result.stderr
    assert csv.read_text() == "a,b\n1,2\n"


def test_the_wizard_does_not_replace_a_file_made_after_the_confirmation(workdir: Path) -> None:
    from decoy.cli import init as init_module

    real_prepare = init_module.prepare

    def prepare_then_race(state, destination):  # type: ignore[no-untyped-def]
        real_prepare(state, destination)
        (workdir / "pipeline.yaml").write_text("theirs\n")

    with mock.patch("decoy.cli.init.prepare", prepare_then_race):
        result = _init("--preset", "minimal", "-o", "pipeline.yaml", input="\n\n")
    assert result.exit_code == 1 and "init.output_exists" in result.stderr
    assert (workdir / "pipeline.yaml").read_text() == "theirs\n"


@pytest.mark.parametrize("late", ["pipeline.yaml", "people.snapshot.json"])
def test_generate_does_not_replace_a_file_made_during_the_fit(workdir: Path, late: str) -> None:
    from decoy.cli.gen import _scaffold

    real_fit = _scaffold.fit_exact_snapshot

    def fit_then_race(*args, **kwargs):  # type: ignore[no-untyped-def]
        fitted = real_fit(*args, **kwargs)
        (workdir / late).write_text("theirs\n")
        return fitted

    with mock.patch("decoy.cli.gen._scaffold.fit_exact_snapshot", fit_then_race):
        result = _init("people.csv", "--preset", "generate", "--has-header", "-o", "pipeline.yaml")
    assert result.exit_code == 1
    assert (workdir / late).read_text() == "theirs\n"


def test_a_credential_url_typed_at_the_wizard_prompt_is_refused(workdir: Path) -> None:
    url = "https://user:SECRET@host.example/x.csv"
    result = _init("--preset", "minimal", "-o", "pipeline.yaml", input=f"{url}\n\n")
    assert result.exit_code == 1 and "init.remote_source" in result.stderr
    # The runner echoes the typed input once into stdout; nothing else may carry it.
    assert "SECRET" not in result.stderr
    assert result.stdout.count("SECRET") <= 1
    assert not (workdir / "pipeline.yaml").exists()


def test_generate_refuses_a_file_that_appears_while_a_prompt_is_open(workdir: Path) -> None:
    """The prompt names only the snapshot; a config made meanwhile is never replaced."""
    snapshot = workdir / "people.snapshot.json"
    snapshot.write_text("{}")

    def confirm_then_race(*args, **kwargs):  # type: ignore[no-untyped-def]
        (workdir / "pipeline.yaml").write_text("theirs\n")
        return True

    with mock.patch("typer.confirm", confirm_then_race):
        result = _init("people.csv", "--preset", "generate", "--has-header", "-o", "pipeline.yaml")
    assert result.exit_code == 1, result.output
    assert (workdir / "pipeline.yaml").read_text() == "theirs\n"
    assert snapshot.read_text() == "{}"  # the pair publishes as one unit, so it is kept too


def test_the_wizard_does_not_replace_a_file_made_right_after_the_confirmation(
    workdir: Path,
) -> None:
    from decoy.cli import init as init_module

    name = (
        "confirm_overwrites" if hasattr(init_module, "confirm_overwrites") else "_confirm_overwrite"
    )
    real = getattr(init_module, name)

    def confirm_then_race(*args, **kwargs):  # type: ignore[no-untyped-def]
        result = real(*args, **kwargs)
        (workdir / "pipeline.yaml").write_text("theirs\n")
        return result

    with mock.patch.object(init_module, name, confirm_then_race):
        result = _init("--preset", "minimal", "-o", "pipeline.yaml", input="\n\n")
    assert result.exit_code == 1 and "init.output_exists" in result.stderr
    assert (workdir / "pipeline.yaml").read_text() == "theirs\n"


@pytest.mark.parametrize("mode", ["--quiet", "--json"])
def test_a_noninteractive_preset_refuses_its_default_input_name_as_the_output(
    workdir: Path, mode: str
) -> None:
    (workdir / "data").mkdir()
    csv = workdir / "data" / "input.csv"
    csv.write_text("a,b\n1,2\n")
    result = _init("--preset", "minimal", "--yes", mode, "-o", "data/input.csv")
    assert result.exit_code == 1 and "init.output_kind" in result.output
    assert csv.read_text() == "a,b\n1,2\n"
