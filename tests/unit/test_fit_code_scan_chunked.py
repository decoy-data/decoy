"""The zero-padded code scan of `decoy fit` reads in chunks and never holds the file's text.

A whole-file text read makes one Python string per cell, which is over 4 GiB for 1M rows of 80
integer columns. The scan keeps two flags per column across chunks instead.
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd
import pytest

from decoy.cli.gen import _fit


def _chunks(frame: pd.DataFrame, size: int) -> list[pd.DataFrame]:
    return [frame.iloc[i : i + size] for i in range(0, len(frame), size)]


def test_the_text_read_is_chunked(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    src = tmp_path / "zip.csv"
    pd.DataFrame({"zip": ["00501", "02138"] * 30, "n": range(60)}).to_csv(src, index=False)
    calls: list[dict[str, object]] = []
    real = _fit.read_fit_csv

    def spy(source: object, **kwargs: object) -> object:
        calls.append(kwargs)
        return real(source, **kwargs)

    monkeypatch.setattr(_fit, "read_fit_csv", spy)
    _fit.fit_exact_snapshot(src, row_limit=1000)

    # The row-count pass also reads text, but only the first column. The code scan and the read of
    # the code columns see every column, so they must not return a whole frame.
    scans = [c for c in calls if "nrows" not in c and "columns" not in c]
    assert len(scans) == 2
    for scan in scans:
        chunksize = scan.get("chunksize")
        assert isinstance(chunksize, int)
        assert chunksize > 0


@pytest.mark.parametrize("size", [1, 2, 3, 100])
def test_flags_carry_across_chunk_boundaries(size: int) -> None:
    frame = pd.DataFrame(
        {
            "late_zero": ["10", "11", "12", "00501", "13"],  # the zero shows up in a later chunk
            "late_letter": ["01", "02", "03", "04", "0x"],  # the non-digit shows up late
            "blank_then_code": [None, None, None, "007", None],
            "all_blank": [None] * 5,
            "no_zero": ["1", "2", "3", "4", "5"],
        },
        dtype=object,
    )
    found = _fit._zero_padded_code_columns(iter(_chunks(frame, size)), parse_dates=())
    assert found == ["late_zero", "blank_then_code"]


def test_parse_dates_columns_are_left_to_the_date_parse() -> None:
    frame = pd.DataFrame({"d": ["0101", "0202"], "z": ["00501", "02138"]}, dtype=object)
    assert _fit._zero_padded_code_columns(iter([frame]), parse_dates=["d"]) == ["z"]
