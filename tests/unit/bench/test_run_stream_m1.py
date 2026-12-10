"""RUN-STREAM M1a: the measurement driver (`scripts/bench/run_stream_m1.py`).

The two golden documents are what the S1b-3 CLI wrote for a 2,000-row plain and a `--chunked`
Parquet run, kept as captured except that the host folder is made relative.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path

import pyarrow as pa
import pyarrow.csv as pacsv
import pyarrow.parquet as pq
import pytest
from scripts.bench import run_stream_m1 as m1


@pytest.fixture(autouse=True)
def _gnu_time_format(monkeypatch):
    """The fixtures below are GNU `time -v` text, so the host OS must not pick the parser."""
    monkeypatch.setattr(m1, "_time_platform", lambda: "linux")


GOLDEN = Path(__file__).parent / "golden"
ROWS = 2000

TIME_V = """\
\tCommand being timed: "python -m decoy run"
\tElapsed (wall clock) time (h:mm:ss or m:ss): 1:02.50
\tMaximum resident set size (kbytes): 123456
"""
TIME_L = """\
       62.50 real        10.00 user         2.00 sys
 %d  maximum resident set size
""" % (123456 * 1024)


def _golden(name: str) -> dict:
    return json.loads((GOLDEN / f"run_stream_m1_{name}.json").read_text())


def _target(scratch: Path, document: dict, rows: int = ROWS) -> None:
    """A two-group Parquet file where the document says it delivered."""
    base = scratch / document["output_dir"]
    path = base / document["result"]["tables"][0]["delivery"]["output"]
    path.parent.mkdir(parents=True, exist_ok=True)
    table = pa.table({"customer_id": list(range(rows))})
    pq.write_table(table, path, row_group_size=rows // 2)


def _line(document: object, scratch: Path, *, exit_code: int = 0, rows: int = ROWS) -> dict:
    args = {
        "rows": rows,
        "source": "parquet",
        "mode": "plain",
        "native_mode": "no_native",
        "threads": None,
        "round": 1,
    }
    return m1.build_line(
        args=args,
        exit_code=exit_code,
        wall_s=1.0,
        peak_rss_bytes=1,
        document=document,
        out_dir=scratch,
        companion="absent",
        host="h",
        platform="p",
    )


def test_peak_rss_is_bytes_on_both_platforms():
    assert m1.parse_peak_rss(TIME_V, "linux") == 123456 * 1024
    assert m1.parse_peak_rss(TIME_L, "darwin") == 123456 * 1024
    assert m1.parse_wall_seconds(TIME_V, "linux") == 62.5
    assert m1.parse_wall_seconds(TIME_L, "darwin") == 62.5


@pytest.mark.parametrize("name", ["plain", "chunked"])
def test_cell_line_matches_the_real_run_documents(tmp_path, name):
    document = _golden(name)
    _target(tmp_path, document)
    line = _line(document, tmp_path)
    found = m1.read_envelope(document)
    for field, (path, required) in m1.ENVELOPE_PATHS.items():
        if required:
            assert found[field] is not None, path
    assert line["route_mode"] == found["route_mode"]
    assert line["sink"] == found["sink"]
    assert line["route_label"] == document["native_route"]["label"]
    assert line["decoy_version"] == document["result"]["producer"]["cli_version"]
    assert line["engine_version"] == document["result"]["producer"]["engine_version"]
    assert line["rows_out"] == ROWS
    assert line["usable"] is True
    assert line["streamed"] is False
    if name == "chunked":
        assert "sink" not in document["result"]["route"]
        assert line["sink"] is None
        assert line["route_label"].startswith("chunked stream")
        assert document["native_route"]["state"] is None
        assert line["native"] == m1.native_for_label(document["native_route"]["label"])
        assert document["result"]["tables"][0]["rows_out"] is None


def test_post_s2a_chunked_form_is_streamed(tmp_path):
    document = copy.deepcopy(_golden("chunked"))
    document["result"]["route"]["sink"] = "used"
    _target(tmp_path, document)
    line = _line(document, tmp_path)
    assert line["streamed"] is True
    assert line["sink"] == "used"


def test_sink_used_on_a_resident_route_is_not_streamed(tmp_path):
    document = _golden("plain")
    assert document["result"]["route"]["sink"] == "used"
    assert document["result"]["route"]["execution_mode"] != "chunked"
    _target(tmp_path, document)
    assert _line(document, tmp_path)["streamed"] is False


def test_every_known_route_label_maps_to_one_native_value():
    table = {
        "native (compiled kernel)": "native",
        "chunked stream (native)": "native",
        "chunked stream (mixed)": "mixed",
        "pandas (streamed lane)": "pandas",
        "pandas (legacy adapter)": "pandas",
        "chunked stream (pandas)": "pandas",
        "unified slice (no compiled kernel)": "pandas",
    }
    for label, native in table.items():
        assert m1.native_for_label(label) == native
    assert m1.native_for_label("some new label") is None
    assert m1.native_for_label(None) is None


def test_unusable_when_rows_differ_or_no_result(tmp_path):
    document = _golden("plain")
    _target(tmp_path, document, rows=ROWS - 2)
    assert _line(document, tmp_path)["usable"] is False
    assert _line({"status": "error"}, tmp_path)["usable"] is False
    assert _line(None, tmp_path, exit_code=3)["usable"] is False


def _replay_launcher(tmp_path: Path, plan: dict[int, str]):
    """Replays golden documents; `plan` maps a 1-based launch number to a misbehavior."""
    calls: list[m1.Launch] = []

    def launch(request: m1.Launch) -> m1.Launched:
        calls.append(request)
        number = len(calls)
        document = _golden("plain")
        what = plan.get(number)
        if what == "exit3":
            return m1.Launched(3, TIME_V, "")
        if what == "noresult":
            return m1.Launched(0, TIME_V, json.dumps({"status": "ok"}))
        _target(request.cwd, document)
        return m1.Launched(0, TIME_V, json.dumps(document))

    launch.calls = calls  # type: ignore[attr-defined]
    return launch


def _fake_prepare(rows: int, directory: Path) -> None:
    return None


def test_sweep_goes_on_after_unusable_cells_and_exits_1(tmp_path):
    launcher = _replay_launcher(tmp_path, {2: "exit3", 3: "noresult"})
    out = tmp_path / "lines.jsonl"
    code = m1.sweep(
        sizes=[ROWS],
        directory=tmp_path,
        out=out,
        rounds=1,
        launcher=launcher,
        probe=lambda: m1.ProbeResult(False, False, "-"),
        prepare_fn=_fake_prepare,
        emit=lambda _text: None,
    )
    lines = [json.loads(x) for x in out.read_text().splitlines()]
    expected = 1 + len(m1._matrix([ROWS]))
    assert len(lines) == expected == len(launcher.calls)
    assert (lines[1]["exit"], lines[1]["usable"]) == (3, False)
    assert (lines[2]["exit"], lines[2]["usable"]) == (0, False)
    assert code == 1


def test_csv_twin_has_the_same_rows(tmp_path):
    fixture = m1.prepare(ROWS, tmp_path, row_group_rows=1000)
    parquet = pq.ParquetFile(fixture / "customers.parquet")
    assert parquet.num_row_groups == 2
    twin = pacsv.read_csv(fixture / "customers.csv")
    assert twin.num_rows == ROWS
    ids = parquet.read(columns=["customer_id"]).column("customer_id")
    assert twin.column("customer_id")[0] == ids[0]
    assert twin.column("customer_id")[ROWS - 1] == ids[ROWS - 1]


def test_cell_launch_carries_the_key_and_the_namespace(tmp_path):
    seen: list[tuple[m1.Launch, str]] = []

    def launch(request: m1.Launch) -> m1.Launched:
        seen.append((request, (request.cwd / "pipeline.decoy").read_text()))
        return m1.Launched(0, TIME_V, "")

    lines = [
        m1.run_cell(
            rows=ROWS,
            source="csv",
            mode="chunked",
            native_mode="no_native",
            directory=tmp_path,
            launcher=launch,
        )
        for _ in range(2)
    ]
    keys = [request.env[m1.KEY_ENV] for request, _ in seen]
    assert all(len(key) == 64 and int(key, 16) >= 0 for key in keys)
    assert keys[0] != keys[1]
    for (request, text), key, line in zip(seen, keys, lines, strict=True):
        assert 'secret ref("env:DECOY_BENCH_MASK_KEY")' in text
        assert "hash in customer_email" in text
        assert key not in text
        assert key not in json.dumps(line)
        assert key not in " ".join(request.argv)
        assert "--chunked" in request.argv
        assert "--no-native" in request.argv


@pytest.mark.parametrize(
    ("probe", "passes", "code"),
    [
        (m1.ProbeResult(True, True, "-"), ["default", "no_native"], 0),
        (m1.ProbeResult(False, False, "absent"), ["no_native"], 0),
        (m1.ProbeResult(False, True, "broken"), [], 1),
        (None, [], 1),
    ],
    ids=["healthy", "absent", "broken", "probe_failed"],
)
def test_passes_follow_the_probed_companion_state(tmp_path, probe, passes, code):
    launcher = _replay_launcher(tmp_path, {})
    out = tmp_path / "lines.jsonl"
    result = m1.sweep(
        sizes=[ROWS],
        directory=tmp_path,
        out=out,
        rounds=1,
        launcher=launcher,
        probe=lambda: probe,
        prepare_fn=_fake_prepare,
        emit=lambda _text: None,
    )
    assert result == code
    if not passes:
        assert launcher.calls == []
        return
    lines = [json.loads(x) for x in out.read_text().splitlines()]
    companion = "healthy" if probe.ok else "absent"
    assert {line["companion"] for line in lines} == {companion}
    assert [line["native_mode"] for line in lines[1:]] == [
        mode for mode in passes for _ in m1._matrix([ROWS])
    ]
    for line, request in zip(lines, launcher.calls, strict=True):
        assert ("--no-native" in request.argv) == (line["native_mode"] == "no_native")


def test_unusable_preflight_stops_before_measured_cells(tmp_path):
    launcher = _replay_launcher(tmp_path, {1: "exit3"})
    code = m1.sweep(
        sizes=[ROWS],
        directory=tmp_path,
        out=tmp_path / "l.jsonl",
        rounds=1,
        launcher=launcher,
        probe=lambda: m1.ProbeResult(False, False, "-"),
        prepare_fn=_fake_prepare,
        emit=lambda _text: None,
    )
    assert code == 1
    assert len(launcher.calls) == 1


def test_sweep_has_no_argument_that_states_the_companion():
    with pytest.raises(SystemExit):
        m1.main(["sweep", "--dir", "d", "--out", "o", "--companion", "present"])


def test_relative_fixture_dir_is_made_absolute(tmp_path, monkeypatch):
    # The child runs from a temp folder, so a relative path in the pipeline would not resolve.
    monkeypatch.chdir(tmp_path)
    seen: list[str] = []

    def launch(request: m1.Launch) -> m1.Launched:
        seen.append((request.cwd / "pipeline.decoy").read_text())
        return m1.Launched(0, TIME_V, "")

    m1.run_cell(
        rows=ROWS,
        source="parquet",
        mode="plain",
        native_mode="no_native",
        directory=Path("rel"),
        launcher=launch,
    )
    assert f'parquet("{tmp_path / "rel"}' in seen[0]


def test_each_timing_value_is_kept_and_a_missing_one_is_not_usable(tmp_path):
    only_rss = "\tMaximum resident set size (kbytes): 10\n"
    line = m1.run_cell(
        rows=ROWS,
        source="parquet",
        mode="plain",
        native_mode="no_native",
        directory=tmp_path,
        launcher=lambda _r: m1.Launched(0, only_rss, ""),
    )
    assert line["peak_rss_bytes"] == 10 * 1024
    assert line["wall_s"] is None
    document = _golden("plain")
    _target(tmp_path, document)
    args = {
        "rows": ROWS,
        "source": "parquet",
        "mode": "plain",
        "native_mode": "no_native",
        "threads": None,
        "round": 1,
    }
    for wall, peak in ((None, 1), (1.0, None)):
        built = m1.build_line(
            args=args,
            exit_code=0,
            wall_s=wall,
            peak_rss_bytes=peak,
            document=document,
            out_dir=tmp_path,
            companion=None,
            host="h",
            platform="p",
        )
        assert built["usable"] is False


def test_a_failed_child_reports_no_document_fields(tmp_path):
    document = _golden("plain")
    _target(tmp_path, document)
    line = _line(document, tmp_path, exit_code=3)
    for field in (
        "route_mode",
        "sink",
        "route_label",
        "native",
        "engine_version",
        "decoy_version",
        "rows_out",
    ):
        assert line[field] is None, field
    assert line["usable"] is False


@pytest.mark.parametrize(
    "stdout",
    ["no invalid absent", "ok 0 -", "ok 1", "maybe 1 -", "ok 1 - extra"],
)
def test_malformed_or_contradictory_probe_output_is_a_failed_probe(monkeypatch, stdout):
    import subprocess

    done = subprocess.CompletedProcess([], 0, stdout=stdout + "\n", stderr="")
    monkeypatch.setattr(m1.subprocess, "run", lambda *a, **k: done)
    assert m1.real_probe() is None


def test_timing_values_are_read_in_the_bsd_format_on_darwin(monkeypatch):
    monkeypatch.setattr(m1, "_time_platform", lambda: "darwin")
    assert m1._try(m1.parse_peak_rss, TIME_L) == 123456 * 1024
    assert m1._try(m1.parse_wall_seconds, TIME_L) == 62.5
