"""`decoy report integrity` and `decoy fit` on number columns with an empty cell or a zero in front.

The detectors must get each value as the file writes it: not as a decimal, and with its leading
zero. Every value here is made up.
"""

from __future__ import annotations

import json
import random
import re
import subprocess
import sys
import warnings
from collections.abc import Callable
from pathlib import Path

import pytest
from typer.testing import CliRunner

from decoy.__main__ import app
from decoy.cli.exit_codes import EXIT_FINDINGS

runner = CliRunner()

PEOPLE = 20
ROWS_EACH = 20
SECRET = "3c" * 32


def _luhn(body: str) -> str:
    total = 0
    for i, digit in enumerate(reversed(body)):
        n = int(digit)
        if i % 2 == 0:
            n = n * 2 - 9 * (n * 2 > 9)
        total += n
    return body + str(-total % 10)


def _values(make: Callable[[random.Random], str]) -> list[str]:
    rng = random.Random(7)
    found: dict[str, None] = {}
    while len(found) < PEOPLE:
        found[make(rng)] = None
    return list(found)


# kind -> (column name, one value)
KINDS: dict[str, tuple[str, Callable[[random.Random], str]]] = {
    "ssn": ("ssn", lambda r: f"{r.randint(101, 665)}{r.randint(10, 99)}{r.randint(1000, 9999)}"),
    "ssn_zero": (
        "ssn",
        lambda r: f"0{r.randint(10, 99)}{r.randint(10, 99)}{r.randint(1000, 9999)}",
    ),
    "phone": (
        "phone",
        lambda r: f"{r.randint(201, 899)}{r.randint(200, 999)}{r.randint(1000, 9999)}",
    ),
    "card": ("card_number", lambda r: _luhn(f"4{r.randrange(10**14):014d}")),
    "zip_zero": ("zip", lambda r: f"0{r.randint(1000, 8999)}"),
}
FIT_KINDS = {
    **{k: KINDS[k] for k in ("ssn", "ssn_zero", "phone", "card")},
    "mrn": ("mrn", lambda r: str(r.randint(1000000, 9999999))),
    "cvv": ("cvv", lambda r: str(r.randint(100, 999))),
    "birth_date": (
        "birth_date",
        lambda r: f"{r.randint(1940, 2010)}{r.randint(1, 12):02}{r.randint(1, 28):02}",
    ),
}


def _cells(values: list[str], empty: bool) -> list[str]:
    cells = [values[i % PEOPLE] for i in range(PEOPLE * ROWS_EACH)]
    if empty:
        cells[7] = ""
    return cells


def _write(path: Path, column: str, cells: list[str]) -> None:
    lines = [f"row,{column}", *(f"r{i},{cell}" for i, cell in enumerate(cells))]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _masked_by_run(tmp_path: Path, column: str, strategy: str) -> Path:
    config = tmp_path / "pipeline.yaml"
    config.write_text(
        f"""version: 2
global_settings:
  mask_secret_ref: env:DECOY_MASK_SECRET
sources:
  t: {{type: file, format: csv, path: t.csv, has_header: true}}
targets:
  t: {{type: file, format: csv, path: out/t.csv}}
tables:
  - name: t
    columns:
      - {{name: row, strategy: redact}}
      - {{name: {column}, strategy: {strategy}}}
""",
        encoding="utf-8",
    )
    result = runner.invoke(app, ["run", str(config)], env={"DECOY_MASK_SECRET": SECRET})
    assert result.exit_code == 0, result.output
    (masked,) = [p for p in (tmp_path / "out").rglob("t.csv") if "current" not in p.parts]
    return masked


def _no_value_in(text: str, values: list[str], tmp_path: Path) -> None:
    # The temporary paths hold digit runs of their own, so they are taken out, and a value
    # counts only where it is not part of a longer number or word.
    shown = text.replace(str(tmp_path), "")
    forms = {form for v in values for form in (v, v.lstrip("0"))}
    word = "0-9A-Za-z"  # a run id is hex: digits between letters are not a value
    assert not [f for f in forms if re.search(rf"(?<![{word}]){f}(?![{word}])", shown)], "a value"


@pytest.mark.parametrize("empty", [False, True], ids=["full", "one_empty"])
@pytest.mark.parametrize("kind", KINDS)
def test_integrity_finds_a_kept_number_column(tmp_path: Path, kind: str, empty: bool) -> None:
    column, make = KINDS[kind]
    values = _values(make)
    source = tmp_path / "t.csv"
    _write(source, column, _cells(values, empty))
    masked = _masked_by_run(tmp_path, column, "passthrough")

    args = ["report", "integrity", str(masked), "--source", str(source)]
    result = runner.invoke(app, [*args, "--json"])

    assert result.exit_code == EXIT_FINDINGS, result.output
    report = json.loads(result.stdout)["report"]
    assert column in {f["column"] for f in report["residual_pii"]}
    _no_value_in(result.stdout + result.stderr, values, tmp_path)
    shown = runner.invoke(app, args)
    assert shown.exit_code == EXIT_FINDINGS
    _no_value_in(shown.stdout + shown.stderr, values, tmp_path)


@pytest.mark.parametrize("kind", KINDS)
def test_integrity_passes_a_masked_number_column(tmp_path: Path, kind: str) -> None:
    column, make = KINDS[kind]
    values = _values(make)
    source = tmp_path / "t.csv"
    _write(source, column, _cells(values, empty=True))
    masked = _masked_by_run(tmp_path, column, "redact")

    result = runner.invoke(
        app, ["report", "integrity", str(masked), "--source", str(source), "--json"]
    )

    assert result.exit_code == 0, result.output


@pytest.mark.parametrize("sampled", [False, True], ids=["all_rows", "sampled"])
@pytest.mark.parametrize("kind", FIT_KINDS)
def test_fit_keeps_no_value_of_a_number_column_with_an_empty_cell(
    tmp_path: Path, kind: str, sampled: bool
) -> None:
    column, make = FIT_KINDS[kind]
    values = _values(make)
    source = tmp_path / "t.csv"
    _write(source, column, _cells(values, empty=True))
    out = tmp_path / "snapshot.json"
    rows = ["--rows", "300"] if sampled else []

    result = runner.invoke(
        app, ["fit", "--has-header", str(source), "-o", str(out), "--json", *rows]
    )

    assert result.exit_code == 0, result.output
    assert column in json.loads(result.stdout)["redacted_columns"]
    _no_value_in(out.read_text() + result.stdout + result.stderr, values, tmp_path)


def _fit_column(tmp_path: Path, column: str, cells: list[str], *flags: str) -> dict:
    source = tmp_path / "t.csv"
    _write(source, column, cells)
    out = tmp_path / "snapshot.json"
    result = runner.invoke(app, ["fit", "--has-header", str(source), "-o", str(out), *flags])
    assert result.exit_code == 0, result.output
    return json.loads(out.read_text())["columns"][column]


@pytest.mark.parametrize("empty", [False, True], ids=["full", "one_empty"])
@pytest.mark.parametrize("kind", ["ssn", "card", "phone"])
def test_integrity_finds_a_kept_column_written_with_decimals(
    tmp_path: Path, kind: str, empty: bool
) -> None:
    column, make = KINDS[kind]
    values = _values(make)
    source = tmp_path / "t.csv"
    _write(source, column, _cells([f"{v}.0" for v in values], empty))
    masked = _masked_by_run(tmp_path, column, "passthrough")

    result = runner.invoke(
        app, ["report", "integrity", str(masked), "--source", str(source), "--json"]
    )

    assert result.exit_code == EXIT_FINDINGS, result.output
    assert column in {f["column"] for f in json.loads(result.stdout)["report"]["residual_pii"]}
    _no_value_in(result.stdout + result.stderr, values, tmp_path)


@pytest.mark.parametrize("empty", [False, True], ids=["full", "one_empty"])
@pytest.mark.parametrize("kind", ["ssn", "card", "phone"])
def test_fit_keeps_no_value_of_a_column_written_with_decimals(
    tmp_path: Path, kind: str, empty: bool
) -> None:
    column, make = KINDS[kind]
    values = _values(make)
    cells = _cells([f"{v}.0" for v in values], empty)

    _fit_column(tmp_path, column, cells)

    _no_value_in((tmp_path / "snapshot.json").read_text(), values, tmp_path)


def _assert_fit_withholds(tmp_path: Path, column: str, cells: list[str], values: list[str]) -> None:
    source = tmp_path / "t.csv"
    _write(source, column, cells)
    out = tmp_path / "snapshot.json"
    for flags in (["--json"], []):
        result = runner.invoke(app, ["fit", "--has-header", str(source), "-o", str(out), *flags])

        assert result.exit_code == 0, result.output
        if flags:
            assert column in json.loads(result.stdout)["redacted_columns"]
        _no_value_in(out.read_text() + result.stdout + result.stderr, values, tmp_path)


# Nine codes with a leading zero and one without, so a column that loses its zeros is mostly
# four-digit numbers that no detector knows.
_ZIPS = [*(f"0{2101 + i * 7}" for i in range(9)), "60614"]


@pytest.mark.parametrize("empty", [False, True], ids=["full", "one_empty"])
@pytest.mark.parametrize(
    "odd", ["{} ", " {}", "\t{}", "+{}", "{}.0", "2134.5"], ids=lambda odd: repr(odd)
)
def test_fit_withholds_a_zip_column_with_one_odd_cell(
    tmp_path: Path, odd: str, empty: bool
) -> None:
    cells = [_ZIPS[i % 10] for i in range(200)]
    cells[3] = odd.format(cells[3])
    if empty:
        cells[7] = ""

    _assert_fit_withholds(tmp_path, "zip", cells, _ZIPS)


@pytest.mark.parametrize("empty", [False, True], ids=["full", "one_empty"])
def test_fit_withholds_phone_numbers_written_with_a_plus(tmp_path: Path, empty: bool) -> None:
    values = _values(
        lambda r: f"+1{r.randint(201, 899)}{r.randint(200, 999)}{r.randint(1000, 9999)}"
    )

    _assert_fit_withholds(
        tmp_path, "phone", _cells(values, empty), [v.removeprefix("+") for v in values]
    )


@pytest.mark.parametrize("digits", [19, 20, 4301])
def test_fit_takes_a_very_long_number(tmp_path: Path, digits: int) -> None:
    value = "9" * digits
    source = tmp_path / "t.csv"
    _write(source, "account", [value, ""])
    out = tmp_path / "snapshot.json"

    result = runner.invoke(app, ["fit", "--has-header", str(source), "-o", str(out)])

    assert result.exit_code == 0, result.output
    _no_value_in(out.read_text() + result.stdout + result.stderr, [value], tmp_path)


# What makes a type guess read the column as something else than the file says.
_ODD_CELLS = {
    "decimal": {3: "12.5"},
    "text": {3: "unknown"},
    "blank": {7: ""},
    "space": {3: " {}"},
    "all": {3: "12.5", 5: "unknown", 7: "", 9: "{} "},
}


@pytest.mark.parametrize("odd", _ODD_CELLS)
@pytest.mark.parametrize("kind", ["ssn", "phone", "card"])
def test_fit_withholds_a_number_column_with_an_odd_cell(
    tmp_path: Path, kind: str, odd: str
) -> None:
    column, make = KINDS[kind]
    values = _values(make)
    cells = _cells(values, empty=False)
    for row, cell in _ODD_CELLS[odd].items():
        cells[row] = cell.format(cells[row])

    _assert_fit_withholds(tmp_path, column, cells, values)


def test_fit_keeps_the_number_type_of_a_column_it_does_not_withhold(tmp_path: Path) -> None:
    cells = [f"{i % 9 + 1}" for i in range(PEOPLE * ROWS_EACH)]
    cells[3] = "12.5"
    column = _fit_column(tmp_path, "amount", cells)
    assert (column["kind"], column["dtype"]) == ("numeric", "float64")


def test_fit_prints_no_cell_in_a_date_warning(tmp_path: Path) -> None:
    # pandas quotes a date cell with an unknown zone in a FutureWarning. No --parse-dates here:
    # the engine's profiler looks for dates in every text column on its own.
    cell = "2014 Jan 9 05:15 FAKE"
    source = tmp_path / "t.csv"
    _write(source, "end", [cell] * 30)

    # pytest records warnings instead of printing them: one recorded here reaches stderr.
    with warnings.catch_warnings(record=True) as seen:
        warnings.simplefilter("always")
        result = runner.invoke(
            app, ["fit", "--has-header", str(source), "-o", str(tmp_path / "s.json")]
        )

    assert result.exit_code == 0, result.output
    assert not [w for w in seen if "FAKE" in str(w.message)]
    assert "FAKE" not in result.output


@pytest.mark.parametrize(
    "extra", [[], ["--parse-dates", "code"], ["--rows", "20"]], ids=["plain", "dates", "sampled"]
)
@pytest.mark.parametrize("other", ["7", "a1"], ids=["numbers", "text"])
def test_fit_reads_a_cell_with_a_very_long_exponent(
    tmp_path: Path, other: str, extra: list[str]
) -> None:
    # pandas can crash on such a cell when it guesses a column type, so the run is a subprocess.
    source = tmp_path / "t.csv"
    _write(source, "code", ["1e2147483648", *([other] * 39)])
    out = tmp_path / "snapshot.json"

    result = subprocess.run(
        [sys.executable, "-m", "decoy", "fit", "--has-header", str(source), "-o", str(out), *extra],
        capture_output=True,
        text=True,
    )

    assert result.returncode == 0, result.returncode
    assert "Traceback" not in result.stderr
    assert "code" in json.loads(out.read_text())["columns"]


def test_sampled_fit_keeps_each_cell_in_its_column(tmp_path: Path) -> None:
    values = _values(KINDS["ssn_zero"][1])
    source = tmp_path / "t.csv"
    records = [f'r{i},"left\r\nright, ""q""",{values[i % PEOPLE]}' for i in range(40)]
    source.write_bytes(("row,note,ssn\n" + "\n".join(records) + "\n").encode())
    out = tmp_path / "snapshot.json"

    result = runner.invoke(
        app, ["fit", "--has-header", str(source), "-o", str(out), "--rows", "20", "--json"]
    )

    assert result.exit_code == 0, result.output
    assert json.loads(result.stdout)["rows_used"] == 20
    columns = json.loads(out.read_text())["columns"]
    assert [(n, c["non_null_count"]) for n, c in columns.items()] == [
        ("row", 20),
        ("note", 20),
        ("ssn", 20),
    ]
    _no_value_in(out.read_text() + result.stdout + result.stderr, values, tmp_path)


@pytest.mark.parametrize("extra", [[], ["--rows", "20"]], ids=["whole", "sampled"])
def test_fit_refuses_a_lone_carriage_return_as_scan_does(tmp_path: Path, extra: list[str]) -> None:
    values = _values(KINDS["ssn_zero"][1])
    source = tmp_path / "t.csv"
    records = [f'r{i},"left\rright",{values[i % PEOPLE]}' for i in range(40)]
    source.write_bytes(("row,note,ssn\n" + "\n".join(records) + "\n").encode())
    out = tmp_path / "snapshot.json"

    result = runner.invoke(
        app, ["fit", "--has-header", str(source), "-o", str(out), "--json", *extra]
    )

    assert result.exit_code == 1, result.output
    assert json.loads(result.stdout)["code"] == "source_file.lone_cr"
    assert not out.exists()
    _no_value_in(result.stdout + result.stderr, values, tmp_path)


@pytest.mark.parametrize(
    "command",
    [["fit", "--has-header"], ["init", "--preset", "generate"]],
    ids=["fit", "--has-header", "init_generate"],
)
def test_fit_refuses_a_first_row_that_looks_like_data(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, command: list[str]
) -> None:
    values = _values(KINDS["ssn_zero"][1])
    source = tmp_path / "t.csv"
    source.write_text("\n".join(values) + "\n", encoding="utf-8")
    monkeypatch.chdir(tmp_path)

    out = ["-o", "out.yaml" if command[0] == "init" else "out.json"]

    result = runner.invoke(app, [*command, str(source), *out])

    assert result.exit_code == 1, result.output
    assert "header row" in " ".join(result.output.split())
    assert [p.name for p in tmp_path.iterdir()] == ["t.csv"]
    _no_value_in(result.stdout + result.stderr, values, tmp_path)


def test_integrity_compares_a_masked_column_by_value_too(tmp_path: Path) -> None:
    source = tmp_path / "t.csv"
    _write(source, "code", ["01", "02"])
    masked = tmp_path / "m.csv"
    _write(masked, "code", ["1", "2"])
    config = tmp_path / "pipeline.yaml"
    config.write_text(
        """version: 2
global_settings: {seed: 1}
sources:
  t: {type: file, format: csv, path: t.csv, has_header: true}
targets:
  t: {type: file, format: csv, path: out/t.csv}
tables:
  - name: t
    columns:
      - {name: row, strategy: passthrough}
      - {name: code, strategy: redact}
""",
        encoding="utf-8",
    )

    result = runner.invoke(
        app,
        [
            *("report", "integrity", str(masked), "--source", str(source)),
            *("--config", str(config), "--allow-source-mismatch", "--json"),
        ],
    )

    assert result.exit_code == EXIT_FINDINGS, result.output
    report = json.loads(result.stdout)["report"]
    (code,) = [f for f in report["policy_validation"] if f["column"] == "code"]
    assert (code["bytes_identical"], code["severity"]) == (True, "fail")
    assert report["fail_count"] == 1
