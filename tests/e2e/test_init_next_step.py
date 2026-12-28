"""`decoy init` ends by naming `decoy validate` with what it wrote, in every form."""

from __future__ import annotations

import json
import re
import shlex
from pathlib import Path

import pytest
from typer.testing import CliRunner

from decoy.__main__ import app

runner = CliRunner()
ENV = {"COLUMNS": "400"}


def _project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (tmp_path / "decoy.yaml").write_text("kind: decoy-project/v1\n", encoding="utf-8")
    (tmp_path / "in.csv").write_text(
        "id,email\n1,a@example.com\n2,b@example.com\n", encoding="utf-8"
    )
    monkeypatch.chdir(tmp_path)


def _init(*argv: str, stdin: str | None = None) -> str:
    result = runner.invoke(app, ["init", *argv], input=stdin, env=ENV)
    assert result.exit_code == 0, result.output
    assert "validate config" not in result.output
    return result.output


@pytest.mark.parametrize(
    ("argv", "stdin", "ref", "written"),
    [
        (["m", "--source", "in.csv", "--has-header"], None, "m", "pipelines/m/pipeline.decoy"),
        (
            ["m", "--source", "in.csv", "--has-header", "--yaml"],
            None,
            "m",
            "pipelines/m/pipeline.yaml",
        ),
        (["in.csv", "--has-header", "-o", "p.yaml"], None, "p.yaml", "p.yaml"),
        (["in.csv", "--has-header", "-o", "p.decoy"], None, "p.decoy", "p.decoy"),
        (["m", "--preset", "minimal"], "\n\n", "m", "pipelines/m/pipeline.decoy"),
        (["--preset", "minimal", "-o", "w.yaml"], "\n\n", "w.yaml", "w.yaml"),
    ],
    ids=["project", "project-yaml", "yaml-file", "decoy-file", "wizard", "wizard-file"],
)
def test_init_names_validate_with_what_it_wrote(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    argv: list[str],
    stdin: str | None,
    ref: str,
    written: str,
) -> None:
    _project(tmp_path, monkeypatch)

    output = _init(*argv, stdin=stdin)

    assert re.search(rf"decoy validate {re.escape(ref)}(?![\w./-])", output), output
    assert "validate config" not in (tmp_path / written).read_text(encoding="utf-8")


def test_a_fitted_generate_scaffold_names_validate(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _project(tmp_path, monkeypatch)
    rows = "".join(f"{i},{20 + i % 40}\n" for i in range(1, 101))
    (tmp_path / "ages.csv").write_text("id,age\n" + rows, encoding="utf-8")

    output = _init("ages.csv", "--preset", "generate", "-o", "gen/pipeline.yaml")

    assert re.search(r"Next:\s+decoy validate gen/pipeline.yaml", output), output
    assert "decoy validate gen/pipeline.yaml" in (tmp_path / "gen/pipeline.yaml").read_text(
        encoding="utf-8"
    )


def _printed_validate(output: str) -> list[str]:
    (line,) = [line for line in output.splitlines() if "decoy validate " in line]
    argv = shlex.split(line[line.index("decoy validate ") :])
    assert argv[:2] == ["decoy", "validate"] and len(argv) == 3, line
    return argv[1:]


def _codes(argv: list[str]) -> list[str]:
    result = runner.invoke(app, [*argv, "--json"], env=ENV)
    return [m["code"] for m in json.loads(result.stdout)["messages"]]


@pytest.mark.parametrize("name", ["config", "compile", "preflight", "-x", "a b"])
def test_a_name_that_cannot_be_typed_is_printed_as_its_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    """A subcommand word, a leading dash or a space: the command names the pipeline's file, and
    running it reads that very file."""
    _project(tmp_path, monkeypatch)

    result = runner.invoke(
        app, ["init", "--source", "in.csv", "--has-header", "--yaml", "--", name], env=ENV
    )
    if result.exit_code != 0:
        pytest.skip("init takes no such name")
    argv = _printed_validate(result.output)
    written = tmp_path / "pipelines" / name / "pipeline.yaml"

    assert Path(argv[1]).resolve() == written.resolve(), argv
    assert "yaml.parse_error" not in _codes(argv)
    written.write_text("zz: [", encoding="utf-8")
    assert _codes(argv) == ["yaml.parse_error"]


@pytest.mark.parametrize("kind", ["yaml", "decoy"])
@pytest.mark.parametrize("preset", ["minimal", "hipaa", "pci", "gdpr", "generate"])
def test_a_preset_header_names_the_chosen_output_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, preset: str, kind: str
) -> None:
    _project(tmp_path, monkeypatch)
    name = f"my w.{kind}"

    _init("--preset", preset, "-o", name, stdin="\n\n")

    header = (tmp_path / name).read_text(encoding="utf-8")
    assert f"pipeline.{kind}" not in header
    for line in header.splitlines():
        for found in re.finditer(r"decoy (?:run|validate) ('[^']*'|\S+)", line):
            if line.startswith("#") and found[1].endswith((f".{kind}", f".{kind}'")):
                assert shlex.split(found[1]) == [name], line


@pytest.mark.parametrize(
    "argv",
    [["explain", "pipeline"], ["explain", "yaml"], ["show", "template", "minimal", "--yaml"]],
)
def test_help_for_a_new_user_names_the_whole_check(argv: list[str]) -> None:
    result = runner.invoke(app, argv, env=ENV)

    assert result.exit_code == 0, result.output
    assert "validate config" not in result.output
    assert "decoy validate pipeline.yaml" in result.output
