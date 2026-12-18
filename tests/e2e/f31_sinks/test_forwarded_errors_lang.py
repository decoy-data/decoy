"""AC1g6 (lang): a `.decoy` refusal prints typed text only, in human and `--json` output.

A diagnostic built with plain text is a sink miss. The canary planted there must not reach
stdout, stderr or the JSON error, and the exit code stays 1.
"""

from __future__ import annotations

import json
from pathlib import Path
from unittest import mock

from typer.testing import CliRunner

from decoy.__main__ import app
from decoy.lang import LangError
from decoy.lang._errors import Diagnostic

CANARY = "DECOY_CANARY_F31_7Q4Z"
runner = CliRunner()


def _refusing_format(*_args: object, **_kwargs: object) -> str:
    raise LangError([Diagnostic("lang.syntax", CANARY)])


def test_an_untyped_diagnostic_never_reaches_the_fmt_output(tmp_path: Path) -> None:
    """Mutation: let `Diagnostic.message` keep the string it was given."""
    path = tmp_path / "p.decoy"
    path.write_text("decoy 1\n", encoding="utf-8")
    with mock.patch("decoy.lang.format_text", side_effect=_refusing_format):
        human = runner.invoke(app, ["fmt", str(path)])
        as_json = runner.invoke(app, ["fmt", str(path), "--json"])
    assert human.exit_code == as_json.exit_code == 1
    assert "error" in human.stderr
    assert json.loads(as_json.stdout)["status"] == "error"
    for result in (human, as_json):
        assert CANARY not in result.stdout + result.stderr


def test_a_program_that_ends_early_prints_withheld_wording(tmp_path: Path) -> None:
    path = tmp_path / "p.decoy"
    path.write_text("decoy 1\npipeline {", encoding="utf-8")
    result = runner.invoke(app, ["fmt", str(path)])
    assert result.exit_code == 1
    assert "unexpected <withheld>" in result.stderr
