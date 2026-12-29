"""`decoy fit` reads a CSV as `decoy run` does: the engine's records, types and refusal codes."""

from __future__ import annotations

import gzip
import json
import warnings
from datetime import date
from pathlib import Path
from typing import Any

import decoy_engine
import pandas as pd
import pytest
from click.testing import Result
from typer.testing import CliRunner

from decoy.__main__ import app
from decoy.cli.exit_codes import EXIT_INPUT
from decoy.cli.gen import read_fit_csv

runner = CliRunner()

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


@pytest.mark.parametrize("mode", MODES, ids=MODE_IDS)
def test_a_wide_record_at_the_start_of_a_chunk_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, dp_frames: list[Any], mode: tuple[str, ...]
) -> None:
    monkeypatch.setattr("decoy.cli.gen._fit._COUNT_CHUNK", 20)
    monkeypatch.setattr("decoy.cli.gen._fit._CODE_SCAN_CHUNK", 20)
    out = tmp_path / "snap.json"
    result = _fit(_csv(tmp_path / "wide.csv", ",CANARY", 40), out, *mode)
    assert result.exit_code == EXIT_INPUT, result.output
    assert not out.exists()
    assert not dp_frames


@pytest.mark.parametrize("mode", MODES, ids=MODE_IDS)
@pytest.mark.parametrize("at", [None, 30])
def test_the_refusal_names_the_code_of_the_engine(
    tmp_path: Path, dp_frames: list[Any], mode: tuple[str, ...], at: int | None
) -> None:
    result = _fit(_csv(tmp_path / "wide.csv", ",x", at), tmp_path / "snap.json", *mode)
    body = json.loads(result.stdout)
    assert body["code"] == WIDE
    assert body["error"].endswith("as a CSV. Source file column count mismatch.")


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
    for source in (path, path.read_bytes()):
        with warnings.catch_warnings():
            warnings.simplefilter("error")  # a warning of the date parser can quote a cell
            got = read_fit_csv(source, dtype=None, column_types={"zip": str, "d": date})
        pd.testing.assert_frame_equal(got, expected)


def test_the_exact_text_is_that_of_the_file(tmp_path: Path) -> None:
    text = 'a,b\nNA,\n"", x \nnull,"1,\n2"\nshort\n007,1e5\n'
    plain, packed = tmp_path / "a.csv", tmp_path / "a.csv.gz"
    plain.write_text(text)
    packed.write_bytes(gzip.compress(text.encode()))
    rows = [["NA", ""], ["", " x "], ["null", "1,\n2"], ["short", ""], ["007", "1e5"]]
    for path in (plain, packed):
        assert read_fit_csv(path, dtype=str, exact_text=True).values.tolist() == rows


def test_a_sampled_fit_opens_no_other_file(tmp_path: Path) -> None:
    """The names a sample could be given are links to another file here."""
    src = tmp_path / "input.csv"
    src.write_text("id\n1\n2\n3\n4\n")
    (tmp_path / "unrelated.csv").write_text("other\n7\n8\n9\n")
    for name in ("sample.csv", "data.csv", "data"):
        (tmp_path / name).symlink_to(tmp_path / "unrelated.csv")
    before = sorted(p.name for p in tmp_path.iterdir())
    result = _fit(src, tmp_path / "s.json", "--rows", "2")
    assert result.exit_code == 0, result.output
    after = sorted(p.name for p in tmp_path.iterdir() if p.name != "home")
    assert after == sorted([*before, "s.json"])
    snapshot = json.loads((tmp_path / "s.json").read_text())
    assert list(snapshot["columns"]) == ["id"]
    assert snapshot["row_count"] == 2


@pytest.mark.parametrize("mode", MODES, ids=MODE_IDS)
@pytest.mark.parametrize("relative", [False, True], ids=["absolute", "relative"])
def test_a_link_gives_the_compression_by_its_own_name(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    dp_frames: list[pd.DataFrame],
    mode: tuple[str, ...],
    relative: bool,
) -> None:
    plain = _csv(tmp_path / "plain.csv")
    (tmp_path / "blob").write_bytes(gzip.compress(plain.read_bytes()))
    link = tmp_path / "events.csv.gz"
    link.symlink_to(tmp_path / "blob")
    monkeypatch.chdir(tmp_path)
    columns = []
    for source in (plain, Path(link.name) if relative else link):
        out = tmp_path / "s.json"
        result = _fit(source, out, *mode)
        assert result.exit_code == 0, result.output
        columns.append(json.loads(out.read_text())["columns"])
        out.unlink()
    assert columns[0] == columns[1]


@pytest.mark.parametrize(
    ("mode", "cell", "file_reads", "parses"),
    [
        ((), "k", 3, 3),
        ((), "7", 4, 4),
        (("--rows", "20"), "k", 2, 4),
        (("--rows", "20"), "7", 2, 4),
        (tuple(DP), "7", 2, 2),
    ],
    ids=["exact", "exact with numbers", "sampled", "sampled with numbers", "dp"],
)
def test_the_passes_over_the_file_are_counted(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    dp_frames: list[pd.DataFrame],
    mode: tuple[str, ...],
    cell: str,
    file_reads: int,
    parses: int,
) -> None:
    """Exact: count, code scan, typed read, and the text of the columns that are not text. Sampled:
    count and pick, then two parses of the rows in memory. Private: the header, then the text.
    The check of the header reads the head of the file only, so it is no pass and left out."""
    monkeypatch.setattr("decoy.cli.gen._fit._header_looks_like_data", lambda _: False)
    asked: list[dict[str, object]] = []
    parsed: list[object] = []
    engine_read, pandas_read = decoy_engine.read_csv_source, pd.read_csv

    def from_file(*args: object, **options: object) -> object:
        asked.append(options)
        return engine_read(*args, **options)

    def parse(*args: object, **options: object) -> object:
        parsed.append(options)
        return pandas_read(*args, **options)

    monkeypatch.setattr(decoy_engine, "read_csv_source", from_file)
    monkeypatch.setattr(pd, "read_csv", parse)
    src = tmp_path / "codes.csv"
    src.write_text("id,kind\n" + "".join(f"{i:05d},{cell}\n" for i in range(ROWS)))
    result = _fit(src, tmp_path / "s.json", *mode)
    assert result.exit_code == 0, result.output
    assert (len(asked), len(parsed)) == (file_reads, parses)
    if mode != tuple(DP):
        assert asked[0]["columns"] == 1  # one column is enough to count records


@pytest.mark.parametrize("mode", MODES[:2], ids=MODE_IDS[:2])
def test_codes_are_fitted_as_text_and_dates_as_dates(tmp_path: Path, mode: tuple[str, ...]) -> None:
    src = tmp_path / "kinds.csv"
    rows = "".join(f"{i:05d},2024-01-{i % 28 + 1:02d}\n" for i in range(ROWS))
    src.write_text("zip,day\n" + rows)
    out = tmp_path / "s.json"
    assert _fit(src, out, "--parse-dates", "day", *mode).exit_code == 0
    kinds = {name: c["kind"] for name, c in json.loads(out.read_text())["columns"].items()}
    assert kinds["day"] == "datetime"
    assert kinds["zip"] != "numeric"


def test_a_private_fit_gets_the_exact_text(tmp_path: Path, dp_frames: list[pd.DataFrame]) -> None:
    src = tmp_path / "exact.csv"
    src.write_text("id,kind\n007,NA\n,null\n1.50, x \n")
    result = _fit(src, tmp_path / "s.json", *DP)
    assert result.exit_code == 0, result.output
    assert dp_frames[0].values.tolist() == [["007", "NA"], ["", "null"], ["1.50", " x "]]


def test_a_sample_keeps_a_cell_of_blanks_as_a_record(tmp_path: Path) -> None:
    src = tmp_path / "blanks.csv"
    src.write_text("label\n" + '" "\n' * ROWS)
    result = _fit(src, tmp_path / "s.json", "--rows", "20")
    assert result.exit_code == 0, result.output
    assert json.loads(result.stdout)["rows_used"] == 20


def test_a_file_that_changes_before_the_last_read_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    src = tmp_path / "numbers.csv"
    src.write_text("n\n" + "".join(f"{i}\n" for i in range(ROWS)))
    engine_read = decoy_engine.read_csv_source

    def shorter(*args: object, **options: object) -> object:
        read = engine_read(*args, **options)
        return read.head(ROWS - 1) if isinstance(options.get("columns"), list) else read

    monkeypatch.setattr(decoy_engine, "read_csv_source", shorter)
    result = _fit(src, tmp_path / "s.json")
    assert result.exit_code == EXIT_INPUT, result.output
    assert json.loads(result.stdout)["code"] == "fit_source_changed"
    assert not (tmp_path / "s.json").exists()


@pytest.mark.xfail(
    strict=True,
    raises=AssertionError,
    reason="the engine release after 0.28.25 gives no pandas warning for an empty number cell",
)
def test_a_number_column_with_an_empty_cell_prints_nothing_on_stderr(tmp_path: Path) -> None:
    src = tmp_path / "blank.csv"
    cells = ["1", "2", "4.5", ""]  # few values, so nothing else decides about the column first
    src.write_text("name,n\n" + "".join(f"k{i % 3},{cells[i % 4]}\n" for i in range(ROWS)))
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        result = _fit(src, tmp_path / "s.json")
    assert result.exit_code == 0, result.output
    assert not result.stderr


def test_an_unknown_date_column_is_named_as_missing(tmp_path: Path) -> None:
    result = _fit(_csv(tmp_path / "a.csv"), tmp_path / "s.json", "--parse-dates", "nosuch")
    assert result.exit_code == EXIT_INPUT
    assert json.loads(result.stdout)["error"] == "--parse-dates column(s) not in the CSV."
