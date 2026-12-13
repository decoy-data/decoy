"""A file or folder the command line names that is not there is an input error (exit 1).

The command line itself is well formed, so Click's own `exists=True` (exit 2, the usage code)
is wrong for it. Every such option and argument goes through `decoy.cli.io.existing_file` or
`existing_folder`. Each case below makes every other path real, so only the named one is missing.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from typer.testing import CliRunner

from decoy.__main__ import app
from decoy.cli.exit_codes import EXIT_INPUT

runner = CliRunner()

# (id, argv with OK for a real file and MISSING for the one that is absent)
CASES = [
    ("unmask-masked", ["unmask", "OK", "MISSING"]),
    ("unmask-vault", ["unmask", "OK", "OK", "--vault", "MISSING"]),
    ("validate-compile-profile", ["validate", "compile", "OK", "--profile", "MISSING"]),
    ("detokenize-tokenized", ["detokenize", "OK", "MISSING", "--vault", "OK"]),
    ("report-vault", ["report", "vault", "MISSING", "--config", "OK"]),
    ("fit-source", ["fit", "MISSING"]),
    ("fidelity-source", ["report", "fidelity", "MISSING", "OK"]),
    ("fidelity-output", ["report", "fidelity", "OK", "MISSING"]),
    ("fidelity-policy", ["report", "fidelity", "OK", "OK", "--policy", "MISSING"]),
    ("integrity-masked", ["report", "integrity", "MISSING", "--source", "OK"]),
    ("integrity-source", ["report", "integrity", "OK", "--source", "MISSING"]),
]


def _argv(template: list[str], ok: Path, missing: Path) -> list[str]:
    return [str(ok) if t == "OK" else str(missing) if t == "MISSING" else t for t in template]


@pytest.fixture
def real(tmp_path: Path) -> tuple[Path, Path]:
    ok = tmp_path / "real.yaml"
    ok.write_text("version: 2\n", encoding="utf-8")
    return ok, tmp_path / "gone.csv"


@pytest.mark.parametrize("template", [c[1] for c in CASES], ids=[c[0] for c in CASES])
def test_a_missing_file_exits_input_not_usage(template: list[str], real: tuple[Path, Path]) -> None:
    ok, missing = real
    result = runner.invoke(app, _argv(template, ok, missing))
    assert result.exit_code == EXIT_INPUT, result.output
    assert "does not exist" in result.output
    assert "Usage:" not in result.output


def test_a_missing_folder_exits_input(tmp_path: Path) -> None:
    result = runner.invoke(app, ["project", "list", str(tmp_path / "nowhere")])
    assert result.exit_code == EXIT_INPUT, result.output
    assert "Directory" in result.output and "does not exist" in result.output


def test_a_file_where_a_folder_is_expected_exits_input(tmp_path: Path) -> None:
    afile = tmp_path / "f.txt"
    afile.write_text("x", encoding="utf-8")
    result = runner.invoke(app, ["project", "list", str(afile)])
    assert result.exit_code == EXIT_INPUT, result.output
    assert "is not a directory" in result.output


def test_a_folder_where_a_file_is_expected_exits_input(real: tuple[Path, Path]) -> None:
    ok, _ = real
    result = runner.invoke(app, ["fit", str(ok.parent)])
    assert result.exit_code == EXIT_INPUT, result.output
    assert "is a directory" in result.output
