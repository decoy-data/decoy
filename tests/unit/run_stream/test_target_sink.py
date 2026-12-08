"""`TargetSink` over each delivery kind (plan RUN-STREAM rev 3, sections 4.1, 6 and 7).

The sink is an adapter: every write goes through `DeliverySink.write_chunked`, `commit` and
`abort` do no I/O, and `DeliverySink.deliver` stays the one publish. The cells run the sink over
a real `DeliverySink` of each kind: the strict run folder, the fixed folder (`--out-dir` and an
absolute folder, present and absent) and the pass-through (a host with no engine pointer, and a
run with no file output).
"""

from __future__ import annotations

import stat
import sys
from collections.abc import Callable, Iterator
from contextlib import ExitStack
from dataclasses import dataclass
from pathlib import Path
from unittest import mock

import pyarrow as pa
import pytest
import yaml
from tests.e2e.delivery_sink._support import project

from decoy.cli.io import (
    DeliverySink,
    Ledger,
    RunLayout,
    TargetSink,
    _delivery,
    _pointer,
    declared_file_path,
    quiet_hooks,
)
from decoy.cli.io._layout import open_run_layout, relative_outputs
from decoy.cli.io._targets import file_targets

posix = pytest.mark.skipif(sys.platform == "win32", reason="the strict stages are POSIX only")
INVOCATION = "0b0d1f4e-6c43-4c63-9a55-2d9d6a1f7a10"
SCHEMA = pa.schema([("code", pa.string())])
TABLE = pa.table({"code": ["a"]})
CANARY_TABLE = "CANARY-TABLE-5521"
CANARY_CELL = "CANARY-CELL-9917"


def _batches(*groups: list[str]) -> Iterator[pa.RecordBatch]:
    for values in groups:
        yield pa.RecordBatch.from_pylist([{"code": v} for v in values], schema=SCHEMA)


@dataclass
class Cell:
    """One delivery kind, opened: the sink's collaborators and where its files must land."""

    delivery: DeliverySink
    layout: RunLayout
    config: dict
    finals: dict[str, Path]  # table to its final path
    spill: Callable[[], Path]  # the folder the spill must use, by the kind's own rule
    published_by_stack: bool = False  # the pass-through publishes its staged tables itself
    stack: ExitStack | None = None
    ledger: Ledger | None = None

    def sink(self, on_retained: Callable[[], None] | None = None) -> TargetSink:
        self.stack, self.ledger = ExitStack(), Ledger()
        return TargetSink(self.delivery, self.config, self.layout, self.ledger, on_retained)

    def finish(self) -> None:
        """What `execute` does after the engine returns: the one publish, on the staged kinds."""
        from decoy_engine.publication import StageDecision

        if self.published_by_stack:
            self.delivery.publish_tables(self.ledger)
        else:
            decision = StageDecision(True, frozenset(self.delivery.final_paths()))
            self.delivery.deliver(decision, self.ledger)

    def visible(self) -> list[Path]:
        return [p for p in self.finals.values() if p.exists()]


def _targets(paths: dict[str, str]) -> dict:
    return {"targets": {t: {"type": "file", "format": "csv", "path": p} for t, p in paths.items()}}


def _open(layout: RunLayout, config: dict, finals: dict[str, Path], spill, **kw) -> Cell:
    delivery = DeliverySink.open(layout, config, quiet_hooks(lambda item: None), "op-1")
    return Cell(delivery, layout, config, finals, spill, **kw)


def _project_layout(tmp: Path) -> tuple[RunLayout, dict]:
    _root, yml = project(tmp)
    config = yaml.safe_load(yml.read_text(encoding="utf-8"))
    return open_run_layout(yml, config, INVOCATION), config


def _strict(tmp: Path, mp: pytest.MonkeyPatch) -> Cell:
    layout, config = _project_layout(tmp)
    finals = {t: layout.base / f"{t}.csv" for t in ("t1", "t2")}
    cell = _open(layout, config, finals, lambda: Path())
    cell.spill = lambda: cell.delivery._stage.stage.stage_dir()  # type: ignore[attr-defined]
    return cell


def _out_dir(tmp: Path, mp: pytest.MonkeyPatch, *, present: bool = False) -> Cell:
    folder = tmp / "outd"
    if present:
        folder.mkdir()
    finals = {t: folder / f"{t}.csv" for t in ("t1", "t2")}
    config = _targets({t: f"{t}.csv" for t in finals})
    return _open(RunLayout.out_dir(folder), config, finals, lambda: folder)


def _absolute(tmp: Path, mp: pytest.MonkeyPatch, *, present: bool = False) -> Cell:
    folder = tmp / "abs"
    if present:
        folder.mkdir()
    yaml_dir = tmp / "yaml"
    yaml_dir.mkdir()
    finals = {t: folder / f"{t}.csv" for t in ("t1", "t2")}
    config = _targets({t: str(p) for t, p in finals.items()})
    return _open(RunLayout.fixed(yaml_dir), config, finals, lambda: folder)


def _pass_through(tmp: Path, mp: pytest.MonkeyPatch) -> Cell:
    """A project run on a host with no engine pointer: the run folder, no stage."""
    mp.setattr(_pointer, "_pointer_supported", lambda: False)
    layout, config = _project_layout(tmp)
    finals = {t: layout.base / f"{t}.csv" for t in ("t1", "t2")}
    return _open(layout, config, finals, layout.output_dir, published_by_stack=True)  # type: ignore[arg-type]


def _no_file_target(tmp: Path, mp: pytest.MonkeyPatch) -> Cell:
    base = tmp / "yaml"
    base.mkdir()
    return _open(RunLayout.fixed(base), {"targets": {}}, {}, lambda: base, published_by_stack=True)


TARGETED = [
    pytest.param(_strict, id="strict", marks=posix),
    pytest.param(_out_dir, id="out_dir_absent"),
    pytest.param(lambda t, m: _out_dir(t, m, present=True), id="out_dir_present"),
    pytest.param(_absolute, id="absolute_absent"),
    pytest.param(lambda t, m: _absolute(t, m, present=True), id="absolute_present"),
    pytest.param(_pass_through, id="pass_through", marks=posix),
]


@pytest.fixture(autouse=True)
def _home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DECOY_HOME", str(tmp_path / "decoy-home"))


@pytest.fixture
def make(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    return lambda kind: kind(tmp_path, monkeypatch)


def _lines(path: Path) -> list[str]:
    return path.read_text(encoding="utf-8").splitlines()


STAGE_MARKERS = (".decoy-stage-", "._decoy", "_decoy_hold_")


def _litter(cell: Cell) -> list[str]:
    """Stage temps and stage folders left under the tree the run wrote in."""
    root = cell.layout.base.parent.parent if cell.layout.pipeline_dir else cell.spill().parent
    return sorted(
        str(p.relative_to(root))
        for p in root.rglob("*")
        if p.name.startswith(STAGE_MARKERS) and "decoy-home" not in p.parts
    )


def _tree(folder: Path) -> list[str]:
    return sorted(str(p.relative_to(folder)) for p in folder.rglob("*"))


# --- the unit sentry: spill and committed paths are never None -------------------------------


@pytest.mark.parametrize("kind", [*TARGETED, pytest.param(_no_file_target, id="no_file_target")])
def test_paths_never_none(make, kind) -> None:
    cell = make(kind)
    sink = cell.sink()
    spill = sink.spill_parent
    assert spill is not None
    assert spill.is_dir()
    assert spill.resolve() == cell.spill().resolve()  # the wrong folder is also a directory
    for table, final in cell.finals.items():
        placed = sink.committed_table_path(table)
        assert placed is not None
        assert Path(placed) == final
    untargeted = sink.committed_table_path("untargeted")
    assert untargeted is not None
    assert Path(untargeted) == spill  # a directory, never a file destination


@posix
def test_a_missing_out_dir_is_made_owner_only_before_the_spill(make) -> None:
    cell = make(_out_dir)
    folder = cell.finals["t1"].parent
    assert not folder.exists()
    assert cell.sink().spill_parent == folder
    assert stat.S_IMODE(folder.stat().st_mode) == 0o700


# --- delivery per kind: stage, then the one publish ------------------------------------------


@pytest.mark.parametrize("kind", TARGETED)
def test_a_streamed_table_is_published_only_by_the_delivery(make, kind) -> None:
    cell = make(kind)
    sink = cell.sink()
    with cell.stack:
        sink.write_batches("t1", _batches(["a", "b"], ["c"]), schema=SCHEMA)
        sink.write_batches("t2", _batches(["x"]), schema=SCHEMA)
        assert sink.commit() is None
        assert cell.visible() == []  # staged or held on the stack, never at the final path
    if not cell.published_by_stack:
        assert cell.visible() == []  # leaving the stack publishes nothing on a staged kind
    cell.finish()
    assert _lines(cell.finals["t1"])[1:] == ['"a"', '"b"', '"c"']
    assert _lines(cell.finals["t2"])[1:] == ['"x"']
    assert sink.rows_written() == {"t1": 3, "t2": 1}


@pytest.mark.parametrize("kind", TARGETED)
def test_the_header_is_written_once_for_many_batches(make, kind) -> None:
    cell = make(kind)
    sink = cell.sink()
    with cell.stack:
        sink.write_batches("t1", _batches(["a"], ["b"], ["c"]), schema=SCHEMA)
        sink.commit()
    cell.finish()
    assert _lines(cell.finals["t1"]) == ['"code"', '"a"', '"b"', '"c"']


@pytest.mark.parametrize("kind", TARGETED)
def test_an_empty_csv_stream_still_writes_the_header(make, kind) -> None:
    cell = make(kind)
    sink = cell.sink()
    with cell.stack:
        sink.write_batches("t1", iter(()), schema=SCHEMA)
        sink.commit()
    cell.finish()
    assert _lines(cell.finals["t1"]) == ['"code"']
    assert sink.rows_written() == {"t1": 0}


@pytest.mark.parametrize("kind", TARGETED)
def test_a_run_that_fails_shows_nothing(make, kind) -> None:
    cell = make(kind)
    sink = cell.sink()
    with pytest.raises(RuntimeError, match="engine fault"):
        with cell.stack:
            sink.write_batches("t1", _batches(["a"]), schema=SCHEMA)
            sink.abort()
            raise RuntimeError("engine fault")
    cell.delivery.abort()
    assert cell.visible() == []
    assert _litter(cell) == []


@pytest.mark.parametrize("kind", TARGETED)
def test_commit_and_abort_do_no_io(make, kind) -> None:
    cell = make(kind)
    sink = cell.sink()
    with cell.stack:
        sink.write_batches("t1", _batches(["a"]), schema=SCHEMA)
        before = _tree(sink.spill_parent)
        sink.commit()
        sink.abort()
        assert _tree(sink.spill_parent) == before
        assert cell.visible() == []
    cell.delivery.abort()


@pytest.mark.parametrize("kind", TARGETED)
def test_resident_tables_go_through_the_same_seam(make, kind) -> None:
    cell = make(kind)
    sink = cell.sink()
    with cell.stack:
        sink.write_batches("t1", _batches(["a"]), schema=SCHEMA)
        sink.stage_resident({"t1": pa.table({"code": ["IGNORED"]}), "t2": TABLE})
    cell.finish()
    assert _lines(cell.finals["t1"])[1:] == ['"a"']  # a table already written is not rewritten
    assert _lines(cell.finals["t2"])[1:] == ['"a"']


def test_a_chunked_write_of_an_empty_source_leaves_no_folder(tmp_path: Path) -> None:
    from decoy.cli.io import write_chunked_output

    layout = RunLayout.fixed(tmp_path)
    written = write_chunked_output(iter(()), "csv", "exports/t.csv", layout, empty_schema=None)
    assert written is None
    assert not (tmp_path / "exports").exists()


@posix
def test_the_pass_through_makes_the_parent_of_a_nested_target(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(_pointer, "_pointer_supported", lambda: False)
    _root, yml = project(tmp_path, tables=1)
    config = yaml.safe_load(yml.read_text(encoding="utf-8"))
    config["targets"]["t1"]["path"] = "exports/t1.csv"
    layout = open_run_layout(yml, config, INVOCATION)
    final = layout.base / "exports" / "t1.csv"
    cell = _open(layout, config, {"t1": final}, lambda: layout.base, published_by_stack=True)
    assert not final.parent.exists()
    sink = cell.sink()
    with cell.stack:
        sink.write_batches("t1", _batches(["a"]), schema=SCHEMA)
    assert not final.exists()
    cell.finish()
    assert final.is_file()


# --- state, errors, double write -------------------------------------------------------------

REFUSED = "refused"


def _sink_in(state: str) -> TargetSink:
    sink = TargetSink(mock.Mock(), {"targets": {}}, mock.Mock(), Ledger())
    if state == "committed":
        sink.commit()
    elif state == "aborted":
        sink.abort()
    return sink


CALLS: dict[str, Callable[[TargetSink], object]] = {
    "write_batches": lambda s: s.write_batches("u", _batches(["a"]), schema=SCHEMA),
    "write": lambda s: s.write("u", TABLE),
    "commit": lambda s: s.commit(),
    "abort": lambda s: s.abort(),
    "stage_empty": lambda s: s.stage_resident({}),
    "stage_tables": lambda s: s.stage_resident({"u": TABLE}),
}
STATE_TABLE = {
    ("open", "write_batches"): "ok",
    ("open", "write"): "ok",
    ("open", "commit"): "ok",
    ("open", "abort"): "ok",
    ("open", "stage_empty"): "ok",
    ("open", "stage_tables"): "ok",
    ("committed", "write_batches"): REFUSED,
    ("committed", "write"): REFUSED,
    ("committed", "commit"): REFUSED,
    ("committed", "abort"): "ok",
    ("committed", "stage_empty"): "ok",  # the engine streamed: nothing resident to stage
    ("committed", "stage_tables"): REFUSED,  # the engine rule broke: fail closed
    ("aborted", "write_batches"): REFUSED,
    ("aborted", "write"): REFUSED,
    ("aborted", "commit"): REFUSED,
    ("aborted", "abort"): "ok",
    ("aborted", "stage_empty"): REFUSED,
    ("aborted", "stage_tables"): REFUSED,
}


@pytest.mark.parametrize(("state", "call"), list(STATE_TABLE))
def test_state_table(state: str, call: str) -> None:
    sink = _sink_in(state)
    if STATE_TABLE[(state, call)] == "ok":
        CALLS[call](sink)
        return
    with pytest.raises(RuntimeError) as raised:
        CALLS[call](sink)
    assert raised.value.__cause__ is None
    assert raised.value.__context__ is None


def test_a_second_write_for_one_table_is_refused() -> None:
    sink = _sink_in("open")
    sink.write_batches("u", _batches(["a"]), schema=SCHEMA)
    with pytest.raises(RuntimeError) as raised:
        sink.write_batches("u", _batches(["b"]), schema=SCHEMA)
    assert raised.value.__cause__ is None
    assert raised.value.__context__ is None


def test_errors_carry_no_values() -> None:
    cell_table = pa.table({"code": [CANARY_CELL]})
    sink = _sink_in("open")
    sink.write_batches(CANARY_TABLE, _batches([CANARY_CELL]), schema=SCHEMA)

    def after_commit() -> None:
        sink.commit()
        sink.stage_resident({CANARY_TABLE: cell_table})

    for call in (
        lambda: sink.write_batches(CANARY_TABLE, _batches([CANARY_CELL]), schema=SCHEMA),
        lambda: sink.write(CANARY_TABLE, cell_table),
        after_commit,
    ):
        with pytest.raises(RuntimeError) as raised:
            call()
        text = f"{raised.value!s}{raised.value!r}"
        assert CANARY_TABLE not in text
        assert CANARY_CELL not in text


def test_unknown_table_is_counted_not_written() -> None:
    delivery = mock.Mock()
    sink = TargetSink(delivery, _targets({"t1": "t1.csv"}), mock.Mock(), Ledger())
    sink.write_batches("undeclared", _batches(["a", "b"], ["c"]), schema=SCHEMA)
    delivery.write_chunked.assert_not_called()
    assert sink.rows_written() == {"undeclared": 3}


def test_a_refused_write_closes_the_stream_it_opened() -> None:
    """A refusal part-way through a table must not leave the stream (and the engine's batches
    behind it) open until the collector runs."""
    delivery = mock.Mock()
    seen: list[object] = []

    def refuse(stream, *args, **kwargs):
        seen.append(stream)
        next(stream)
        raise RuntimeError("refused")

    delivery.write_chunked.side_effect = refuse
    sink = TargetSink(delivery, _targets({"t1": "t1.csv"}), mock.Mock(), Ledger())
    with pytest.raises(RuntimeError, match="refused"):
        sink.write_batches("t1", _batches(["a", "b"], ["c"]), schema=SCHEMA)
    import inspect

    assert inspect.getgeneratorstate(seen[0]) == inspect.GEN_CLOSED  # type: ignore[arg-type]


def test_a_chunked_sink_writes_no_header_for_an_empty_source_that_is_not_csv() -> None:
    seen: list[list[object]] = []

    def drain(stream, *args, **kwargs):
        seen.append(list(stream))

    for chunked, source_format, header in (
        (True, "parquet", False),
        (True, "csv", True),
        (False, "parquet", True),
    ):
        seen.clear()
        delivery = mock.Mock()
        delivery.write_chunked.side_effect = drain
        config = {**_targets({"t1": "t1.csv"}), "sources": {"t1": {"format": source_format}}}
        sink = TargetSink(delivery, config, mock.Mock(), Ledger(), chunked=chunked)
        sink.write_batches("t1", iter(()), schema=SCHEMA)
        assert bool(seen[0]) is header, (chunked, source_format)


# --- one reader of "which entries are local file targets" ------------------------------------

ENTRIES = {
    "file": {"type": "file", "format": "csv", "path": "a.csv"},
    "no_type": {"format": "csv", "path": "a.csv"},
    "null_type": {"type": None, "format": "csv", "path": "a.csv"},
    "s3": {"type": "s3", "path": "a.csv"},
    "empty_path": {"type": "file", "format": "csv", "path": ""},
    "none_path": {"type": "file", "path": None},
    "int_path": {"type": "file", "path": 7},
    "no_path": {"type": "file"},
    "not_a_dict": "a.csv",
    "none_entry": None,
}


@pytest.mark.parametrize("name", list(ENTRIES))
def test_one_file_target_reader(name: str) -> None:
    entry = ENTRIES[name]
    config = {"targets": {"t": entry}}
    by_writer = {raw for _n, _e, raw, _t in file_targets(config, {"t": TABLE})}
    by_placement = {raw for _loc, raw in relative_outputs(config)}
    delivery = mock.Mock()
    delivery.write_chunked.side_effect = lambda stream, *a, **k: list(stream) and None
    sink = TargetSink(delivery, config, mock.Mock(), Ledger())
    sink.write_batches("t", _batches(["a"]), schema=SCHEMA)
    by_sink = {call.args[2] for call in delivery.write_chunked.call_args_list}
    declared = declared_file_path(entry)
    assert by_writer == by_placement == by_sink == (set() if declared is None else {declared})


def test_the_old_placer_names_stay_bound() -> None:
    from decoy.cli.io.delivery import _placers

    assert _delivery._Placer is _placers.Placer
    assert _delivery._Direct is _placers.Direct
    assert _delivery._Reserved is _placers.Reserved


# --- the engine's quarantine guard ----------------------------------------------------------


@pytest.mark.parametrize("kind", TARGETED)
def test_the_quarantine_guard_sees_the_placed_target(make, kind) -> None:
    from decoy_engine.quarantine import guard_quarantine_not_aliasing_committed_table

    cell = make(kind)
    sink = cell.sink()
    placed = cell.finals["t1"]
    with pytest.raises(ValueError):
        guard_quarantine_not_aliasing_committed_table(sink, ["t1", "untargeted"], str(placed))
    other = placed.with_name("quarantine.jsonl")
    guard_quarantine_not_aliasing_committed_table(sink, ["t1", "untargeted"], str(other))
    cell.delivery.abort()


# --- streaming: bounded pull -----------------------------------------------------------------


def test_write_batches_is_bounded() -> None:
    assert TargetSink.bounded_write_batches is True
    pulled: list[int] = []
    handed: list[int] = []

    def source() -> Iterator[pa.RecordBatch]:
        for i in range(4):
            pulled.append(i)
            yield from _batches([str(i)])

    def write_chunked(stream, *args, **kwargs):
        for _chunk in stream:
            handed.append(len(pulled))  # batches pulled when this chunk reached the writer

    delivery = mock.Mock()
    delivery.write_chunked.side_effect = write_chunked
    sink = TargetSink(delivery, _targets({"t1": "t1.csv"}), mock.Mock(), Ledger())
    sink.write_batches("t1", source(), schema=SCHEMA)
    assert handed == [1, 2, 3, 4]  # batch n+1 is pulled only after batch n reached the writer
    assert sink.rows_written() == {"t1": 4}


# --- the pass-through publish: empty quarantine, declared order, interrupt -------------------


def _staged_pass_through(tmp_path: Path, mp: pytest.MonkeyPatch, *, order=("t2", "t1")) -> Cell:
    """A pass-through cell with both tables staged, written in `order` (the engine's order)."""
    cell = _pass_through(tmp_path, mp)
    sink = cell.sink()
    for name in order:
        sink.write_batches(name, _batches([name]), schema=SCHEMA)
    return cell


@posix
def test_an_empty_quarantine_keeps_the_staged_tables(tmp_path, monkeypatch) -> None:
    cell = _pass_through(tmp_path, monkeypatch)
    quarantine = {"enabled": True, "output_path": "rows.jsonl", "triggers": ["format_error"]}
    cell.delivery.place_quarantine({**cell.config, "quarantine": quarantine})
    sink = cell.sink()
    for name in ("t1", "t2"):
        sink.write_batches(name, _batches([name]), schema=SCHEMA)
    cell.delivery.settle_quarantine({"quarantine": {"total_quarantined": 0}})
    cell.delivery.publish_tables(cell.ledger, ["t1", "t2"])
    assert len(cell.visible()) == 2
    assert set(cell.ledger) == {"t1", "t2"}


@posix
def test_the_tables_publish_in_declared_order_not_engine_order(tmp_path, monkeypatch) -> None:
    from decoy import _atomic

    cell = _staged_pass_through(tmp_path, monkeypatch)  # the engine wrote t2 (the parent) first
    real = _atomic._publish

    def first_declared_fails(tmp, real_path, bits, mode):
        if Path(real_path).name == "t1.csv":
            raise OSError("replace failed")
        return real(tmp, real_path, bits, mode)

    monkeypatch.setattr(_atomic, "_publish", first_declared_fails)
    with pytest.raises(Exception):
        cell.delivery.publish_tables(cell.ledger, ["t1", "t2"])
    assert cell.visible() == []
    assert not cell.ledger


@posix
def test_an_interrupt_in_the_final_sync_still_records_the_committed_file(
    tmp_path, monkeypatch
) -> None:
    from decoy import _atomic

    cell = _staged_pass_through(tmp_path, monkeypatch, order=("t1", "t2"))
    real = _atomic.fsync_directory

    def interrupted(directory: Path) -> None:
        if (cell.finals["t1"].parent / "t1.csv").exists():
            raise KeyboardInterrupt
        real(directory)

    monkeypatch.setattr(_atomic, "fsync_directory", interrupted)
    with pytest.raises(KeyboardInterrupt):
        cell.delivery.publish_tables(cell.ledger, ["t1", "t2"])
    assert cell.finals["t1"].is_file()
    assert set(cell.ledger) == {"t1"}


@posix
@pytest.mark.parametrize("end", ["commit", "abort"])
@pytest.mark.parametrize("fails", [False, True], ids=["removed", "retained"])
def test_a_spill_arena_that_is_not_removed_is_reported_and_never_raised(
    make, monkeypatch: pytest.MonkeyPatch, end: str, fails: bool
) -> None:
    from decoy_engine.fileaccess import CleanupReport, ScratchArena
    from decoy_engine.fileaccess._scratch_reports import Disposition

    if fails:
        monkeypatch.setattr(
            ScratchArena,
            "reclaim",
            lambda self: CleanupReport(disposition=Disposition.RETAINED),
        )
    told: list[str] = []
    cell = make(_strict)
    sink = cell.sink(lambda: told.append("retained"))
    with cell.stack:
        sink.open_spill_scratch()
        getattr(sink, end)()
    assert sink.scratch_retained is fails
    assert told == (["retained"] if fails else [])
    cell.delivery.abort()


@posix
@pytest.mark.parametrize("end", ["open", "committed"])
def test_release_closes_an_open_sink_and_leaves_a_finished_one(make, end: str) -> None:
    cell = make(_strict)
    sink = cell.sink()
    with cell.stack:
        sink.open_spill_scratch()
        if end == "committed":
            sink.commit()
        sink.release()
        sink.release()  # idempotent
    assert sink._state == ("aborted" if end == "open" else "committed")
    assert sink._arena is None  # reclaimed once, by commit or by release
    cell.delivery.abort()
