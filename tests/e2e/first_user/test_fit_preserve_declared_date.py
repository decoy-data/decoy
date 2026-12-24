"""`decoy fit --preserve-date` on a column declared with `--date`.

A `--date` column takes a placeholder date as a `--parse-dates` column does: same snapshot
bytes and same stdout for a file of ISO dates.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pandas as pd
import pytest
from typer.testing import CliRunner, Result

from decoy.__main__ import app

runner = CliRunner()

_FAR = "9999-12-31"
_ROWS = 2000
_ORDINARY_MAX = "2023-12-30"


@pytest.fixture(autouse=True)
def _home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    home = tmp_path / "home"
    monkeypatch.setenv("DECOY_HOME", str(home))
    return home


def _ordinary() -> list[str]:
    return list(pd.date_range("2020-01-01", _ORDINARY_MAX, periods=_ROWS).strftime("%Y-%m-%d"))


def _placed(every: int, value: str, *, start: int = 0) -> list[str]:
    cells = _ordinary()
    for i in range(start, _ROWS, every):
        cells[i] = value
    return cells


def _mixed(*marks: tuple[int, str]) -> list[str]:
    cells = _ordinary()
    for start, value in marks:
        for i in range(start, _ROWS, 4):
            cells[i] = value
    return cells


_ID_FLAGS = ["--integer", "id"]  # `_write`'s key column; `end` is declared per test


def _write(path: Path, cells: list[str]) -> Path:
    pd.DataFrame({"id": range(len(cells)), "end": cells}).to_csv(path, index=False)
    return path


def _fit(src: Path, out: Path, *extra: str) -> Result:
    return runner.invoke(app, ["fit", str(src), "-o", str(out), "--include-values", *extra])


def _preserve(*days: str) -> list[str]:
    return [arg for day in days for arg in ("--preserve-date", f"end={day}")]


_CASES = {
    "far-placeholder": (_placed(4, _FAR), [_FAR]),
    "in-range-placeholder": (_placed(4, "1900-01-01"), ["1900-01-01"]),
    "blank-cells": (_mixed((0, _FAR), (1, "")), [_FAR]),
    "two-placeholders": (_mixed((0, _FAR), (1, "1900-01-01")), [_FAR, "1900-01-01"]),
    "undeclared-far-date": (_mixed((0, _FAR), (1, "1600-01-01")), [_FAR]),
}


@pytest.mark.parametrize("rows", [(), ("--rows", "500")], ids=["whole", "sampled"])
@pytest.mark.parametrize(("cells", "days"), _CASES.values(), ids=_CASES.keys())
def test_preserve_date_accepts_a_declared_date_column(
    tmp_path: Path, cells: list[str], days: list[str], rows: tuple[str, ...]
) -> None:
    src = _write(tmp_path / "t.csv", cells)
    out = tmp_path / "snap.json"
    runs: list[tuple[str, bytes]] = []
    for flag in ("--parse-dates", "--date"):
        result = _fit(src, out, *_ID_FLAGS, flag, "end", *rows, *_preserve(*days))
        assert result.exit_code == 0, result.output
        runs.append((result.stdout, out.read_bytes()))
        out.unlink()
    assert runs[0] == runs[1]


def test_declared_format_column_takes_an_iso_placeholder(tmp_path: Path) -> None:
    cells = pd.to_datetime(pd.Series(_ordinary())).dt.strftime("%m/%d/%Y").tolist()
    for i in range(0, _ROWS, 4):
        cells[i] = "12/31/9999"
    src = _write(tmp_path / "t.csv", cells)
    out = tmp_path / "snap.json"
    result = _fit(src, out, *_ID_FLAGS, "--date", "end=%m/%d/%Y", *_preserve(_FAR))
    assert result.exit_code == 0, result.output
    stats: dict[str, Any] = json.loads(out.read_text(encoding="utf-8"))["columns"]["end"]["stats"]
    assert stats["sentinels"] == [{"date": _FAR, "count": _ROWS // 4}]
    assert stats["max"].startswith(_ORDINARY_MAX)


@pytest.mark.parametrize(
    "declare",
    [[], ["--text", "end"], ["--integer", "end"], ["--decimal", "end=10,2"], ["--date", "other"]],
    ids=["no-flag", "text", "integer", "decimal", "another-date-column"],
)
def test_uncovered_column_is_still_a_usage_error(tmp_path: Path, declare: list[str]) -> None:
    missing = tmp_path / "no-such-file.csv"
    result = _fit(missing, tmp_path / "snap.json", "--json", *declare, *_preserve(_FAR))
    assert result.exit_code == 2, result.output
    doc = json.loads(result.stdout)
    assert doc["code"] == "fit_preserve_date_needs_parse_dates"
    assert doc["error"] == "--preserve-date needs each column named in --parse-dates or --date."


_MARKER_COLUMN = "zzmarkercol"


@pytest.mark.parametrize("output", [[], ["--json"]], ids=["human", "json"])
@pytest.mark.parametrize(
    ("declare", "day", "exit_code", "code"),
    [
        ([], "7777-07-07", 2, "fit_preserve_date_needs_parse_dates"),
        (["--date", _MARKER_COLUMN], "7777-13-45", 1, "fit_preserve_date_invalid"),
    ],
    ids=["usage", "bad-date"],
)
def test_refusals_stay_value_free(
    tmp_path: Path, declare: list[str], day: str, exit_code: int, code: str, output: list[str]
) -> None:
    src = tmp_path / "t.csv"
    src.write_text(f"{_MARKER_COLUMN}\n2024-01-01\n", encoding="utf-8")
    declaration = ["--preserve-date", f"{_MARKER_COLUMN}={day}"]
    result = _fit(src, tmp_path / "snap.json", *declare, *declaration, *output)
    assert result.exit_code == exit_code, result.output
    assert code in result.output
    assert _MARKER_COLUMN not in result.output
    assert day not in result.output
