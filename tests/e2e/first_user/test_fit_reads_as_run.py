"""`decoy fit` reads a CSV as `decoy run` does: the engine's records, types and refusal codes.

A test marked `needs_width_check` states what the engine after 0.28.24 gives. It must fail on the
older engine, so it turns into a plain test, or an error here, with the next pin.
"""

from __future__ import annotations

import gzip
import importlib.util
import json
import warnings
from pathlib import Path
from typing import Any

import pandas as pd
import pytest
from click.testing import Result
from typer.testing import CliRunner

from decoy.__main__ import app
from decoy.cli.exit_codes import EXIT_INPUT
from decoy.cli.gen._fit import (
    RowLabelsError,
    SampledCsv,
    read_fit_csv,
    read_fit_frame,
    read_fit_lexemes,
    strict_csv,
)

runner = CliRunner()

HAS_WIDTH_CHECK = importlib.util.find_spec("decoy_engine.io.csv_widths") is not None
needs_width_check = pytest.mark.xfail(
    condition=not HAS_WIDTH_CHECK, reason="needs the engine after 0.28.24", strict=True
)
ROWS = 60
WIDE = "source_file.column_count_mismatch"
DP = ["--epsilon", "1", "--delta", "1e-6", "--dp-text", "id", "--dp-text", "kind"]


@pytest.fixture(autouse=True)
def _home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DECOY_HOME", str(tmp_path / "home"))


def _csv(path: Path, end: str = "", at: int | None = None) -> Path:
    rows = (f"{i},k{i % 3}{end if at in (None, i) else ''}\n" for i in range(ROWS))
    path.write_text("id,kind\n" + "".join(rows), encoding="utf-8")
    return path


def _fit(src: Path, out: Path, *extra: str) -> Result:
    return runner.invoke(app, ["fit", str(src), "-o", str(out), "--json", *extra])


@pytest.fixture
def dp_frames(monkeypatch: pytest.MonkeyPatch) -> list[pd.DataFrame]:
    """The frames a DP fit gets; the fit itself needs a certified install."""
    frames: list[pd.DataFrame] = []

    def fake(frame: pd.DataFrame, schema: object, **_: object) -> dict[str, Any]:
        frames.append(frame)
        columns = {name: {"kind": "categorical"} for name in frame}
        dp = {"schema": "dps-marginal/v3"}
        return {"row_count": len(frame), "columns": columns, "joints": [], "dp": dp}

    monkeypatch.setattr("decoy_engine.quality.check_dp_fit_request", lambda *a, **k: None)
    monkeypatch.setattr("decoy_engine.quality.dp.fit_dp_snapshot", fake)
    return frames


MODES = [(), ("--rows", "20"), tuple(DP)]
MODE_IDS = ["exact", "sampled", "dp"]


@pytest.mark.parametrize("mode", MODES, ids=MODE_IDS)
@pytest.mark.parametrize("at", [None, 0, 30, ROWS - 1])
def test_a_value_past_the_last_name_is_refused(
    tmp_path: Path, dp_frames: list[Any], mode: tuple[str, ...], at: int | None
) -> None:
    src, out = _csv(tmp_path / "wide.csv", ",CANARY", at), tmp_path / "snap.json"
    result = _fit(src, out, *mode)
    assert result.exit_code == EXIT_INPUT, result.output
    assert "could not read" in json.loads(result.stdout)["error"]
    assert "CANARY" not in result.output
    assert not out.exists()
    assert not dp_frames


def test_the_warning_of_pandas_about_a_dropped_field_stops_a_fit(tmp_path: Path) -> None:
    path = _csv(tmp_path / "wide.csv", ",CANARY")
    with strict_csv(), pytest.raises(pd.errors.ParserWarning):
        pd.read_csv(path, index_col=False)


@needs_width_check
def test_a_wide_record_at_the_start_of_a_chunk_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Engine 0.28.24 drops the value there without a word, and a sampled fit reads the file once."""
    monkeypatch.setattr("decoy.cli.gen._fit._COUNT_CHUNK", 20)
    out = tmp_path / "snap.json"
    result = _fit(_csv(tmp_path / "wide.csv", ",CANARY", 40), out, "--rows", "10")
    assert result.exit_code == EXIT_INPUT, result.output
    assert not out.exists()


@needs_width_check
@pytest.mark.parametrize("mode", MODES, ids=MODE_IDS)
@pytest.mark.parametrize("at", [None, 30])
def test_the_refusal_names_the_code_of_the_engine(
    tmp_path: Path, dp_frames: list[Any], mode: tuple[str, ...], at: int | None
) -> None:
    result = _fit(_csv(tmp_path / "wide.csv", ",x", at), tmp_path / "snap.json", *mode)
    body = json.loads(result.stdout)
    assert body["code"] == WIDE
    assert body["error"].endswith("as a CSV. Source file column count mismatch.")


@needs_width_check
@pytest.mark.parametrize("mode", MODES[:2], ids=MODE_IDS[:2])
@pytest.mark.parametrize("end", [",", ",,,", ',""'])
@pytest.mark.parametrize("at", [None, 30])
def test_empty_extra_fields_change_no_snapshot(
    tmp_path: Path, mode: tuple[str, ...], end: str, at: int | None
) -> None:
    snapshots = []
    for folder, text in (("plain", ""), ("extra", end)):
        (tmp_path / folder).mkdir()
        out = tmp_path / folder / "snap.json"
        result = _fit(_csv(tmp_path / folder / "a.csv", text, at), out, *mode)
        assert result.exit_code == 0, result.output
        assert not result.stderr
        snapshots.append(out.read_bytes())
    assert snapshots[0] == snapshots[1]


@needs_width_check
def test_empty_extra_fields_change_no_private_fit(
    tmp_path: Path, dp_frames: list[pd.DataFrame]
) -> None:
    for name, end in (("a.csv", ""), ("b.csv", ",,")):
        assert _fit(_csv(tmp_path / name, end), tmp_path / "snap.json", *DP).exit_code == 0
    pd.testing.assert_frame_equal(*dp_frames)


@pytest.mark.parametrize("mode", MODES, ids=MODE_IDS)
@pytest.mark.parametrize(
    ("cell", "code"),
    [("a\rb", "source_file.lone_cr"), ("a\x00b", "source_file.nul_byte")],
    ids=["carriage return", "nul"],
)
def test_a_byte_that_a_run_refuses_is_named(
    tmp_path: Path, dp_frames: list[Any], mode: tuple[str, ...], cell: str, code: str
) -> None:
    src = tmp_path / "bytes.csv"
    rows = "".join(f'{i},"{cell if i == 30 else "k"}"\n' for i in range(ROWS))
    src.write_text("id,kind\n" + rows, encoding="utf-8", newline="")
    result = _fit(src, tmp_path / "snap.json", *mode)
    assert result.exit_code == EXIT_INPUT, result.output
    body = json.loads(result.stdout)
    assert body["code"] == code
    assert body["error"].startswith("could not read ")
    human = runner.invoke(app, ["fit", str(src), *mode])
    assert code in human.output or body["error"] in " ".join(human.output.split())


DATES = {
    "iso": ["2024-01-02", "2024-03-04", None],
    "us": ["1/2/2024", "3/14/2024", "12/31/2024"],
    "compact": ["20240102", "20240304", "20241231"],
    "time": ["2024-01-02 10:00:00", "2024-03-04 11:30:00", None],
    "one zone": ["2024-01-02T10:00:00+01:00", "2024-03-04T10:00:00+01:00", None],
    "two zones": ["2024-01-02T10:00:00+01:00", "2024-03-04T10:00:00+02:00", None],
    "far": ["2024-01-02", "9999-12-31", None],
    "a word": ["2024-01-02", "no", None],
    "a year": ["2024", "2025", None],
    "empty": [None, None, None],
}


@pytest.mark.parametrize("cells", DATES.values(), ids=DATES)
def test_the_typed_frame_is_that_of_the_pandas_options(
    tmp_path: Path, cells: list[str | None]
) -> None:
    path = tmp_path / "typed.csv"
    pd.DataFrame(
        {"n": [1, 2, None], "d": cells, "zip": ["00501", None, "10001"], "t": ["NA", "x", ""]}
    ).to_csv(path, index=False)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        expected = pd.read_csv(path, parse_dates=["d"], dtype={"zip": str})
        for source in (path, SampledCsv(tmp_path / "other.csv.gz", path.read_text())):
            got = read_fit_frame(source, text=["zip"], dates=["d"])
            pd.testing.assert_frame_equal(got, expected)


def test_the_exact_text_is_that_of_the_file(tmp_path: Path) -> None:
    text = 'a,b\nNA,\n"", x \nnull,"1,\n2"\nshort\n007,1e5\n'
    plain, packed = tmp_path / "a.csv", tmp_path / "a.csv.gz"
    plain.write_text(text)
    packed.write_bytes(gzip.compress(text.encode()))
    rows = [["NA", ""], ["", " x "], ["null", "1,\n2"], ["short", ""], ["007", "1e5"]]
    for path in (plain, packed):
        assert read_fit_lexemes(path).values.tolist() == rows


def test_a_sample_is_read_from_memory_and_the_files_stay_readable(tmp_path: Path) -> None:
    path = tmp_path / "a.csv"
    path.write_text("a\n1\n")
    picked = SampledCsv(path, "a\n5\n6\n")
    assert read_fit_frame(picked, text=(), dates=())["a"].tolist() == [5, 6]
    assert [len(c) for c in read_fit_csv(picked, chunksize=1)] == [1, 1]
    assert read_fit_csv(path)["a"].tolist() == ["1"]
    assert sorted(p.name for p in tmp_path.iterdir()) == ["a.csv"]


def test_a_reader_that_makes_row_labels_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    labelled = pd.DataFrame({"a": ["1"]}, index=["r0"])
    monkeypatch.setattr("decoy.cli._sources.read_csv_frame", lambda *a, **k: labelled)
    with pytest.raises(RowLabelsError):
        read_fit_csv(tmp_path / "a.csv")


def test_an_unknown_date_column_is_named_as_missing(tmp_path: Path) -> None:
    result = _fit(_csv(tmp_path / "a.csv"), tmp_path / "s.json", "--parse-dates", "nosuch")
    assert result.exit_code == EXIT_INPUT
    assert json.loads(result.stdout)["error"] == "--parse-dates column(s) not in the CSV."
