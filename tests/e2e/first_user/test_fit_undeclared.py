"""`decoy fit` refuses every column nobody declared, before a data row is read.

Also the recorded bytes of the setup read (`init --preset generate`) and of a fully declared
`fit`. The files under `tests/fixtures/` were written before the fit's read path was restructured; a
change to either output is a behavior change, not a fixture to re-record.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner, Result

from decoy.__main__ import app
from decoy._row_sample import sample_positions
from decoy.cli.gen import FitSourceError, declared_column, fit_exact_snapshot
from decoy.cli.gen._fit import FIT_SAMPLE_SEED
from decoy.cli.gen._scaffold import _sniffed_fit

runner = CliRunner()
_FIXTURES = Path(__file__).resolve().parents[2] / "fixtures"
_SETUP = _FIXTURES / "fit_setup_read"
_DECLARED = _FIXTURES / "fit_declared_bytes"


@pytest.fixture(autouse=True)
def _workspace(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("DECOY_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("COLUMNS", "100")
    # Relative paths, so the recorded output holds no temporary folder.
    monkeypatch.chdir(tmp_path)
    return tmp_path


def _write_csv(path: Path, header: str, rows: list[list[str]]) -> None:
    body = [",".join(row) for row in rows]
    path.write_text("\n".join([header, *body]) + "\n", encoding="utf-8")


def _setup_rows(count: int) -> list[list[str]]:
    rows = []
    for i in range(count):
        row = [
            str((i * 37) % 901),
            f"{((i * 53) % 700) / 100:.2f}",
            f"{(i * 7) % 40:05d}",
            "true" if i % 3 else "false",
            f"20{10 + i % 12:02d}-{1 + i % 12:02d}-{1 + i % 27:02d}",
        ]
        rows.append([("" if (i + 1) % (11 + pos) == 0 else cell) for pos, cell in enumerate(row)])
    return rows


@pytest.mark.parametrize(("name", "rows", "limit"), [("whole", 120, None), ("sampled", 400, 150)])
def test_generate_scaffold_bytes_are_unchanged(
    _workspace: Path, name: str, rows: int, limit: int | None
) -> None:
    if limit is not None:
        home = _workspace / "home"
        home.mkdir()
        (home / "settings.json").write_text(
            json.dumps({"schema_version": "1.0", "fit": {"max_rows": limit}}), encoding="utf-8"
        )
    _write_csv(Path("people.csv"), "n,amount,code,flag,day", _setup_rows(rows))
    result = runner.invoke(app, ["init", "people.csv", "--preset", "generate", "-o", "p.yaml"])
    assert result.exit_code == 0, result.output
    recorded = _SETUP / name
    assert Path("people.snapshot.json").read_bytes() == (recorded / "snapshot.json").read_bytes()
    assert Path("p.yaml").read_bytes() == (recorded / "config.yaml").read_bytes()


def _declared_rows(count: int) -> list[list[str]]:
    rows = []
    for i in range(count):
        row = [
            str((i * 37) % 901),
            f"{((i * 53) % 700) / 100:.2f}",
            ["CA", "NY", "TX"][i % 3],
            f"{(i * 7) % 40:05d}",
            "9999-12-31"
            if i % 9 == 0
            else f"20{10 + i % 12:02d}-{1 + i % 12:02d}-{1 + i % 27:02d}",
            f"2024-{1 + i % 12:02d}-{1 + i % 27:02d} {i % 24:02d}:{(i * 7) % 60:02d}:00",
        ]
        rows.append([("" if (i + 1) % (11 + pos) == 0 else cell) for pos, cell in enumerate(row)])
    return rows


_DECLARED_ARGS = [
    *["--integer", "n", "--decimal", "amount=10,2", "--text", "state", "--text", "code"],
    *["--date", "day", "--preserve-date", "day=9999-12-31", "--include-values"],
    *["--parse-dates", "seen"],
]


@pytest.mark.parametrize("output", ["text", "json"])
@pytest.mark.parametrize(("name", "extra"), [("whole", []), ("sampled", ["--rows", "200"])])
def test_declared_fit_bytes_are_unchanged(name: str, extra: list[str], output: str) -> None:
    _write_csv(Path("people.csv"), "n,amount,state,code,day,seen", _declared_rows(300))
    json_flag = ["--json"] if output == "json" else []
    result = runner.invoke(
        app, ["fit", "people.csv", "-o", "snap.json", *_DECLARED_ARGS, *extra, *json_flag]
    )
    recorded = _DECLARED / f"{name}-{output}"
    assert result.stdout_bytes == (recorded / "stdout").read_bytes()
    assert result.stderr_bytes == (recorded / "stderr").read_bytes()
    assert result.exit_code == int((recorded / "exit_code").read_text(encoding="utf-8"))
    assert Path("snap.json").read_bytes() == (recorded / "snapshot.json").read_bytes()


_FIVE = "id,zip,amount,state,end"
_FIVE_ROW = "{i},0{i:04d},{i}.50,CA,2024-01-02"


def _five(rows: int = 100) -> Path:
    body = [_FIVE_ROW.format(i=i) for i in range(rows)]
    Path("a.csv").write_text("\n".join([_FIVE, *body]) + "\n", encoding="utf-8")
    return Path("a.csv")


def _flat(text: str) -> str:
    return " ".join(text.split())


_UNDECLARED = {
    "none": ([], 100, 5),
    "some": (["--integer", "id", "--text", "zip"], 100, 3),
    "fanout-only": (
        [*["--integer", "id", "--text", "zip", "--decimal", "amount=10,2", "--date", "end"],
         *["--fanout", "state"]],
        100,
        1,
    ),
    "header-only": ([], 0, 5),
    "sampled": (["--rows", "50", "--integer", "id"], 100, 4),
}  # fmt: skip


@pytest.mark.parametrize(
    "mode", [[], ["--json"], ["--verbose"]], ids=["default", "json", "verbose"]
)
@pytest.mark.parametrize("case", list(_UNDECLARED))
def test_undeclared_columns_are_refused_with_a_count(case: str, mode: list[str]) -> None:
    args, rows, count = _UNDECLARED[case]
    _five(rows)
    old = Path("old.json")
    old.write_bytes(b"kept")
    fresh = runner.invoke(app, ["fit", "a.csv", "-o", "new.json", *args, *mode])
    again = runner.invoke(app, ["fit", "a.csv", "-o", "old.json", *args, *mode])
    for result in (fresh, again):
        assert result.exit_code == 1, result.output
    assert not Path("new.json").exists()
    assert not Path("a.snapshot.json").exists()
    assert old.read_bytes() == b"kept"
    sentence = f"{count} source column(s) not declared."
    if "--json" in mode:
        doc = json.loads(fresh.stdout)
        assert doc["code"] == "fit_columns_undeclared"
        assert doc["error"] == sentence
        assert (doc["undeclared_count"], doc["column_count"]) == (count, 5)
        hint_line = doc["hint"]
    else:
        hint_line = _flat(fresh.stderr)
        assert f"[fit_columns_undeclared] {sentence}" in hint_line
    for flag in ("--integer", "--decimal", "--date", "--text", "--parse-dates"):
        assert flag in hint_line


@pytest.mark.parametrize(
    ("header", "invalid", "columns"),
    [
        ("a,a,,b", 2, 4),
        (",,", 3, 3),
        ("a,b,", 1, 3),
        ("a,   ,b", 1, 3),
    ],
)
def test_header_names_must_be_filled_and_distinct(header: str, invalid: int, columns: int) -> None:
    row = ",".join(["1"] * columns)
    Path("a.csv").write_text(f"{header}\n{row}\n", encoding="utf-8")
    result = runner.invoke(app, ["fit", "a.csv", "-o", "s.json", "--integer", "a", "--json"])
    assert result.exit_code == 1, result.output
    doc = json.loads(result.stdout)
    assert doc["code"] == "fit_header_invalid"
    assert doc["error"] == f"the CSV header has {invalid} empty or repeated column name(s)."
    assert doc["hint"] == "give every column its own name in the header row."
    assert (doc["invalid_names"], doc["column_count"]) == (invalid, columns)
    assert not Path("s.json").exists()


@pytest.mark.parametrize(
    ("body", "names"),
    [
        ("A,a\n1,2\n", ["A", "a"]),
        ("\n   \n\t\nid,zip\n1,2\n", ["id", "zip"]),
        ("\ufeffid,zip\n1,2\n", ["id", "zip"]),
    ],
    ids=["case-differs", "blank-lines-above", "byte-order-mark"],
)
def test_header_names_that_are_accepted(body: str, names: list[str]) -> None:
    Path("a.csv").write_text(body, encoding="utf-8")
    flags = [arg for name in names for arg in ("--integer", name)]
    result = runner.invoke(app, ["fit", "a.csv", "-o", "s.json", *flags])
    assert result.exit_code == 0, result.output
    assert list(json.loads(Path("s.json").read_text(encoding="utf-8"))["columns"]) == names


def test_missing_parse_dates_column_is_named_by_flag() -> None:
    Path("a.csv").write_text("c\n1\n", encoding="utf-8")
    result = runner.invoke(app, ["fit", "a.csv", "-o", "s.json", "--parse-dates", "nope", "--json"])
    assert result.exit_code == 1, result.output
    doc = json.loads(result.stdout)
    assert doc["code"] == "fit_parse_dates_column_missing"
    assert doc["error"] == "--parse-dates column(s) not in the CSV."
    assert not Path("s.json").exists()


def _dates(cells: list[str], *extra: str) -> Result:
    """Fit a file whose second column is `cells`, both columns in `--parse-dates`."""
    lines = ["day,when", *(f"2024-01-{1 + i % 28:02d},{cell}" for i, cell in enumerate(cells))]
    Path("a.csv").write_text("\n".join(lines) + "\n", encoding="utf-8")
    argv = ["fit", "a.csv", "-o", "s.json", "--parse-dates", "day", "--parse-dates", "when"]
    return runner.invoke(app, [*argv, "--json", *extra])


_ISO = [f"2024-02-{1 + i % 28:02d}" for i in range(40)]
_NOT_DATES = {
    "far-date": [*_ISO[:-1], "9999-12-31"],
    "mixed-offsets": [f"{day} 10:00:00+0{i % 2}:00" for i, day in enumerate(_ISO)],
    "words": ["alpha", "beta"] * 20,
    "whole-numbers": [str(1_000_000 + i) for i in range(40)],
    "mixed-fractions": [f"{day} 10:00:00{'.5' if i % 2 else ''}" for i, day in enumerate(_ISO)],
    "dates-and-date-times": [f"{day}{' 10:00:00' if i % 2 else ''}" for i, day in enumerate(_ISO)],
}


@pytest.mark.parametrize("case", list(_NOT_DATES))
def test_parse_dates_column_that_is_not_dates_is_refused(case: str) -> None:
    result = _dates(_NOT_DATES[case])
    assert result.exit_code == 1, result.output
    doc = json.loads(result.stdout)
    assert doc["code"] == "fit_parse_dates_not_dates"
    assert doc["error"] == "--parse-dates column 2 (when) was not read as dates."
    assert doc["hint"] == (
        "declare calendar dates with --date COLUMN[=FORMAT], or the column with --text."
    )
    assert (doc["flag"], doc["position"]) == ("--parse-dates", 2)
    assert not Path("s.json").exists()


@pytest.mark.parametrize(
    ("cells", "extra", "kind"),
    [
        (_ISO, [], "datetime"),
        ([f"{day} 10:00:00" for day in _ISO], [], "datetime"),
        ([f"{day}T10:00:00Z" for day in _ISO], [], "datetime"),
        ([""] * 40, [], "empty"),
        ([], [], "empty"),
        (
            [*_ISO[:-1], "9999-12-31"],
            ["--include-values", "--preserve-date", "when=9999-12-31"],
            "datetime",
        ),
    ],
    ids=["iso-dates", "naive", "zoned", "no-filled-cell", "header-only", "far-date-preserved"],
)
def test_parse_dates_column_that_is_dates_is_fitted(
    cells: list[str], extra: list[str], kind: str
) -> None:
    result = _dates(cells, *extra)
    assert result.exit_code == 0, result.output
    assert json.loads(result.stdout)["columns"]["when"] == kind


# case -> (header, declarations as (flag, column), the code, the digits of the sentence)
def test_a_sampled_fit_refuses_a_parse_dates_column_that_is_not_dates() -> None:
    result = _dates([f"word{i % 7}" for i in range(200)], "--rows", "50")
    assert result.exit_code == 1, result.output
    assert json.loads(result.stdout)["code"] == "fit_parse_dates_not_dates"
    assert not Path("t.snapshot.json").exists()


@pytest.mark.parametrize("limit", [None, 50], ids=["whole", "sampled"])
def test_rows_that_end_in_a_delimiter_keep_their_columns(limit: int | None) -> None:
    """pandas' default would take the first column as the index and shift every value left."""
    rows = [(i, 1000 + i % 7) for i in range(1, 121)]
    body = "".join(f"{a},{b},\n" for a, b in rows)
    Path("t.csv").write_text("a,b\n" + body, encoding="utf-8")
    argv = ["fit", "t.csv", "--integer", "a", "--integer", "b", "--include-values"]
    if limit is not None:
        argv += ["--rows", str(limit)]
        kept = sample_positions(len(rows), limit, FIT_SAMPLE_SEED, keep_order=True)
        rows = [rows[i] for i in kept]
    result = runner.invoke(app, argv)
    assert result.exit_code == 0, result.output
    columns = json.loads(Path("t.snapshot.json").read_bytes())["columns"]
    for position, name in enumerate(["a", "b"]):
        values = [row[position] for row in rows]
        column = columns[name]
        assert (column["non_null_count"], column["null_count"]) == (len(values), 0)
        stats = column["stats"]
        assert (stats["min"], stats["max"]) == (min(values), max(values))
        assert stats["mean"] == pytest.approx(sum(values) / len(values))


_REFUSALS: dict[str, tuple[str, list[tuple[str, str]], str, str]] = {
    "undeclared": ("MARKERa,MARKERb", [], "fit_columns_undeclared", "2"),
    "header": ("MARKERa,MARKERa", [("--text", "MARKERa")], "fit_header_invalid", "1"),
    "no-parse-column": (
        "MARKERa,MARKERb",
        [("--text", "MARKERa"), ("--text", "MARKERb"), ("--parse-dates", "MARKERgone")],
        "fit_parse_dates_column_missing",
        "",
    ),
    "not-dates": (
        # The declared name is not a bare word, so the refusal may not show it.
        "MARKERa,MARKER b",
        [("--text", "MARKERa"), ("--parse-dates", "MARKER b")],
        "fit_parse_dates_not_dates",
        "1",
    ),
}


@pytest.mark.parametrize(
    "mode", [[], ["--json"], ["--verbose"]], ids=["default", "json", "verbose"]
)
@pytest.mark.parametrize("case", list(_REFUSALS))
def test_no_name_or_cell_in_the_refusals(case: str, mode: list[str]) -> None:
    header, declarations, code, digits = _REFUSALS[case]
    Path("a.csv").write_text(f"{header}\n" + "MARKERcell,MARKERcell\n" * 30, encoding="utf-8")
    args = [word for pair in declarations for word in pair]
    result = runner.invoke(app, ["fit", "a.csv", "-o", "s.json", *args, *mode])
    assert result.exit_code == 1, result.output
    for stream in (result.stdout, result.stderr):
        assert "MARKER" not in stream
    if "--json" not in mode:
        assert code in result.stderr
        return
    doc = json.loads(result.stdout)
    assert doc["code"] == code
    assert "".join(ch for ch in doc["error"] if ch.isdigit()) == digits


@pytest.mark.parametrize("case", list(_REFUSALS))
def test_the_refusals_carry_no_exception_context(case: str) -> None:
    header, declarations, code, _digits = _REFUSALS[case]
    Path("a.csv").write_text(f"{header}\n" + "MARKERcell,MARKERcell\n" * 30, encoding="utf-8")
    declared = []
    for flag, column in declarations:
        if flag == "--text":
            entry = declared_column(flag, 1, column)
            assert entry is not None
            declared.append(entry)
    parse_dates = [column for flag, column in declarations if flag == "--parse-dates"]
    with pytest.raises(FitSourceError) as refused:
        fit_exact_snapshot(
            Path("a.csv"), row_limit=1000, declared=declared, parse_dates=parse_dates
        )
    assert refused.value.code == code
    assert refused.value.__cause__ is None
    assert refused.value.__context__ is None


def _setup_parity_rows(count: int, *, missing: bool) -> list[list[str]]:
    rows = []
    for i in range(count):
        row = [
            str((i * 37) % 901 - 300),
            f"{((i * 53) % 9973) / 100:.2f}",
            ["CA", "NY", "TX"][i % 3],
            f"20{10 + i % 12:02d}-{1 + i % 12:02d}-{1 + i % 27:02d}",
        ]
        if missing:
            row = ["" if (i + 1) % (11 + pos) == 0 else cell for pos, cell in enumerate(row)]
        rows.append(row)
    return rows


@pytest.mark.parametrize("limit", [None, 150], ids=["whole", "sampled"])
@pytest.mark.parametrize("missing", [False, True])
def test_declared_fit_equals_the_setup_read(missing: bool, limit: int | None) -> None:
    _write_csv(Path("t.csv"), "n,amount,state,day", _setup_parity_rows(400, missing=missing))
    typed = ["--integer", "n", "--decimal", "amount=10,2", "--text", "state"]
    extra = [] if limit is None else ["--rows", str(limit)]
    docs: dict[str, dict[str, Any]] = {}
    for name, flag in (("date", "--date"), ("parsed", "--parse-dates")):
        result = runner.invoke(
            app, ["fit", "t.csv", "-o", f"{name}.json", *typed, flag, "day", *extra]
        )
        assert result.exit_code == 0, result.output
        docs[name] = json.loads(Path(f"{name}.json").read_text(encoding="utf-8"))
    setup = _sniffed_fit(Path("t.csv"), limit or 1_000_000).snapshot
    # The setup read does not parse dates, so `day` has its own comparison below.
    expected = dict(setup["columns"], day=docs["parsed"]["columns"]["day"])
    assert docs["date"] == dict(setup, columns=expected)
