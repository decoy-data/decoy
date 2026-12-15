"""Golden output of the `fmt` and `convert` refusals (F31 AC1h S2, P1).

Full stdout and stderr, human and `--json`, with the plain-text switch set and unset. The strings
were taken from the code before `Problem` carried checked objects, and must not change with it.
"""

from __future__ import annotations

from pathlib import Path
from unittest import mock

import pytest
import yaml
from typer.testing import CliRunner

from decoy.__main__ import app
from decoy._safe_messages import STRICT_PLAIN_TEXT
from decoy.lang import LangError
from decoy.lang._codes import SYNTAX_UNEXPECTED
from decoy.lang._errors import fail
from tests.csv_sources import csv_source

runner = CliRunner()

_EXPECTED = (
    "expected one of: `baseline`, `delivery`, `expect`, `generate`, `let`, `mask`, `namespace`, "
    "`options`, `quarantine`, `scan`, `secret`, `seed`, `settings`, `subset`, `unconfigured`, `}`"
)
_SYNTAX = "line 2, column 10: unexpected <withheld>"
_NOT_CONVERTIBLE = "sources.extra: this entry is for a table that is not declared"

LANG_HUMAN = f"error: [lang.syntax] {_SYNTAX}\n  hint: {_EXPECTED}\n"
LANG_JSON = (
    '{"command": "%s", "status": "error", "error": "' + _SYNTAX + '", "code": "lang.syntax", '
    '"hint": "'
    + _EXPECTED
    + '", "problems": [{"code": "lang.syntax", "message": "'
    + _SYNTAX
    + '", "hint": "'
    + _EXPECTED
    + '"}]}\n'
)
TWO_HUMAN = "error: [lang.syntax] unexpected seed\nerror: [lang.syntax] unexpected pipeline\n"
TWO_JSON = (
    '{"command": "fmt", "status": "error", "error": "unexpected seed", "code": "lang.syntax", '
    '"problems": [{"code": "lang.syntax", "message": "unexpected seed"}, '
    '{"code": "lang.syntax", "message": "unexpected pipeline"}]}\n'
)
YAML_HUMAN = f"error: [lang.not_convertible] {_NOT_CONVERTIBLE}\n"
YAML_JSON = (
    '{"command": "convert", "status": "error", "error": "' + _NOT_CONVERTIBLE + '", '
    '"code": "lang.not_convertible", "problems": [{"code": "lang.not_convertible", '
    '"message": "' + _NOT_CONVERTIBLE + '"}]}\n'
)


@pytest.fixture(params=["strict", "production"])
def switch(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> str:
    """Run each case with the plain-text switch set and unset."""
    if request.param == "strict":
        monkeypatch.setenv(STRICT_PLAIN_TEXT, "1")
    else:
        monkeypatch.delenv(STRICT_PLAIN_TEXT, raising=False)
    return str(request.param)


def _bad_program(tmp_path: Path) -> Path:
    path = tmp_path / "p.decoy"
    path.write_text("decoy 1\npipeline {", encoding="utf-8")
    return path


def _unconvertible_yaml(tmp_path: Path, extra_path: str = "e.parquet") -> Path:
    src = tmp_path / "in.csv"
    src.write_text("email\na@example.invalid\n", encoding="utf-8")
    cfg = {
        "version": 2,
        "global_settings": {"seed": 42},
        "sources": {
            "people": csv_source(src),
            "extra": {"type": "file", "format": "parquet", "path": extra_path},
        },
        "tables": [
            {
                "name": "people",
                "columns": [
                    {
                        "name": "email",
                        "strategy": "faker",
                        "provider": "person_email",
                        "deterministic": True,
                        "namespace": "ns",
                    }
                ],
            }
        ],
        "targets": {"people": {"type": "file", "format": "csv", "path": str(tmp_path / "o.csv")}},
    }
    path = tmp_path / "pipeline.yaml"
    path.write_text(yaml.dump(cfg), encoding="utf-8")
    return path


def _two_problems(*_args: object, **_kwargs: object) -> str:
    first = fail(SYNTAX_UNEXPECTED, found="seed").diagnostics[0]
    second = fail(SYNTAX_UNEXPECTED, found="pipeline").diagnostics[0]
    raise LangError([first, second])


def test_fmt_of_a_program_with_a_compile_error(switch: str, tmp_path: Path) -> None:
    path = _bad_program(tmp_path)
    human = runner.invoke(app, ["fmt", str(path)])
    as_json = runner.invoke(app, ["fmt", str(path), "--json"])
    assert (human.exit_code, human.stdout, human.stderr) == (1, "", LANG_HUMAN)
    assert (as_json.exit_code, as_json.stdout, as_json.stderr) == (1, LANG_JSON % "fmt", "")


def test_convert_of_a_program_with_a_compile_error(switch: str, tmp_path: Path) -> None:
    path = _bad_program(tmp_path)
    out = str(tmp_path / "o.yaml")
    human = runner.invoke(app, ["convert", str(path), "-o", out])
    as_json = runner.invoke(app, ["convert", str(path), "-o", out, "--json"])
    assert (human.exit_code, human.stdout, human.stderr) == (1, "", LANG_HUMAN)
    assert (as_json.exit_code, as_json.stdout, as_json.stderr) == (1, LANG_JSON % "convert", "")


def test_convert_of_a_yaml_that_cannot_be_written(switch: str, tmp_path: Path) -> None:
    path = _unconvertible_yaml(tmp_path)
    out = str(tmp_path / "o.decoy")
    human = runner.invoke(app, ["convert", str(path), "-o", out])
    as_json = runner.invoke(app, ["convert", str(path), "-o", out, "--json"])
    assert (human.exit_code, human.stdout, human.stderr) == (1, "", YAML_HUMAN)
    assert (as_json.exit_code, as_json.stdout, as_json.stderr) == (1, YAML_JSON, "")


def test_fmt_of_a_program_with_two_problems(switch: str, tmp_path: Path) -> None:
    path = _bad_program(tmp_path)
    with mock.patch("decoy.lang.format_text", side_effect=_two_problems):
        human = runner.invoke(app, ["fmt", str(path)])
        as_json = runner.invoke(app, ["fmt", str(path), "--json"])
    assert (human.exit_code, human.stdout, human.stderr) == (1, "", TWO_HUMAN)
    assert (as_json.exit_code, as_json.stdout, as_json.stderr) == (1, TWO_JSON, "")
