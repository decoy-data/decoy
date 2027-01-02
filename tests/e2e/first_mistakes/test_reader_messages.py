"""What the engine knows about a file it cannot read reaches the message: two byte order marks,
and the line and lengths of a fixed-width record."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from decoy.__main__ import app
from tests.e2e.first_mistakes._jobs import DATA_MARKER, both, job, messages, redact, runner

TWO_MARKS = "the file starts with two byte order marks; save it again as UTF-8"


def _marked(tmp_path: Path) -> Path:
    path = tmp_path / "marked.csv"
    path.write_text(f"\ufeff\ufeffemail\n{DATA_MARKER}@x.com\n")
    return path


def test_two_byte_order_marks_are_named_by_validate_and_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    data = f"\ufeff\ufeffemail\n{DATA_MARKER}@x.com\n"
    found = both(tmp_path, monkeypatch, caplog, job(), data=data)
    assert messages(found) == [f"csv_malformed: source t ({TWO_MARKS})"]
    assert TWO_MARKS in found["run text"]
    assert (found["validate exit"], found["run exit"]) == ("1", "1")


def test_two_byte_order_marks_are_named_by_fit(tmp_path: Path) -> None:
    out = tmp_path / "snap.json"
    args = ["fit", "--has-header", str(_marked(tmp_path)), "-o", str(out), "--json"]
    result = runner.invoke(app, args)
    payload = json.loads(result.stdout)
    assert (result.exit_code, payload["code"]) == (1, "csv_malformed"), result.output
    assert TWO_MARKS in payload["error"]
    assert DATA_MARKER not in result.output and not out.exists()


def test_two_byte_order_marks_are_named_by_scan(tmp_path: Path) -> None:
    result = runner.invoke(app, ["scan", str(_marked(tmp_path)), "--has-header", "--json"])
    assert result.exit_code == 1, result.output
    assert TWO_MARKS in " ".join(result.output.split())
    assert DATA_MARKER not in result.output


def test_fit_refuses_a_short_row_of_a_file_with_a_header(tmp_path: Path) -> None:
    src, out = tmp_path / "in.csv", tmp_path / "snap.json"
    src.write_text(f"a,b\n1,2\n{DATA_MARKER}\n")
    result = runner.invoke(app, ["fit", "--has-header", str(src), "-o", str(out), "--json"])
    assert result.exit_code == 1, result.output
    assert json.loads(result.stdout)["code"] == "source_file.column_count_mismatch"
    assert DATA_MARKER not in result.output and not out.exists()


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


def test_a_fixed_width_line_that_is_too_long_says_where_and_how_long(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    config = _fixed_width([_column("code", 0, 4), _column("email", 4, 20)])
    config["sources"]["t"]["layout"]["exact_record_width"] = True
    data = f"0001{DATA_MARKER:<20}\n0002{DATA_MARKER:<20}xx\n"
    found = both(tmp_path, monkeypatch, caplog, config, data=data)
    expected = (
        "Table 't', line 2: the line has 26 characters and the layout allows 24. Remove the extra "
        "characters, or correct the widths in `layout`. [fixed_width_record_overlong]"
    )
    assert messages(found) == [expected]
    assert expected in found["run text"]
    assert (found["validate exit"], found["run exit"]) == ("1", "1")
