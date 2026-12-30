"""`decoy fit --preserve-date COLUMN=YYYY-MM-DD` (DATE-RANGE-SENTINEL S8, AT-F2 CLI leg).

The option records the exact count of a declared sentinel date, keeps it out of the ordinary
range and year bins, and the generation column states the same date in `preserve_values`.
"""

from __future__ import annotations

import json
import math
import warnings
from pathlib import Path
from typing import Any

import pandas as pd
import pytest
import yaml
from typer.main import get_command
from typer.testing import CliRunner, Result

from decoy.__main__ import app
from decoy._row_sample import sample_positions
from decoy.cli.exit_codes import EXIT_INPUT, EXIT_USAGE
from decoy.cli.gen import FIT_SAMPLE_SEED

runner = CliRunner()

SENTINEL = "9999-12-31"
_ROWS = 2000
_SENTINEL_EVERY = 4  # a quarter of the rows are the sentinel
_ORDINARY_MAX = "2023-12-30"


def _end_values() -> list[str]:
    ordinary = pd.date_range("2020-01-01", _ORDINARY_MAX, periods=_ROWS).strftime("%Y-%m-%d")
    return [SENTINEL if i % _SENTINEL_EVERY == 0 else ordinary[i] for i in range(_ROWS)]


def _source(tmp_path: Path) -> Path:
    src = tmp_path / "source.csv"
    pd.DataFrame({"id": range(_ROWS), "end": _end_values()}).to_csv(src, index=False)
    return src


def _fit(src: Path, snap: Path, *extra: str) -> Result:
    return runner.invoke(
        app,
        [
            "fit",
            "--has-header",
            str(src),
            "--output",
            str(snap),
            "--parse-dates",
            "end",
            "--include-values",
            *extra,
        ],
    )


def _end_stats(snap: Path) -> dict[str, Any]:
    stats: dict[str, Any] = json.loads(snap.read_text(encoding="utf-8"))["columns"]["end"]["stats"]
    return stats


def _generate(tmp_path: Path, snap: Path, rows: int, declared: list[str]) -> pd.Series:
    out = tmp_path / "synthetic.csv"
    column: dict[str, Any] = {"name": "end", "type": "statistical", "snapshot_file": str(snap)}
    if declared:
        column["preserve_values"] = declared
    cfg = {
        "version": 2,
        "global_settings": {"seed": 7},
        "tables": [{"name": "synthetic", "row_count": rows, "generate_columns": [column]}],
        "targets": {"synthetic": {"type": "file", "format": "csv", "path": str(out)}},
    }
    cfg_path = tmp_path / "gen.yaml"
    cfg_path.write_text(yaml.safe_dump(cfg), encoding="utf-8")
    result = runner.invoke(app, ["run", str(cfg_path)])
    assert result.exit_code == 0, result.output
    return pd.read_csv(out, dtype=str)["end"].str[:10]


def _within_binomial_999(observed: int, n: int, p: float) -> bool:
    spread = 3.3 * math.sqrt(n * p * (1 - p))  # 99.9 percent, two sided
    return abs(observed - n * p) <= spread


class TestPreserveDateRoundTrip:
    def test_default_fit_has_no_sentinel_block(self, tmp_path: Path) -> None:
        snap = tmp_path / "plain.json"
        result = _fit(_source(tmp_path), snap)
        assert result.exit_code == 0, result.output
        assert "sentinels" not in _end_stats(snap)

    def test_fit_counts_the_date_and_generation_keeps_its_rate(self, tmp_path: Path) -> None:
        snap = tmp_path / "snap.json"
        result = _fit(_source(tmp_path), snap, "--preserve-date", f"end={SENTINEL}")
        assert result.exit_code == 0, result.output
        stats = _end_stats(snap)
        assert stats["sentinels"] == [{"date": SENTINEL, "count": _ROWS // _SENTINEL_EVERY}]
        assert stats["max"].startswith(_ORDINARY_MAX)
        assert all(b["end_year"] < 9999 for b in stats["year_bins"])

        generated = _generate(tmp_path, snap, 1000, [SENTINEL])
        hits = int((generated == SENTINEL).sum())
        assert _within_binomial_999(hits, 1000, 1 / _SENTINEL_EVERY)
        assert generated[generated != SENTINEL].max() <= _ORDINARY_MAX

    def test_sampled_csv_counts_the_sample_it_fitted(self, tmp_path: Path) -> None:
        src = _source(tmp_path)
        snap = tmp_path / "sampled.json"
        result = _fit(src, snap, "--rows", "500", "--preserve-date", f"end={SENTINEL}")
        assert result.exit_code == 0, result.output
        kept = sample_positions(_ROWS, 500, FIT_SAMPLE_SEED, keep_order=True)
        values = _end_values()
        expected = sum(1 for i in kept if values[i] == SENTINEL)
        assert 0 < expected < 500
        assert _end_stats(snap)["sentinels"] == [{"date": SENTINEL, "count": expected}]

        generated = _generate(tmp_path, snap, 1000, [SENTINEL])
        hits = int((generated == SENTINEL).sum())
        assert _within_binomial_999(hits, 1000, expected / 500)

    def test_repeated_option_declares_several_dates(self, tmp_path: Path) -> None:
        src = tmp_path / "two.csv"
        values = ["9999-12-31"] * 100 + ["1900-01-01"] * 50
        values += [f"2021-{1 + i % 12:02d}-{1 + i % 27:02d}" for i in range(350)]
        pd.DataFrame({"end": values}).to_csv(src, index=False)
        snap = tmp_path / "two.json"
        result = _fit(
            src, snap, "--preserve-date", "end=9999-12-31", "--preserve-date", "end=1900-01-01"
        )
        assert result.exit_code == 0, result.output
        assert _end_stats(snap)["sentinels"] == [
            {"date": "1900-01-01", "count": 50},
            {"date": "9999-12-31", "count": 100},
        ]
        generated = _generate(tmp_path, snap, 500, ["1900-01-01", "9999-12-31"])
        assert generated[~generated.isin(["1900-01-01", "9999-12-31"])].str[:4].eq("2021").all()

    def test_declaration_splits_at_the_last_equals_sign(self, tmp_path: Path) -> None:
        src = tmp_path / "eq.csv"
        pd.DataFrame({"a=b": ["9999-12-31"] * 40 + ["2022-05-05"] * 60}).to_csv(src, index=False)
        snap = tmp_path / "eq.json"
        result = runner.invoke(
            app,
            [
                *[
                    "fit",
                    "--has-header",
                    str(src),
                    "-o",
                    str(snap),
                    "--parse-dates",
                    "a=b",
                    "--include-values",
                ],
                *["--preserve-date", f"a=b={SENTINEL}"],
            ],
        )
        assert result.exit_code == 0, result.output
        stats = json.loads(snap.read_text(encoding="utf-8"))["columns"]["a=b"]["stats"]
        assert stats["sentinels"] == [{"date": SENTINEL, "count": 40}]


_BAD_DATE = "2024-13-45"
_GHOST = "ghostcol_x7"


class TestPreserveDateRefusals:
    @pytest.mark.parametrize(
        ("declaration", "needle", "exit_code"),
        [
            pytest.param("endx7", "endx7", EXIT_INPUT, id="no_equals"),
            pytest.param("=" + SENTINEL, SENTINEL, EXIT_INPUT, id="no_column"),
            pytest.param("end=", "end=", EXIT_INPUT, id="no_date"),
            pytest.param(f"end={_BAD_DATE}", _BAD_DATE, EXIT_INPUT, id="invalid_date"),
            # A column that `--parse-dates end` does not name is a flag-table refusal (exit 2).
            pytest.param(f"{_GHOST}={SENTINEL}", _GHOST, EXIT_USAGE, id="unknown_column"),
            pytest.param(f"id={SENTINEL}", SENTINEL, EXIT_USAGE, id="not_a_date_column"),
        ],
    )
    def test_bad_declaration_is_value_free_and_writes_nothing(
        self, tmp_path: Path, declaration: str, needle: str, exit_code: int
    ) -> None:
        snap = tmp_path / "refused.json"
        result = _fit(_source(tmp_path), snap, "--preserve-date", declaration)
        assert result.exit_code == exit_code, result.output
        assert needle not in result.output
        assert not snap.exists()
        assert not list(tmp_path.glob("*.json"))

    @pytest.mark.parametrize("declaration", ["endx7", "=" + SENTINEL, "end="])
    def test_malformed_shape_is_refused_before_the_csv_is_read(
        self, tmp_path: Path, declaration: str
    ) -> None:
        result = _fit(_source(tmp_path), tmp_path / "refused.json", "--preserve-date", declaration)
        assert result.exit_code == EXIT_INPUT, result.output
        assert "--preserve-date expects COLUMN=YYYY-MM-DD" in " ".join(result.output.split())

    def test_needs_include_values(self, tmp_path: Path) -> None:
        snap = tmp_path / "refused.json"
        result = runner.invoke(
            app,
            [
                *[
                    "fit",
                    "--has-header",
                    str(_source(tmp_path)),
                    "-o",
                    str(snap),
                    "--parse-dates",
                    "end",
                ],
                *["--preserve-date", f"end={SENTINEL}"],
            ],
        )
        assert result.exit_code == EXIT_USAGE, result.output
        assert "--include-values" in result.output
        assert SENTINEL not in result.output
        assert not snap.exists()

    def test_refused_on_a_dp_fit(self, tmp_path: Path) -> None:
        snap = tmp_path / "refused.json"
        result = runner.invoke(
            app,
            [
                *["fit", "--has-header", str(_source(tmp_path)), "-o", str(snap), "--epsilon", "1"],
                *["--delta", "1e-6", "--dp-number", "id:0:5000"],
                *["--preserve-date", f"end={SENTINEL}"],
            ],
        )
        assert result.exit_code == EXIT_USAGE, result.output
        assert "--preserve-date" in result.output
        assert SENTINEL not in result.output
        assert not snap.exists()


_ODD_CELL = "2014 Jan 9 05:15 FAKE"


class TestDateWarningsStayValueFree:
    """pandas' date parser quotes a cell it cannot place (an unknown zone); it must not print."""

    @pytest.mark.parametrize(
        "extra", [["--include-values", "--preserve-date", "end=2024-02-30"], []]
    )
    def test_cell_text_never_reaches_the_output(self, tmp_path: Path, extra: list[str]) -> None:
        src = tmp_path / "odd.csv"
        src.write_text(f"end\n{_ODD_CELL}\n", encoding="utf-8")
        snap = tmp_path / "snap.json"
        # pytest records warnings instead of printing them, so record them here: any warning that
        # reaches this point would reach stderr in a real run.
        with warnings.catch_warnings(record=True) as seen:
            warnings.simplefilter("always")
            result = runner.invoke(
                app,
                ["fit", "--has-header", str(src), "-o", str(snap), "--parse-dates", "end", *extra],
            )
        assert not [w for w in seen if "FAKE" in str(w.message)]
        assert _ODD_CELL not in result.output
        assert "FAKE" not in result.output
        if extra:
            assert result.exit_code == 1, result.output
            assert not snap.exists()


def test_help_lists_the_option() -> None:
    result = runner.invoke(app, ["fit", "--help"])
    assert result.exit_code == 0 and "--preserve-date" in result.output
    # The option's own help text, read from the option: the width of the screen wraps it.
    options = get_command(app).commands["fit"].params
    [option] = [p for p in options if "--preserve-date" in p.opts]
    assert option.help.startswith("Count one calendar date")
