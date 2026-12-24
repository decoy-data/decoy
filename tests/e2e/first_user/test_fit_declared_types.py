"""`decoy fit` with declared column types: `--integer`, `--decimal`, `--date`, `--text`.

A declared column is read as text and cast by the engine's declared-casting parser. It is never
typed from its cells, and a cell that does not fit stops the fit.
"""

from __future__ import annotations

import json
import random
from collections.abc import Sequence
from decimal import Decimal
from pathlib import Path
from typing import Any

import jsonschema
import pandas as pd
import pytest
from typer.testing import CliRunner, Result

from decoy.__main__ import app
from decoy._row_sample import sample_positions
from decoy.cli.gen import FIT_SAMPLE_SEED
from decoy.cli.gen._scaffold import _sniffed_fit

runner = CliRunner()
_ERROR_SCHEMA = (
    Path(__file__).resolve().parents[3] / "docs" / "schemas" / "decoy-error-v1.schema.json"
)

_ROWS = 120


@pytest.fixture(autouse=True)
def _home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    home = tmp_path / "home"
    monkeypatch.setenv("DECOY_HOME", str(home))
    return home


def _write(path: Path, columns: dict[str, Sequence[str]]) -> Path:
    header = ",".join(columns)
    body = [",".join(cells) for cells in zip(*columns.values(), strict=True)]
    path.write_text("\n".join([header, *body]) + "\n", encoding="utf-8")
    return path


def _fit(src: Path, out: Path, *extra: str) -> Result:
    return runner.invoke(app, ["fit", str(src), "-o", str(out), "--json", *extra])


def _snapshot(src: Path, out: Path, *extra: str) -> dict[str, Any]:
    result = _fit(src, out, *extra)
    assert result.exit_code == 0, result.output
    return json.loads(out.read_text(encoding="utf-8"))


def _mixed_columns(rows: int, *, missing: bool) -> dict[str, list[str]]:
    rng = random.Random(7)
    columns = {
        "n": [str(rng.randrange(-500, 5000)) for _ in range(rows)],
        "amount": [f"{rng.randrange(0, 100_000) / 100:.2f}" for _ in range(rows)],
        "day": [f"20{rng.randrange(10, 24)}-{rng.randrange(1, 13):02d}-{rng.randrange(1, 29):02d}"
                for _ in range(rows)],
        "state": [rng.choice(["CA", "NY", "TX"]) for _ in range(rows)],
    }  # fmt: skip
    if missing:
        for offset, cells in enumerate(columns.values()):
            for i in range(offset, rows, 9):
                cells[i] = ""
    return columns


_ALL_DECLARED = [
    *["--integer", "n", "--decimal", "amount=10,2"],
    *["--date", "day", "--text", "state"],
]


def test_long_decimal_reads_the_correctly_rounded_value(tmp_path: Path) -> None:
    from decoy_engine import distribution_snapshot_document

    big = [f"{1000 + i}.25" for i in range(_ROWS - 1)] + ["6129548024747903.49"]
    rates = [f"0.0{i:03d}1234567" for i in range(_ROWS - 1)] + ["0.00933874216477439"]
    src = _write(tmp_path / "t.csv", {"d": big, "r": rates})
    declared = _snapshot(
        src,
        tmp_path / "declared.json",
        *["--include-values", "--decimal", "d=38,2", "--decimal", "r=38,18"],
    )
    exact = pd.DataFrame({c: [float(Decimal(x)) for x in cells]
                          for c, cells in (("d", big), ("r", rates))})  # fmt: skip
    expected = distribution_snapshot_document(exact, source_label="t.csv", include_values=True)
    for column in ("d", "r"):
        got = declared["columns"][column]["stats"]
        assert (
            got["quantile_grid"]["values"]
            == (expected["columns"][column]["stats"]["quantile_grid"]["values"])
        )
    # `max` holds the unrounded double under --include-values.
    assert declared["columns"]["d"]["stats"]["max"] == 6129548024747903.0


def test_fifteen_digit_decimals_match_the_default_parser(tmp_path: Path) -> None:
    from decoy_engine import distribution_snapshot_document

    rng = random.Random(3)
    cells: list[str] = []
    for i in range(_ROWS):
        digits = "".join(rng.choice("123456789") for _ in range(15))
        if i % 3 == 0:  # leading zeros after the point count as digit characters
            cells.append("0.000000" + digits[:8])
        elif i % 3 == 1:
            cells.append(f"-{digits[:7]}.{digits[7:]}")
        else:
            cells.append(f"{digits[:3]}.{digits[3:]}")
    assert all(len(c.replace("-", "").replace(".", "")) == 15 for c in cells)
    src = _write(tmp_path / "t.csv", {"d": cells})
    # The setup read takes no `--include-values`, so its parser is run here directly.
    typed = distribution_snapshot_document(
        pd.read_csv(src), source_label="t.csv", include_values=True
    )
    declared = _snapshot(
        src, tmp_path / "declared.json", "--include-values", "--decimal", "d=38,18"
    )
    assert declared == json.loads(json.dumps(typed))


def test_declared_fit_is_deterministic_under_rows(tmp_path: Path) -> None:
    src = _write(tmp_path / "t.csv", _mixed_columns(500, missing=True))
    first, second = tmp_path / "a.json", tmp_path / "b.json"
    declared = _snapshot(src, first, "--rows", "50", *_ALL_DECLARED)
    _snapshot(src, second, "--rows", "50", *_ALL_DECLARED)
    assert first.read_bytes() == second.read_bytes()
    # The setup read samples the same rows. It does not parse dates, so `day` is left out.
    setup = _sniffed_fit(src, 50).snapshot["columns"]
    for name in ("n", "amount", "state"):
        assert declared["columns"][name] == json.loads(json.dumps(setup[name]))


def test_text_declaration_keeps_leading_zeros(tmp_path: Path) -> None:
    src = _write(tmp_path / "t.csv", {"zip": ["00501", "02138", "10001"] * 40})
    as_text = _snapshot(src, tmp_path / "text.json", "--text", "zip")
    # The setup read keeps a zero-padded column a code.
    assert as_text == json.loads(json.dumps(_sniffed_fit(src, 1000).snapshot))
    assert as_text["columns"]["zip"]["kind"] != "numeric"
    as_number = _snapshot(src, tmp_path / "int.json", "--integer", "zip")
    assert as_number["columns"]["zip"]["kind"] == "numeric"


_BAD_CELLS = [
    ("--integer", "c", "1.0", "declared_integer_invalid"),
    ("--decimal", "c=10,2", "word", "declared_decimal_invalid"),
    ("--decimal", "c=10,2", "12.345", "declared_decimal_precision_loss"),
    ("--date", "c", "2026-02-30", "declared_date_invalid"),
]


def _good_cell(flag: str) -> str:
    return "2026-02-01" if flag == "--date" else "12"


def _refused(src: Path, out: Path, *extra: str) -> dict[str, Any]:
    result = _fit(src, out, *extra)
    assert result.exit_code == 1, result.output
    doc = json.loads(result.stdout)
    assert doc["code"] == "fit_declared_cell_invalid"
    return doc


@pytest.mark.parametrize(("flag", "operand", "bad", "reason"), _BAD_CELLS)
def test_bad_cell_is_refused_not_widened(
    tmp_path: Path, flag: str, operand: str, bad: str, reason: str
) -> None:
    cells = [_good_cell(flag)] * 30
    cells[6] = cells[20] = bad
    src = _write(tmp_path / "t.csv", {"c": cells})
    missing = tmp_path / "new.json"
    existing = tmp_path / "old.json"
    existing.write_text("kept", encoding="utf-8")

    doc = _refused(src, missing, flag, operand)
    _refused(src, existing, flag, operand)

    assert (doc["flag"], doc["position"]) == (flag, 1)
    assert (doc["invalid_cells"], doc["first_row"], doc["reason"]) == (2, 7, reason)
    assert doc["error"] == f"{flag} column 1 (c) has cells that do not fit its declared type."
    assert doc["hint"] == "fix the cells, or declare the column with --text."
    assert not missing.exists()
    assert existing.read_text(encoding="utf-8") == "kept"


def test_a_bad_cell_is_reported_by_its_record_number_under_rows(tmp_path: Path) -> None:
    sampled = [int(p) for p in sample_positions(500, 50, FIT_SAMPLE_SEED, keep_order=True)]
    cells = ["12"] * 500
    cells[sampled[10]] = "word"
    src = _write(tmp_path / "t.csv", {"c": cells})
    doc = _refused(src, tmp_path / "s.json", "--rows", "50", "--integer", "c")
    assert doc["first_row"] == sampled[10] + 1
    assert doc["invalid_cells"] == 1


def test_a_bad_cell_outside_the_sample_is_not_seen(tmp_path: Path) -> None:
    sampled = set(sample_positions(500, 50, FIT_SAMPLE_SEED, keep_order=True).tolist())
    cells = ["12"] * 500
    cells[next(i for i in range(500) if i not in sampled)] = "word"
    src = _write(tmp_path / "t.csv", {"c": cells})
    _snapshot(src, tmp_path / "s.json", "--rows", "50", "--integer", "c")


@pytest.mark.parametrize(
    ("flag", "operand"),
    [("--integer", "gone"), ("--decimal", "gone=5,2"), ("--date", "gone"), ("--text", "gone")],
)
def test_declared_column_missing_from_csv(tmp_path: Path, flag: str, operand: str) -> None:
    src = _write(tmp_path / "t.csv", {"c": ["1", "2"]})
    other = "also" + operand[len("gone") :]
    result = _fit(src, tmp_path / "s.json", flag, operand, flag, other, "--integer", "c")
    assert result.exit_code == 1, result.output
    doc = json.loads(result.stdout)
    assert doc["code"] == "fit_declared_column_missing"
    assert (doc["flag"], doc["position"], doc["missing_count"]) == (flag, 1, 2)
    assert doc["error"] == f"{flag} column 1 is not in the CSV."


def test_declared_column_is_not_inferred(tmp_path: Path) -> None:
    src = _write(tmp_path / "t.csv", {"n": [str(i) for i in range(_ROWS)],
                                      "c": ["03/04/2026"] * _ROWS})  # fmt: skip
    snapshot = _snapshot(
        src,
        tmp_path / "s.json",
        *["--include-values", "--text", "n", "--date", "c=%m/%d/%Y"],
    )
    number, day = snapshot["columns"]["n"], snapshot["columns"]["c"]
    assert number["kind"] in ("categorical", "freetext")
    assert number["dtype"] == "object"
    assert day["stats"]["min"].startswith("2026-03-04")


_MARKER_CELL = "MARKERcell"
# Not a bare word, so no refusal may show it.
_MARKER_COLUMN = "MARKER column"


@pytest.mark.parametrize(
    "mode", [[], ["--json"], ["--verbose"]], ids=["default", "json", "verbose"]
)
def test_no_cell_or_name_in_any_output(tmp_path: Path, mode: list[str]) -> None:
    cells = ["12"] * 30
    cells[6] = cells[7] = cells[8] = _MARKER_CELL
    src = _write(tmp_path / "t.csv", {_MARKER_COLUMN: cells})
    result = runner.invoke(
        app, ["fit", str(src), "-o", str(tmp_path / "s.json"), "--integer", _MARKER_COLUMN, *mode]
    )
    assert result.exit_code == 1, result.output
    for stream in (result.stdout, result.stderr):
        assert _MARKER_CELL not in stream
        assert _MARKER_COLUMN not in stream
    if "--json" not in mode:
        assert "fit_declared_cell_invalid" in result.stderr
        return
    doc = json.loads(result.stdout)
    schema = json.loads(_ERROR_SCHEMA.read_text(encoding="utf-8"))
    jsonschema.validate(doc, schema)
    assert doc["reason"] not in doc["error"]
    assert {ch for ch in doc["error"] if ch.isdigit()} == {"1"}  # the position only


@pytest.mark.parametrize("day", ["9999-12-31", "1600-01-01"])
def test_far_date_is_a_date(tmp_path: Path, day: str) -> None:
    src = _write(tmp_path / "t.csv", {"end": ["2024-05-01"] * 20 + [day] * 20})
    snapshot = _snapshot(src, tmp_path / "s.json", "--date", "end")
    assert snapshot["columns"]["end"]["kind"] == "datetime"


@pytest.mark.parametrize(
    ("day", "dtype"),
    [
        ("1677-09-22", "datetime64[ns]"),
        ("2262-04-11", "datetime64[ns]"),
        ("1677-09-21", "object"),
        ("2262-04-12", "object"),
    ],
)
def test_the_edge_days_of_the_timestamp_range(tmp_path: Path, day: str, dtype: str) -> None:
    src = _write(tmp_path / "t.csv", {"end": ["2024-05-01"] * 20 + [day] * 20})
    snapshot = _snapshot(src, tmp_path / "s.json", "--date", "end")
    assert snapshot["columns"]["end"]["dtype"] == dtype
    assert snapshot["columns"]["end"]["kind"] == "datetime"
