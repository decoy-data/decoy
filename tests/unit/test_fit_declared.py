"""The declaration grammar of `decoy fit`'s typed-column flags and the read it drives."""

from __future__ import annotations

import builtins
import json
from collections.abc import Mapping, Sequence
from pathlib import Path
from types import ModuleType
from typing import Any

import pandas as pd
import pytest
from typer.testing import CliRunner

from decoy.__main__ import app
from decoy.cli.fit._args import _FitUsageError, _parse_declared
from decoy.cli.gen import FitSourceError, _declared, _fit, declared_column, fit_exact_snapshot
from decoy.cli.gen._declared import FLAG_FORMATS

runner = CliRunner()


@pytest.mark.parametrize(
    ("flag", "operand", "column", "spec"),
    [
        ("--integer", "a", "a", {"id": "integer/ascii/v1"}),
        ("--integer", "a=b", "a=b", {"id": "integer/ascii/v1"}),
        ("--text", "a=b", "a=b", {"id": "string/exact/v1"}),
        ("--decimal", "a=5,2", "a", {"id": "decimal/plain/v1", "precision": 5, "scale": 2}),
        ("--decimal", "a=b=38,0", "a=b", {"id": "decimal/plain/v1", "precision": 38, "scale": 0}),
        ("--date", "a", "a", {"id": "date/iso8601/v1"}),
        ("--date", "a=%d/%m/%Y", "a", {"id": "date/strptime/v1", "format": "%d/%m/%Y"}),
        ("--date", "a=b=%Y-%m-%d", "a=b", {"id": "date/strptime/v1", "format": "%Y-%m-%d"}),
    ],
)
def test_declaration_grammar_accepts(
    flag: str, operand: str, column: str, spec: dict[str, Any]
) -> None:
    entry = declared_column(flag, 1, operand)
    assert entry is not None
    assert (entry.column, dict(entry.spec)) == (column, spec)


_BAD_OPERANDS = [
    ("--integer", ""),
    ("--text", ""),
    ("--decimal", ""),
    ("--decimal", "a"),
    ("--decimal", "=5,2"),
    ("--decimal", "a=5"),
    ("--decimal", "a=5,7"),
    ("--decimal", "a=0,0"),
    ("--decimal", "a=39,2"),
    ("--decimal", "a=1_0,2"),
    ("--decimal", "a=+10,2"),
    ("--decimal", "a= 10,2"),
    ("--decimal", "a=10 ,2"),
    ("--decimal", "a=10,2 "),
    ("--decimal", "a=\uff110,2"),
    ("--decimal", "a=039,2"),
    ("--date", ""),
    ("--date", "=%Y-%m-%d"),
    ("--date", "a="),
    ("--date", "a=%H:%M"),
    ("--date", "a=%Y%m%d"),
    ("--date", "a=%m/%d/%y"),
    ("--date", "a=%Y-%m"),
]


@pytest.mark.parametrize(
    ("flag", "operand"),
    [*_BAD_OPERANDS, *((flag, operand + "\n") for flag, operand in _BAD_OPERANDS)],
)
def test_declaration_grammar_refuses(flag: str, operand: str) -> None:
    assert declared_column(flag, 1, operand) is None
    with pytest.raises(_FitUsageError) as refused:
        _parse_declared([(flag, [operand])], [])
    assert refused.value.code == "fit_declared_spec_invalid"


def test_one_column_is_declared_once() -> None:
    cases = [
        ([("--integer", ["a"]), ("--decimal", ["a=5,2"])], []),
        ([("--text", ["a", "a"])], []),
        ([("--date", ["a"])], ["a"]),
    ]
    for operands, parse_dates in cases:
        with pytest.raises(_FitUsageError) as refused:
            _parse_declared(operands, parse_dates)
        assert refused.value.code == "fit_declared_duplicate_column"


@pytest.mark.parametrize(
    ("argv", "error", "first"),
    [
        (
            ["--integer", "a", "--decimal", "z=5,2", "--decimal", "a=5,2"],
            "--decimal column 2 is already declared by --integer column 1.",
            ("--integer", 1),
        ),
        (
            ["--parse-dates", "z", "--parse-dates", "a", "--date", "a"],
            "--date column 1 is already declared by --parse-dates column 2.",
            ("--parse-dates", 2),
        ),
    ],
)
def test_a_duplicate_declaration_names_both_by_flag_and_position(
    tmp_path: Path, argv: list[str], error: str, first: tuple[str, int]
) -> None:
    src = tmp_path / "t.csv"
    src.write_text("a,z\n1,2\n", encoding="utf-8")
    result = runner.invoke(app, ["fit", str(src), "--json", *argv])
    assert result.exit_code == 1, result.output
    doc = json.loads(result.stdout)
    assert doc["code"] == "fit_declared_duplicate_column"
    assert doc["error"] == error
    assert (doc["first_flag"], doc["first_position"]) == first


def test_a_malformed_operand_is_named_by_flag_and_position_only(tmp_path: Path) -> None:
    src = tmp_path / "t.csv"
    src.write_text("a\n1\n", encoding="utf-8")
    result = runner.invoke(app, ["fit", str(src), "--json", "--decimal", "MARKER=5,7"])
    assert result.exit_code == 1, result.output
    doc = json.loads(result.stdout)
    assert doc["code"] == "fit_declared_spec_invalid"
    assert (doc["flag"], doc["position"]) == ("--decimal", 1)
    assert "MARKER" not in result.output


def test_every_flag_builds_a_valid_engine_spec() -> None:
    from decoy_engine.declared_casting import validate_format_spec

    samples = {"--integer": ["a"], "--decimal": ["a=10,2"], "--date": ["a", "a=%d.%m.%Y"],
               "--text": ["a"]}  # fmt: skip
    assert set(samples) == set(FLAG_FORMATS)
    for flag, operands in samples.items():
        for operand in operands:
            entry = declared_column(flag, 1, operand)
            assert entry is not None
            validate_format_spec(dict(entry.spec))


def test_no_declaration_is_todays_path(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    src = tmp_path / "t.csv"
    pd.DataFrame({"zip": ["00501", "02138"], "d": ["2024-01-01", "2024-02-01"]}).to_csv(
        src, index=False
    )
    calls: list[dict[str, object]] = []
    real = _fit.read_fit_csv

    def spy(source: object, **kwargs: object) -> object:
        calls.append(kwargs)
        return real(source, **kwargs)

    monkeypatch.setattr(_fit, "read_fit_csv", spy)
    fit_exact_snapshot(src, row_limit=1000, parse_dates=["d"])

    assert calls == [
        {"chunksize": 100_000, "dtype": str, "index_col": False, "usecols": [0], "na_filter": True},
        {"dtype": str, "index_col": False, "chunksize": 50_000},
        {"parse_dates": ["d"], "index_col": False, "dtype": {"zip": str}},
    ]


@pytest.mark.parametrize(
    "cells", [["MARKER"], ["9999-12-31", "MARKER"]], ids=["bad-cell", "far-date-and-bad-cell"]
)
def test_the_cell_refusal_carries_no_exception_context(tmp_path: Path, cells: list[str]) -> None:
    src = tmp_path / "t.csv"
    src.write_text("\n".join(["c", *cells]) + "\n", encoding="utf-8")
    entry = declared_column("--date", 1, "c")
    assert entry is not None
    with pytest.raises(FitSourceError) as refused:
        fit_exact_snapshot(src, row_limit=1000, declared=(entry,))
    assert refused.value.code == "fit_declared_cell_invalid"
    assert refused.value.__cause__ is None
    assert refused.value.__context__ is None


@pytest.mark.parametrize("operand", ["a", "a=%d/%m/%Y", "a=%d.%m.%Y", "a=b=%Y-%m-%d"])
def test_rule_and_parser_name_the_same_column(operand: str) -> None:
    from decoy.cli.usage import date_flag_column

    entry = declared_column("--date", 1, operand)
    assert entry is not None
    assert date_flag_column(operand) == entry.column
    trailing = declared_column("--date", 1, operand + "\n")
    assert trailing is None or trailing.column != entry.column
    assert date_flag_column("a=b=%Y-%m-%d") == "a=b"


@pytest.mark.parametrize(
    ("flag", "operand"),
    [("--integer", "a"), ("--decimal", "a=5,2"), ("--date", "a"), ("--text", "a")],
)
def test_epsilon_refuses_each_declaration_flag(tmp_path: Path, flag: str, operand: str) -> None:
    missing = str(tmp_path / "no-such-file.csv")
    argv = ["fit", missing, "--epsilon", "1", "--delta", "1e-6", flag, operand, "--json"]
    result = runner.invoke(app, argv)
    assert result.exit_code == 2, result.output
    doc = json.loads(result.stdout)
    assert doc["code"] == "dp_mode_declared_types_unsupported"
    assert doc["error"] == f"--epsilon and {flag} are mutually exclusive."


def test_no_declaration_never_imports_declared_casting(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    src = tmp_path / "t.csv"
    src.write_text("a\n1\n", encoding="utf-8")
    imported: list[str] = []
    real = builtins.__import__

    def spy(
        name: str,
        globals: Mapping[str, object] | None = None,
        locals: Mapping[str, object] | None = None,
        fromlist: Sequence[str] = (),
        level: int = 0,
    ) -> ModuleType:
        # The engine loads the package for its own use; only the CLI's import counts.
        if (globals or {}).get("__name__") == _declared.__name__:
            imported.append(name)
        return real(name, globals, locals, fromlist, level)

    monkeypatch.setattr(builtins, "__import__", spy)
    fit_exact_snapshot(src, row_limit=1000)
    assert "decoy_engine.declared_casting" not in imported
