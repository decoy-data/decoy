"""What the engine knows about a file it cannot read reaches the message: two byte order marks,
and the line and lengths of a fixed-width record."""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.e2e.first_mistakes._jobs import DATA_MARKER, both, job, messages, redact

TWO_MARKS = (
    "Table 't': the source file starts with two byte order marks. Save it again as UTF-8. "
    "[csv_malformed]"
)


def test_two_byte_order_marks_are_named(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    data = f"\ufeff\ufeffemail\n{DATA_MARKER}@x.com\n"
    found = both(tmp_path, monkeypatch, caplog, job(), data=data)
    assert messages(found) == [TWO_MARKS]
    assert "two byte order marks" in found["run text"]
    assert (found["validate exit"], found["run exit"]) == ("1", "1")


def _fixed_width(columns: list[dict]) -> dict:
    config = job([redact(c["name"]) for c in columns])
    config["sources"]["t"] = {
        "type": "file",
        "format": "fixed_width",
        "path": "in.csv",
        "layout": {"columns": columns},
    }
    return config


def _column(name: str, start: int, width: int, kind: str = "str") -> dict:
    return {"name": name, "start": start, "width": width, "type": kind}


def test_a_short_fixed_width_line_says_where_and_how_long(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    columns = [_column("code", 0, 4), _column("email", 4, 20)]
    data = f"0001{DATA_MARKER:<20}\n0002short\n"
    found = both(tmp_path, monkeypatch, caplog, _fixed_width(columns), data=data)
    expected = "Table 't', line 2: the line has 9 characters and the layout needs 24."
    assert expected in found["run text"]
    assert expected in found["validate text"]
    assert (found["validate exit"], found["run exit"]) == ("1", "1")
