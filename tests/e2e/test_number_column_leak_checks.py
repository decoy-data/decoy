"""`decoy report integrity` and `decoy fit` on number columns with an empty cell or a zero in front.

The detectors must get each value as the file writes it: not as a decimal, and with its leading
zero. Every value here is made up.
"""

from __future__ import annotations

import json
import random
import re
from collections.abc import Callable
from pathlib import Path

import decoy_engine
import pytest
from typer.testing import CliRunner

from decoy.__main__ import app
from decoy.cli.exit_codes import EXIT_FINDINGS

runner = CliRunner()

# A CSV can hold `123456789.0` as text. Reading it needs an engine newer than 0.28.23; run these
# against such an engine source with `--runxfail`.
_EXPORTED_DECIMALS = pytest.mark.xfail(
    decoy_engine.__version__ == "0.28.23",
    reason="needs an engine that reads `123456789.0` as a whole number",
    strict=True,
)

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
    # counts only where it is not part of a longer number.
    shown = text.replace(str(tmp_path), "")
    forms = {form for v in values for form in (v, v.lstrip("0"))}
    assert not [f for f in forms if re.search(rf"(?<![0-9]){f}(?![0-9])", shown)], "a real value"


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

    result = runner.invoke(app, ["fit", str(source), "-o", str(out), "--json", *rows])

    assert result.exit_code == 0, result.output
    assert column in json.loads(result.stdout)["redacted_columns"]
    _no_value_in(out.read_text() + result.stdout + result.stderr, values, tmp_path)


def _fit_column(tmp_path: Path, column: str, cells: list[str], *flags: str) -> dict:
    source = tmp_path / "t.csv"
    _write(source, column, cells)
    out = tmp_path / "snapshot.json"
    result = runner.invoke(app, ["fit", str(source), "-o", str(out), *flags])
    assert result.exit_code == 0, result.output
    return json.loads(out.read_text())["columns"][column]


@pytest.mark.parametrize(
    "value",
    [
        lambda i: str(i % 9 + 1),  # a small count
        lambda i: str(-(i % 9) - 1),
        lambda i: str(9007199254740993 + 2 * (i % PEOPLE)),  # past 2**53
    ],
    ids=["small", "negative", "large"],
)
def test_fit_reads_a_whole_number_column_alike_with_an_empty_cell(
    tmp_path: Path, value: Callable[[int], str]
) -> None:
    cells = [value(i) for i in range(PEOPLE * ROWS_EACH)]
    full = _fit_column(tmp_path, "amount", cells)
    assert full["dtype"] == "int64"  # a column with no missing cell is read as before
    cells[7] = ""
    holed = _fit_column(tmp_path, "amount", cells)

    assert holed["kind"] == full["kind"]
    assert holed["dtype"].lower() == full["dtype"].lower()
    assert (holed["null_count"], holed["distinct_count"]) == (1, full["distinct_count"])


def test_fit_keeps_a_decimal_column_decimal(tmp_path: Path) -> None:
    cells = [f"{i % 9 + 1}.00" for i in range(PEOPLE * ROWS_EACH)]
    cells[7] = ""
    assert _fit_column(tmp_path, "amount", cells)["dtype"] == "float64"


def test_fit_reads_digits_past_the_integer_range_alike_with_an_empty_cell(tmp_path: Path) -> None:
    cells = [str(10**22 + i % PEOPLE) for i in range(PEOPLE * ROWS_EACH)]
    full = _fit_column(tmp_path, "mrn", cells)
    cells[7] = ""
    holed = _fit_column(tmp_path, "mrn", cells)

    assert (holed["kind"], holed["dtype"]) == (full["kind"], full["dtype"])
    assert (holed["null_count"], holed["distinct_count"]) == (1, full["distinct_count"])


def test_generate_runs_from_a_fit_of_whole_numbers_with_an_empty_cell(tmp_path: Path) -> None:
    cells = [str(i % 9 + 1) for i in range(PEOPLE * ROWS_EACH)]
    cells[7] = ""
    _fit_column(tmp_path, "visits", cells, "--joint", "row,visits", "--fanout", "visits")
    config = tmp_path / "gen.yaml"
    config.write_text(
        """version: 2
global_settings: {seed: 1}
targets:
  t: {type: file, format: csv, path: out/t.csv}
tables:
  - name: t
    row_count: 50
    generate_columns:
      - {name: visits, type: statistical, snapshot_file: snapshot.json}
""",
        encoding="utf-8",
    )
    result = runner.invoke(app, ["run", str(config)])
    assert result.exit_code == 0, result.output
    (made,) = [p for p in (tmp_path / "out").rglob("t.csv") if "current" not in p.parts]
    cells = [c for c in made.read_text().splitlines()[1:] if c not in ("", '""')]
    assert cells and all(c.strip('"').isdigit() for c in cells)


@_EXPORTED_DECIMALS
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


@_EXPORTED_DECIMALS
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
        result = runner.invoke(app, ["fit", str(source), "-o", str(out), *flags])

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
def test_fit_keeps_digits_past_the_integer_range_as_text(tmp_path: Path, digits: int) -> None:
    source = tmp_path / "t.csv"
    _write(source, "account", ["9" * digits, ""])
    out = tmp_path / "snapshot.json"

    result = runner.invoke(app, ["fit", str(source), "-o", str(out)])

    assert result.exit_code == 0, result.output
    assert json.loads(out.read_text())["columns"]["account"]["dtype"] == "object"
