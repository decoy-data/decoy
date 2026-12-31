"""`decoy fit` says which option it ignored; `run` names the variable of a missing label."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from decoy.__main__ import app

runner = CliRunner()
SECRET = "0123456789abcdef" * 4
ENV = {"COLUMNS": "400", "DECOY_MASK_SECRET": SECRET}


@pytest.fixture(autouse=True)
def _project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (tmp_path / "decoy.yaml").write_text("kind: decoy-project/v1\n", encoding="utf-8")
    monkeypatch.chdir(tmp_path)


def _csv(name: str, header: str, *rows: str) -> None:
    Path(name).write_text("\n".join((header, *rows)) + "\n", encoding="utf-8")


def _invoke(*argv: str, **kwargs):
    return runner.invoke(app, list(argv), env={**ENV, **kwargs.pop("env", {})}, **kwargs)


def _ok(*argv: str, **kwargs):
    result = _invoke(*argv, **kwargs)
    assert result.exit_code == 0, result.output
    return result


def _words(text: str) -> str:
    return " ".join(text.split())


# --- fit says which option it ignored -----------------------------------------------------------


def _dates() -> None:
    _csv("a.csv", "seg,day", *(f"{'AB'[i % 2]},2020-01-{i % 28 + 1:02d}" for i in range(40)))


@pytest.mark.parametrize(
    ("flags", "code", "words"),
    [
        (["--joint", "seg,nosuch"], "fit_joint_column_unknown", ("--joint", "nosuch")),
        (
            ["--parse-dates", "seg"],
            "fit_parse_dates_without_dates",
            ("--parse-dates", "seg", "could not be read as dates"),
        ),
    ],
)
def test_fit_warns_about_an_ignored_option(flags: list[str], code: str, words: tuple) -> None:
    _dates()
    plain = _ok("fit", "a.csv", "--has-header", *flags)
    assert all(word in _words(plain.stderr) for word in words), plain.stderr
    result = _ok("fit", "a.csv", "--has-header", "--json", *flags)
    warning = json.loads(result.stdout)["warnings"][0]
    assert warning["code"] == code
    assert all(word in warning["message"] for word in words)


def test_fit_withholds_a_name_the_rules_refuse() -> None:
    _dates()
    result = _ok("fit", "a.csv", "--has-header", "--joint", "seg,https://u:qamark@h/x")
    assert "--joint" in result.stderr
    assert "qamark" not in result.output


def test_fit_with_known_options_warns_about_nothing() -> None:
    _dates()
    result = _ok("fit", "a.csv", "--has-header", "--parse-dates", "day", "--json")
    assert json.loads(result.stdout)["warnings"] == []


# --- texts --------------------------------------------------------------------------------------


def _generate(column: str) -> None:
    Path("g.decoy").write_text(
        'decoy 1\npipeline {\n  generate t rows 5000 to csv("t.csv") {\n'
        f"    {column}\n  }}\n}}\n",
        encoding="utf-8",
    )


def test_a_master_key_from_the_environment_is_named() -> None:
    _generate("id = sequence(1)")
    result = _invoke("run", "g.decoy", "--no-native", env={"DECOY_MASTER_KEY": "ab" * 32})
    assert result.exit_code == 2, result.output
    assert "DECOY_MASTER_KEY" in result.output
