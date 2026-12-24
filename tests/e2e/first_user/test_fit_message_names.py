"""Column names in `decoy fit` refusals.

A refusal shows a declared column's name only when it is a header cell that equals what the user
typed and is a short bare word. Anything else shows as `<withheld>`; no data row is ever shown.
"""

from __future__ import annotations

import csv
import json
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import pytest
import typer
from typer.testing import CliRunner, Result

import decoy.__main__ as entry
from decoy import operands
from decoy.__main__ import app
from decoy.cli.gen import FitSourceError, declared_column, fit_exact_snapshot
from decoy.cli.usage import OPERAND_COLUMNS

runner = CliRunner()
_MODES = [[], ["--json"], ["--verbose"]]
_MODE_IDS = ["default", "json", "verbose"]


@pytest.fixture(autouse=True)
def _workspace(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("DECOY_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("COLUMNS", "200")
    monkeypatch.chdir(tmp_path)
    return tmp_path


def _csv(rows: Sequence[Sequence[str]], name: str = "a.csv") -> str:
    with Path(name).open("w", encoding="utf-8", newline="") as handle:
        csv.writer(handle, lineterminator="\n").writerows(rows)
    return name


def _fit(*args: str) -> Result:
    result = runner.invoke(app, ["fit", "a.csv", "-o", "s.json", *args])
    assert result.exit_code == 1, result.output
    assert not Path("s.json").exists()
    return result


def _streams(result: Result) -> str:
    return result.stdout + result.stderr


def _doc(result: Result) -> dict[str, Any]:
    return json.loads(result.stdout)


def _spy_matches(monkeypatch: pytest.MonkeyPatch, *words: str) -> list[list[bool]]:
    """Whether each word is a recorded operand, read after the command line was recorded."""
    seen: list[list[bool]] = []
    real = entry.check_flag_rules

    def spy(ctx: typer.Context, command: str) -> None:
        seen.append([operands.matches(word) for word in words])
        real(ctx, command)

    monkeypatch.setattr(entry, "check_flag_rules", spy)
    return seen


# -- the operand record ---------------------------------------------------------------------

# One operand per repeatable `fit` text option and the columns it names.
_SAMPLES: dict[str, tuple[str, list[str]]] = {
    "--parse-dates": ("amount", ["amount"]),
    "--integer": ("amount", ["amount"]),
    "--decimal": ("amount=10,2", ["amount"]),
    "--date": ("amount=%d/%m/%Y", ["amount"]),
    "--text": ("amount", ["amount"]),
    "--joint": ("amount, other", ["amount", "other"]),
    "--dp-number": ("amount:0:10", ["amount"]),
    "--dp-flag": ("amount", ["amount"]),
    "--dp-text": ("amount", ["amount"]),
    "--fanout": ("amount", ["amount"]),
    "--preserve-date": ("amount=9999-12-31", ["amount"]),
}


def _repeatable_text_options() -> list[str]:
    command = typer.main.get_command(app).commands["fit"]  # type: ignore[attr-defined]
    return [
        max(param.opts, key=len)
        for param in command.params
        if param.multiple and not getattr(param, "is_flag", False) and param.type.name == "text"
    ]


def test_every_repeatable_fit_option_records_its_column(monkeypatch: pytest.MonkeyPatch) -> None:
    options = _repeatable_text_options()
    assert {("fit", option) for option in options} == set(OPERAND_COLUMNS)
    assert set(options) == set(_SAMPLES)
    _csv([["id"], ["1"]])
    for option in options:
        operand, columns = _SAMPLES[option]
        with monkeypatch.context() as patch:
            seen = _spy_matches(patch, *columns)
            runner.invoke(app, ["fit", "a.csv", "-o", "s.json", option, operand])
        assert seen == [[True] * len(columns)], option


def test_a_compound_operand_withholds_the_same_word(monkeypatch: pytest.MonkeyPatch) -> None:
    _csv([["id"], ["1"]])
    documents = []
    for flag, operand in [("--integer", "amount"), ("--decimal", "amount=10,2")]:
        with monkeypatch.context() as patch:
            seen = _spy_matches(patch, "amount")
            result = _fit(flag, operand, "--integer", "id", "--json")
        assert seen == [[True]], flag
        assert "amount" not in _streams(result)
        documents.append(
            {k: str(v).replace(flag, "FLAG") for k, v in _doc(result).items() if k != "flag"}
        )
    assert documents[0] == documents[1]


def test_report_fidelity_joint_keeps_the_whole_operand(monkeypatch: pytest.MonkeyPatch) -> None:
    _csv([["colour", "size"], *[["red", "big"], ["blue", "small"]] * 20])
    seen = _spy_matches(monkeypatch, "colour", "size", "colour,size")
    result = runner.invoke(
        app, ["report", "fidelity", "a.csv", "a.csv", "--joint", "colour,size", "--json"]
    )
    assert result.exit_code == 0, result.output
    assert seen == [[False, False, True]]
    assert "<withheld>" not in _streams(result)
    assert "colour" in result.stdout and "size" in result.stdout


# -- the names a refusal shows --------------------------------------------------------------


def _bad_cells(name: str) -> None:
    """A file whose second `--decimal` column, `name`, holds words."""
    _csv([["code", name], *[["1.5", "MARKERcell"]] * 30])


def _cell_refusal(name: str, *extra: str) -> Result:
    return _fit("--decimal", "code=10,2", "--decimal", f"{name}=10,2", *extra)


def _not_dates(name: str) -> None:
    _csv([["id", name], *[["MARKERa", "MARKERcell"]] * 30])


def _date_refusal(name: str, *extra: str) -> Result:
    return _fit("--text", "id", "--parse-dates", name, *extra)


_REFUSALS = {
    "cell": (
        _bad_cells,
        _cell_refusal,
        "fit_declared_cell_invalid",
        "--decimal column 2 ({shown}) has cells that do not fit its declared type.",
    ),
    "dates": (
        _not_dates,
        _date_refusal,
        "fit_parse_dates_not_dates",
        "--parse-dates column 1 ({shown}) was not read as dates.",
    ),
}


@pytest.mark.parametrize("name", ["amount", "Order_date-2", "a" * 64], ids=["word", "dash", "64"])
@pytest.mark.parametrize("case", list(_REFUSALS))
def test_a_declared_header_name_is_shown(case: str, name: str) -> None:
    write, refuse, code, sentence = _REFUSALS[case]
    write(name)
    doc = _doc(refuse(name, "--json"))
    assert (doc["code"], doc["column"]) == (code, name)
    assert doc["error"] == sentence.format(shown=name)
    assert sentence.format(shown=name) in refuse(name).stderr


@pytest.mark.parametrize(
    "name",
    ["total amount", "http://example.test/a", "a" * 65, "amount\n", "total\tamount"],
    ids=["space", "url", "65", "newline", "tab"],
)
@pytest.mark.parametrize("case", list(_REFUSALS))
def test_a_name_that_is_not_a_bare_word_is_withheld(case: str, name: str) -> None:
    write, refuse, code, sentence = _REFUSALS[case]
    write(name)
    for mode in _MODES:
        result = refuse(name, *mode)
        assert name.strip() not in _streams(result), mode
        if "--json" in mode:
            doc = _doc(result)
            assert (doc["code"], doc["column"]) == (code, "<withheld>")
            assert doc["error"] == sentence.format(shown="<withheld>")
        else:
            assert sentence.format(shown="<withheld>") in result.stderr


@pytest.mark.parametrize("mode", _MODES, ids=_MODE_IDS)
@pytest.mark.parametrize("case", list(_REFUSALS))
def test_no_data_row_cell_is_shown(case: str, mode: list[str]) -> None:
    write, refuse, code, _ = _REFUSALS[case]
    write("amount")
    result = refuse("amount", *mode)
    assert code in _streams(result)
    assert "amount" in _streams(result)
    assert "MARKER" not in _streams(result)


@pytest.mark.parametrize("case", list(_REFUSALS))
def test_the_named_refusals_hold_no_exception_chain(case: str) -> None:
    write = _REFUSALS[case][0]
    write("amount")
    declared, parse_dates = [], []
    if case == "cell":
        entry_ = declared_column("--decimal", 1, "amount=10,2")
        other = declared_column("--text", 1, "code")
        assert entry_ is not None and other is not None
        declared = [entry_, other]
    else:
        other = declared_column("--text", 1, "id")
        assert other is not None
        declared, parse_dates = [other], ["amount"]
    with pytest.raises(FitSourceError) as refused:
        fit_exact_snapshot(
            Path("a.csv"), row_limit=1000, declared=declared, parse_dates=parse_dates
        )
    error = refused.value
    assert error.__cause__ is None and error.__context__ is None
    assert error.context is not None and error.context["column"] == "amount"
    assert "amount" in str(error) and "MARKER" not in str(error)


@pytest.mark.parametrize(
    ("flag", "operand"),
    [
        ("--integer", "amount\n"),
        ("--decimal", "amount\n=10,2"),
        ("--decimal", "amount=10,2\n"),
        ("--date", "amount\n"),
        ("--date", "amount=%Y-%m-%d\n"),
        ("--text", "amount\n"),
        ("--parse-dates", "amount\n"),
    ],
)
def test_an_operand_with_a_trailing_newline_names_no_column(flag: str, operand: str) -> None:
    _csv([["id", "amount"], *[["1", "MARKERcell"]] * 30])
    for mode in _MODES:
        result = _fit("--integer", "id", flag, operand, *mode)
        assert "amount (" not in _streams(result)
        assert "(amount)" not in _streams(result)
        assert "MARKER" not in _streams(result)
        if "--json" in mode:
            assert "column" not in _doc(result)


@pytest.mark.parametrize(
    ("flag", "operand", "code"),
    [
        ("--integer", "gone", "fit_declared_column_missing"),
        ("--parse-dates", "gone", "fit_parse_dates_column_missing"),
        ("--text", "amount", "fit_declared_duplicate_column"),
    ],
)
def test_missing_and_duplicate_refusals_name_no_column(flag: str, operand: str, code: str) -> None:
    _csv([["amount"], ["1"]])
    for mode in _MODES:
        result = _fit("--integer", "amount", flag, operand, *mode)
        assert code in _streams(result)
        assert "amount" not in _streams(result) and "gone" not in _streams(result)


_FIRST_RECORD = ["alice", "90210777", "bob@example.test", "New York", "w" * 65]


@pytest.mark.parametrize("mode", _MODES, ids=_MODE_IDS)
@pytest.mark.parametrize(
    ("flags", "count"),
    [([], 5), (["--text", "alice"], 4)],
    ids=["none-declared", "one-declared"],
)
def test_first_record_of_a_headerless_file(flags: list[str], count: int, mode: list[str]) -> None:
    later = [f"MARKER{i}" for i in range(5)]
    _csv([_FIRST_RECORD, *[later] * 30])
    result = _fit(*flags, *mode)
    for cell in [*_FIRST_RECORD, "MARKER"]:
        assert cell not in _streams(result), cell
    assert f"{count} source column(s) not declared." in _streams(result)
    if "--json" in mode:
        doc = _doc(result)
        assert (doc["undeclared_count"], doc["column_count"]) == (count, 5)
