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

import pandas as pd
import pytest
from typer.testing import CliRunner

from decoy.__main__ import app

runner = CliRunner()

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


def _fit(src: Path, out: Path, *extra: str) -> Any:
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


@pytest.mark.parametrize("missing", [False, True])
def test_declared_columns_match_todays_snapshot(tmp_path: Path, missing: bool) -> None:
    src = _write(tmp_path / "t.csv", _mixed_columns(_ROWS, missing=missing))
    today = _snapshot(src, tmp_path / "today.json", "--parse-dates", "day")
    declared = _snapshot(src, tmp_path / "declared.json", *_ALL_DECLARED)
    assert declared == today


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


def test_fifteen_digit_decimals_match_todays_snapshot(tmp_path: Path) -> None:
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
    today = _snapshot(src, tmp_path / "today.json", "--include-values")
    declared = _snapshot(
        src, tmp_path / "declared.json", "--include-values", "--decimal", "d=38,18"
    )
    assert declared == today
