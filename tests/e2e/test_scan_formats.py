"""SP-16: scan parquet + fixed-width format dispatch.

Tests run BEFORE the implementation so they fail first (TDD requirement).

Assertions:
B1. scan reads a parquet fixture and produces a valid scan profile.
B2. scan reads a fixed-width fixture WITH a layout spec.
B3. scan fixed-width WITHOUT a layout fails closed with a clear error.
B4. --format parquet flag dispatches to the parquet loader.
B5. --format delimited (explicit) still works (delimited is the zero-config default).
B6. Extension-based detection: .parquet extension uses parquet loader without --format.
"""

from __future__ import annotations

import json as _json
from pathlib import Path

import pandas as pd
import pytest
import yaml
from typer.testing import CliRunner

from decoy.__main__ import app

runner = CliRunner()


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture
def parquet_fixture(tmp_path: Path) -> Path:
    """A small parquet file with PII-ish columns for scan analysis."""
    path = tmp_path / "members.parquet"
    pd.DataFrame(
        {
            "member_id": ["M1", "M2", "M3"],
            "first_name": ["Alice", "Bob", "Carol"],
            "email": ["alice@example.com", "bob@example.com", "carol@example.com"],
            "dob": ["1980-01-01", "1990-06-15", "1975-03-22"],
        }
    ).to_parquet(path, index=False)
    return path


@pytest.fixture
def fwf_fixture(tmp_path: Path) -> tuple[Path, Path]:
    """A fixed-width file and its layout YAML.

    Layout:
      member_id : cols 0-4   (width 4, 0-indexed start, exclusive end = 4)
      first_name: cols 4-14  (width 10)
      email     : cols 14-34 (width 20)
    """
    fwf_path = tmp_path / "members.fwf"
    # Write fixed-width lines (right-padded with spaces)
    lines = [
        "M001Alice     alice@example.com   ",
        "M002Bob       bob@example.com     ",
        "M003Carol     carol@example.com   ",
    ]
    fwf_path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    layout_path = tmp_path / "layout.yaml"
    layout = {
        "columns": [
            {"name": "member_id", "start": 0, "width": 4},
            {"name": "first_name", "start": 4, "width": 10},
            {"name": "email", "start": 14, "width": 20},
        ]
    }
    layout_path.write_text(yaml.dump(layout), encoding="utf-8")
    return fwf_path, layout_path


# ---------------------------------------------------------------------------
# B1. Parquet fixture -> valid scan profile
# ---------------------------------------------------------------------------


def test_scan_reads_parquet_fixture(parquet_fixture: Path, tmp_path: Path):
    """B1: scan on a .parquet file produces a valid scan profile JSON."""
    out = tmp_path / "scan.json"
    result = runner.invoke(
        app,
        ["scan", str(parquet_fixture), "--output", str(out)],
    )
    assert result.exit_code == 0, f"exit={result.exit_code}\n{result.output}"
    assert out.exists(), "Expected scan output file to be written"
    payload = _json.loads(out.read_text())["tables"][0]
    assert payload["row_count"] == 3
    field_names = [f["name"] for f in payload["fields"]]
    assert "email" in field_names, f"Expected 'email' in fields. Got: {field_names}"
    assert payload["name"] == "members"


def test_scan_parquet_json_output(parquet_fixture: Path):
    """B1 extension: parquet with --json emits a structured envelope."""
    result = runner.invoke(
        app,
        ["scan", str(parquet_fixture), "--json"],
    )
    assert result.exit_code == 0, f"exit={result.exit_code}\n{result.output}"
    payload = _json.loads(result.stdout)
    assert payload["command"] == "scan"
    assert payload["status"] == "ok"
    assert payload["row_count"] == 3


# ---------------------------------------------------------------------------
# B2. Fixed-width WITH layout -> valid scan profile
# ---------------------------------------------------------------------------


def test_scan_reads_fixed_width_with_layout(fwf_fixture: tuple[Path, Path], tmp_path: Path):
    """B2: scan on a fixed-width file with --layout produces a valid scan profile."""
    fwf_path, layout_path = fwf_fixture
    out = tmp_path / "scan.json"
    result = runner.invoke(
        app,
        [
            "scan",
            str(fwf_path),
            "--layout",
            str(layout_path),
            "--output",
            str(out),
        ],
    )
    assert result.exit_code == 0, f"exit={result.exit_code}\n{result.output}"
    assert out.exists()
    payload = _json.loads(out.read_text())["tables"][0]
    assert payload["row_count"] == 3
    field_names = [f["name"] for f in payload["fields"]]
    assert "member_id" in field_names, f"Got field names: {field_names}"
    assert "first_name" in field_names
    assert "email" in field_names


def test_scan_fixed_width_json_output(fwf_fixture: tuple[Path, Path]):
    """B2 extension: fixed-width + layout with --json emits a valid envelope."""
    fwf_path, layout_path = fwf_fixture
    result = runner.invoke(
        app,
        [
            "scan",
            str(fwf_path),
            "--layout",
            str(layout_path),
            "--json",
        ],
    )
    assert result.exit_code == 0, f"exit={result.exit_code}\n{result.output}"
    payload = _json.loads(result.stdout)
    assert payload["status"] == "ok"
    assert payload["row_count"] == 3


# ---------------------------------------------------------------------------
# B3. Fixed-width WITHOUT layout -> fail closed with clear error
# ---------------------------------------------------------------------------


def test_scan_fixed_width_without_layout_fails_closed(fwf_fixture: tuple[Path, Path]):
    """B3: a fixed-width file WITHOUT --layout must fail closed with a clear error.

    Column boundaries are ambiguous without a layout spec; guessing would produce
    silently wrong profiles. The CLI must reject this with a typed, actionable error.
    """
    fwf_path, _layout_path = fwf_fixture
    # Pass --format fixed-width but NO --layout
    result = runner.invoke(
        app,
        ["scan", str(fwf_path), "--format", "fixed-width"],
    )
    assert result.exit_code != 0, (
        "Expected non-zero exit when --format fixed-width is used without --layout. "
        f"Got exit {result.exit_code}. output: {result.output}"
    )
    combined = result.output + (str(result.exception) if result.exception else "")
    assert "layout" in combined.lower(), f"Expected 'layout' in error message. Got: {combined}"


def test_scan_fwf_extension_without_layout_fails_closed(tmp_path: Path):
    """B3 extension: a .fwf extension file without --layout also fails closed.

    Extension-based detection must not silently fall back to CSV guessing.
    """
    fwf_path = tmp_path / "data.fwf"
    fwf_path.write_text("M001Alice     \nM002Bob       \n", encoding="utf-8")

    result = runner.invoke(app, ["scan", str(fwf_path)])
    assert result.exit_code != 0, (
        "Expected non-zero exit when .fwf file has no --layout. "
        f"Got exit {result.exit_code}. output: {result.output}"
    )
    combined = result.output + (str(result.exception) if result.exception else "")
    assert "layout" in combined.lower(), f"Expected 'layout' mention in error. Got: {combined}"


# ---------------------------------------------------------------------------
# B4. --format parquet flag dispatches to parquet loader
# ---------------------------------------------------------------------------


def test_scan_explicit_format_parquet(parquet_fixture: Path, tmp_path: Path):
    """B4: --format parquet explicitly selects the parquet loader (overrides extension)."""
    out = tmp_path / "scan.json"
    result = runner.invoke(
        app,
        [
            "scan",
            str(parquet_fixture),
            "--format",
            "parquet",
            "--output",
            str(out),
        ],
    )
    assert result.exit_code == 0, f"exit={result.exit_code}\n{result.output}"
    payload = _json.loads(out.read_text())["tables"][0]
    assert payload["row_count"] == 3


# ---------------------------------------------------------------------------
# B5. --format delimited (explicit) still works
# ---------------------------------------------------------------------------


def test_scan_explicit_format_delimited(tmp_path: Path):
    """B5: --format delimited explicitly selects CSV loader (default stays working)."""
    csv_path = tmp_path / "data.csv"
    pd.DataFrame({"a": [1, 2, 3], "b": ["x", "y", "z"]}).to_csv(csv_path, index=False)
    out = tmp_path / "scan.json"

    result = runner.invoke(
        app,
        [
            "scan",
            str(csv_path),
            "--has-header",
            "--format",
            "delimited",
            "--output",
            str(out),
        ],
    )
    assert result.exit_code == 0, f"exit={result.exit_code}\n{result.output}"
    payload = _json.loads(out.read_text())["tables"][0]
    assert payload["row_count"] == 3


# ---------------------------------------------------------------------------
# B6. Extension-based detection for parquet
# ---------------------------------------------------------------------------


def test_scan_parquet_extension_auto_detects(parquet_fixture: Path, tmp_path: Path):
    """B6: .parquet extension triggers parquet loader without needing --format parquet."""
    out = tmp_path / "scan.json"
    # No --format flag -- extension should be enough
    result = runner.invoke(
        app,
        ["scan", str(parquet_fixture), "--output", str(out)],
    )
    assert result.exit_code == 0, f"exit={result.exit_code}\n{result.output}"
    payload = _json.loads(out.read_text())["tables"][0]
    assert payload["row_count"] == 3


# ---------------------------------------------------------------------------
# C-series: malformed layout -> EXIT 1 (usage) with actionable message
# ---------------------------------------------------------------------------


@pytest.fixture
def fwf_data(tmp_path: Path) -> Path:
    """A minimal fixed-width data file for malformed-layout tests."""
    path = tmp_path / "data.fwf"
    path.write_text("M001Alice     alice@example.com   \n", encoding="utf-8")
    return path


def test_malformed_layout_missing_width_exits_usage(fwf_data: Path, tmp_path: Path):
    """C1: A layout column missing 'width' must exit 1 (usage) with an actionable message.

    'width' is required for fixed-width parsing; a missing key must name the
    offending column and key, not bubble up a raw KeyError.
    """
    layout_path = tmp_path / "layout_no_width.yaml"
    layout_path.write_text(
        yaml.dump({"columns": [{"name": "member_id", "start": 0}]}),
        encoding="utf-8",
    )
    result = runner.invoke(
        app,
        ["scan", str(fwf_data), "--layout", str(layout_path)],
    )
    assert result.exit_code == 1, (
        f"Expected exit 1 (usage) for missing 'width', got {result.exit_code}.\n{result.output}"
    )
    combined = result.output + (str(result.exception) if result.exception else "")
    assert "width" in combined.lower(), f"Expected 'width' named in error. Got: {combined}"
    assert "column" in combined.lower(), f"Expected 'column' referenced in error. Got: {combined}"


def test_malformed_layout_non_int_width_exits_usage(fwf_data: Path, tmp_path: Path):
    """C2: A layout column with width: 'abc' must exit 1 (usage) with an actionable message.

    Non-integer 'width' must produce a clean error, not a raw ValueError from int().
    """
    layout_path = tmp_path / "layout_bad_width.yaml"
    layout_path.write_text(
        yaml.dump({"columns": [{"name": "member_id", "start": 0, "width": "abc"}]}),
        encoding="utf-8",
    )
    result = runner.invoke(
        app,
        ["scan", str(fwf_data), "--layout", str(layout_path)],
    )
    assert result.exit_code == 1, (
        f"Expected exit 1 (usage) for non-integer 'width', got {result.exit_code}.\n{result.output}"
    )
    combined = result.output + (str(result.exception) if result.exception else "")
    assert "width" in combined.lower(), f"Expected 'width' named in error. Got: {combined}"
    assert "integer" in combined.lower() or "int" in combined.lower(), (
        f"Expected 'integer'/'int' hint in error. Got: {combined}"
    )


def test_malformed_layout_columns_is_string_exits_usage(fwf_data: Path, tmp_path: Path):
    """C3: columns: 'id,name' (a string) must exit 1 (usage) with an actionable message.

    Passing a scalar instead of a list for 'columns' must name the problem and
    expected type, not surface a raw 'string indices must be integers' traceback.
    """
    layout_path = tmp_path / "layout_columns_str.yaml"
    layout_path.write_text(
        yaml.dump({"columns": "id,name"}),
        encoding="utf-8",
    )
    result = runner.invoke(
        app,
        ["scan", str(fwf_data), "--layout", str(layout_path)],
    )
    assert result.exit_code == 1, (
        f"Expected exit 1 (usage) for columns as string, got {result.exit_code}.\n{result.output}"
    )
    combined = result.output + (str(result.exception) if result.exception else "")
    assert "columns" in combined.lower() or "list" in combined.lower(), (
        f"Expected 'columns' or 'list' in error. Got: {combined}"
    )


def test_malformed_layout_empty_file_exits_usage(fwf_data: Path, tmp_path: Path):
    """C4: An empty/garbage layout file must exit 1 (usage) with an actionable message.

    An empty YAML file parses as None; the validator must catch this and give a
    clear directive rather than surfacing an AttributeError.
    """
    layout_path = tmp_path / "layout_empty.yaml"
    layout_path.write_text("", encoding="utf-8")
    result = runner.invoke(
        app,
        ["scan", str(fwf_data), "--layout", str(layout_path)],
    )
    assert result.exit_code == 1, (
        f"Expected exit 1 (usage) for empty layout, got {result.exit_code}.\n{result.output}"
    )
    combined = result.output + (str(result.exception) if result.exception else "")
    assert any(kw in combined.lower() for kw in ("columns", "mapping", "layout")), (
        f"Expected actionable keyword in error. Got: {combined}"
    )


# ---------------------------------------------------------------------------
# B2b. `exact_record_width` of a layout file reaches the scan


def _gap_fixture(tmp_path: Path, exact: object = "unset") -> tuple[Path, Path]:
    """A file with a character in the gap between two columns, and its layout file."""
    data = tmp_path / "gap.fwf"
    data.write_text("M001 Alice\nM002XBob  \n", encoding="utf-8")
    layout: dict = {
        "columns": [
            {"name": "member_id", "start": 0, "width": 4},
            {"name": "first_name", "start": 5, "width": 5},
        ]
    }
    if exact != "unset":
        layout["exact_record_width"] = exact
    path = tmp_path / "gap-layout.yaml"
    path.write_text(yaml.dump(layout), encoding="utf-8")
    return data, path


# The table of a scan is named from the file the user typed, so the display rule withholds it.
GAP_SAID = (
    "Table '<withheld>', line 2: a character that is not a space is before the first column, between "
    "two columns or after the last one. Fix the line, declare the field as a column in "
    "`layout`, or set `exact_record_width: false` in `layout`."
)
BYTES_SAID = (
    "line 2: every line has the same length in bytes but not in characters, so the file may be "
    "laid out by byte positions. `start` and `width` in `layout` count characters."
)


def _bytes_fixture(tmp_path: Path) -> tuple[Path, Path]:
    """Two lines of ten bytes each, of ten and nine characters."""
    data = tmp_path / "bytes.fwf"
    data.write_text("0001abcde \n0002abcd\u00e9\n", encoding="utf-8")
    layout = tmp_path / "bytes-layout.yaml"
    layout.write_text(
        yaml.dump(
            {
                "columns": [
                    {"name": "code", "start": 0, "width": 4},
                    {"name": "text", "start": 4, "width": 5},
                ]
            }
        ),
        encoding="utf-8",
    )
    return data, layout


def test_scan_says_where_the_text_in_a_gap_is_and_exits_1(tmp_path: Path) -> None:
    data, layout = _gap_fixture(tmp_path)
    args = ["scan", str(data), "--layout", str(layout)]

    human = runner.invoke(app, args)
    machine = runner.invoke(app, [*args, "--json"])

    assert (human.exit_code, machine.exit_code) == (1, 1), human.output + machine.output
    assert GAP_SAID in " ".join(human.output.split())
    payload = _json.loads(machine.stdout)
    assert payload["code"] == "fixed_width_outside_columns_not_blank"
    assert GAP_SAID in payload["error"]


def test_scan_says_a_file_may_be_laid_out_by_bytes_and_exits_1(tmp_path: Path) -> None:
    data, layout = _bytes_fixture(tmp_path)
    args = ["scan", str(data), "--layout", str(layout)]

    human = runner.invoke(app, args)
    machine = runner.invoke(app, [*args, "--json"])

    assert (human.exit_code, machine.exit_code) == (1, 1), human.output + machine.output
    assert BYTES_SAID in " ".join(human.output.split())
    payload = _json.loads(machine.stdout)
    assert payload["code"] == "fixed_width_byte_positions"
    assert BYTES_SAID in payload["error"]


def test_init_says_the_same_for_both_framing_errors(tmp_path: Path) -> None:
    for data, layout in (_gap_fixture(tmp_path), _bytes_fixture(tmp_path)):
        result = runner.invoke(
            app,
            ["init", str(data), "--layout", str(layout), "-o", str(tmp_path / "p.yaml"), "--json"],
        )
        assert result.exit_code == 1, result.output
        payload = _json.loads(result.stdout)
        assert payload["code"].startswith("fixed_width_"), payload
        assert "line 2" in payload["error"] and "`layout`" in payload["error"]


def test_scan_reads_text_in_a_gap_when_the_layout_file_says_false(tmp_path: Path) -> None:
    data, layout = _gap_fixture(tmp_path, exact=False)
    result = runner.invoke(app, ["scan", str(data), "--layout", str(layout), "--json"])
    assert result.exit_code == 0, result.output


def test_scan_takes_true_as_a_setting(tmp_path: Path) -> None:
    data, layout = _gap_fixture(tmp_path, exact=True)
    strict = runner.invoke(app, ["scan", str(data), "--layout", str(layout), "--json"])
    assert strict.exit_code == 1, strict.output


def test_a_null_width_setting_is_unset_on_purpose(tmp_path: Path) -> None:
    """As in the engine: `exact_record_width:` with no value is the same as leaving it out."""
    data, layout = _gap_fixture(tmp_path, exact=None)
    assert "exact_record_width: null" in layout.read_text(encoding="utf-8")
    result = runner.invoke(app, ["scan", str(data), "--layout", str(layout), "--json"])
    assert _json.loads(result.stdout)["code"] == "fixed_width_outside_columns_not_blank"


@pytest.mark.parametrize("value", ["sometimes", "false", 0, 1])
def test_a_width_setting_that_is_not_true_false_or_empty_is_refused(
    tmp_path: Path, value: object
) -> None:
    data, layout = _gap_fixture(tmp_path, exact=value)
    for command in (["scan", str(data)], ["init", str(data), "-o", str(tmp_path / "p.yaml")]):
        bad = runner.invoke(app, [*command, "--layout", str(layout)])
        assert bad.exit_code != 0, bad.output
        text = " ".join(bad.output.split())
        assert "Could not parse the layout file" in text
        assert "true, false or left empty" in text
        assert "sometimes" not in text
