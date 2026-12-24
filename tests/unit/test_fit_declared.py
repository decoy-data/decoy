"""The declaration grammar of `decoy fit`'s typed-column flags and the read it drives."""

from __future__ import annotations

import ast
import builtins
import inspect
import json
from collections.abc import Mapping, Sequence
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from tests.sentry._ratchet import load_allowlist
from typer.testing import CliRunner

from decoy.__main__ import app
from decoy.cli.fit import _command
from decoy.cli.fit._args import _FitUsageError, _parse_declared
from decoy.cli.gen import (
    FitSourceError,
    _declared,
    _fit,
    _scaffold,
    declared_column,
    fit_exact_snapshot,
)
from decoy.cli.gen._declared import FLAG_FORMATS, header_name
from decoy.operands import Owned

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
        ([], ["a", "a"]),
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
        (
            ["--parse-dates", "z", "--parse-dates", "a", "--parse-dates", "a"],
            "--parse-dates column 3 is already declared by --parse-dates column 2.",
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


def _spy_reads(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, Any]]:
    """The keywords of every read of the exact fit, from the command and from the fit itself."""
    calls: list[dict[str, Any]] = []
    real = _fit.read_fit_csv

    def spy(source: object, **kwargs: object) -> object:
        calls.append(kwargs)
        return real(source, **kwargs)

    monkeypatch.setattr(_fit, "read_fit_csv", spy)
    monkeypatch.setattr(_command, "read_fit_csv", spy)
    return calls


_HEADER_REFUSALS = {
    "undeclared": ([("--integer", "a")], [], "fit_columns_undeclared"),
    "declared-missing": (
        [("--integer", "a"), ("--text", "b"), ("--text", "gone")],
        [],
        "fit_declared_column_missing",
    ),
    "parse-dates-missing": (
        [("--integer", "a"), ("--text", "b")],
        ["gone"],
        "fit_parse_dates_column_missing",
    ),
}


@pytest.mark.parametrize("case", list(_HEADER_REFUSALS))
def test_refusal_reads_only_the_header(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, case: str
) -> None:
    declarations, parse_dates, code = _HEADER_REFUSALS[case]
    src = tmp_path / "t.csv"
    # The second record is over-wide: any read past the header would call the file unreadable.
    src.write_text("a,b\n1,x,extra,extra\n", encoding="utf-8")
    declared = []
    for flag, column in declarations:
        entry = declared_column(flag, 1, column)
        assert entry is not None
        declared.append(entry)
    calls = _spy_reads(monkeypatch)
    with pytest.raises(FitSourceError) as refused:
        fit_exact_snapshot(src, row_limit=1000, declared=declared, parse_dates=parse_dates)
    assert refused.value.code == code
    assert [call.get("nrows") for call in calls] == [1]


@pytest.mark.parametrize(
    ("header", "row", "flags"),
    [
        (
            ["zip", "n", "amount", "day", "seen"],
            "00501,1,1.50,2024-01-01,2024-01-01 10:00:00",
            [
                *["--text", "zip", "--integer", "n", "--decimal", "amount=10,2"],
                *["--date", "day", "--parse-dates", "seen"],
            ],
        ),
        (
            ["day", "seen"],
            "2024-01-01,2024-01-01 10:00:00",
            ["--parse-dates", "day", "--parse-dates", "seen"],
        ),
    ],
    ids=["mixed-flags", "every-column-parse-dates"],
)
def test_declared_fit_never_reads_untyped(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    header: list[str],
    row: str,
    flags: list[str],
) -> None:
    src = tmp_path / "t.csv"
    src.write_text("\n".join([",".join(header), row, row]) + "\n", encoding="utf-8")
    calls = _spy_reads(monkeypatch)
    result = runner.invoke(app, ["fit", str(src), "-o", str(tmp_path / "s.json"), *flags])
    assert result.exit_code == 0, result.output
    typed = [c for c in calls if c.get("dtype") is not str]
    assert typed, calls
    for call in typed:
        assert isinstance(call["dtype"], dict), call
        assert {*call["dtype"], *(call.get("parse_dates") or [])} == set(header), call


def test_header_changed_before_the_parse(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    src = tmp_path / "t.csv"
    src.write_text("a\n1\n", encoding="utf-8")
    real = _fit.read_fit_csv
    reads: list[object] = []

    def swap_after_the_first(source: object, **kwargs: object) -> object:
        result = real(source, **kwargs)
        if not reads:
            src.write_text("a,late\n1,2\n", encoding="utf-8")
        reads.append(source)
        return result

    monkeypatch.setattr(_fit, "read_fit_csv", swap_after_the_first)
    out = tmp_path / "s.json"
    result = runner.invoke(app, ["fit", str(src), "-o", str(out), "--integer", "a", "--json"])
    assert result.exit_code == 1, result.output
    assert json.loads(result.stdout)["code"] == "fit_source_changed"
    assert not out.exists()


def test_the_setup_read_keeps_its_counted_shape() -> None:
    """The sentry counts a literal `dtype=None`: folding the two reads into one `or None` would
    take the scaffold's guess off the record."""
    tree = ast.parse(inspect.getsource(_scaffold._sniffed_fit))
    dtypes = [
        keyword.value
        for node in ast.walk(tree)
        if isinstance(node, ast.Call) and getattr(node.func, "id", "") == "read_fit_csv"
        for keyword in node.keywords
        if keyword.arg == "dtype"
    ]
    literal_none = [v for v in dtypes if isinstance(v, ast.Constant) and v.value is None]
    assert (len(dtypes), len(literal_none)) == (2, 1)
    keys = set(load_allowlist("runtime-inference"))
    assert "decoy/cli/gen/_scaffold.py::_sniffed_fit::dtype=None" in keys
    assert not {key for key in keys if key.startswith("decoy/cli/gen/_fit.py::")}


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


def test_a_parse_dates_only_fit_never_imports_declared_casting(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    src = tmp_path / "t.csv"
    src.write_text("a\n2024-01-01\n", encoding="utf-8")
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
    fit_exact_snapshot(src, row_limit=1000, parse_dates=["a"])
    assert "decoy_engine.declared_casting" not in imported


def test_header_name_is_the_matching_header_cell_or_nothing() -> None:
    header = ["amount", "Zip", "a\n"]
    shown = header_name(header, "amount")
    assert isinstance(shown, Owned) and shown == "amount"
    for absent in ("amount\n", "zip", "a", "gone"):
        assert header_name(header, absent) is None


def test_header_name_is_the_only_owned_column_word() -> None:
    """One `owned` call under the fit packages: a second one could mark an operand as shown."""
    calls: list[str] = []
    cli = Path(_fit.__file__).resolve().parents[1]
    for path in sorted([*(cli / "fit").rglob("*.py"), *(cli / "gen").rglob("*.py")]):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if (isinstance(node, ast.Attribute) and node.attr == "owned") or (
                isinstance(node, ast.Name) and node.id == "owned"
            ):
                calls.append(path.name)
            if isinstance(node, ast.ImportFrom) and any(a.name == "owned" for a in node.names):
                calls.append(path.name)
    assert calls == ["_declared.py"]
