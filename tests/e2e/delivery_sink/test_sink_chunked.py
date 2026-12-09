"""C2b-chunked: `decoy run --chunked` delivers through the same sink as the plain route.

AT-14c, AT-15, AT-76, AT-76b, AT-76c, AT-87a, AT-87b and AT-CK01 to AT-CK14 of the plan
`2026-11-30-61-c2b-chunked`. Every table is four rows and the chunk size is one, so a stream can
fail in its third chunk.
"""

from __future__ import annotations

import contextlib
import errno
import gzip
import io
import json
import os
import stat
import sys
from pathlib import Path
from unittest import mock

import pandas as pd
import pyarrow.parquet as pq
import pytest
import yaml

from decoy import _atomic, _private_file
from decoy._atomic import AtomicWriteError
from decoy.cli.evidence import hash_file
from decoy.cli.io import RunLayout, TargetSink, _batch, _delivery, _pointer, write_chunked_output
from decoy.cli.io._batch import JOURNAL_NAME, FolderJournal
from decoy.cli.io._targets import STREAMING_UNSUPPORTED, TargetFormatError
from tests.e2e.delivery_sink._support import document, latest, litter, project, run, runs
from tests.e2e.delivery_sink.test_sink_batch import _fail_batch_replace
from tests.e2e.delivery_sink.test_sink_batch_round2 import _crash_at_commit, _old
from tests.e2e.delivery_sink.test_sink_remediation import _hold

posix = pytest.mark.skipif(sys.platform == "win32", reason="the strict stages are POSIX only")
SENTINEL = "SENTINEL-CELL-7731"
STAGE = ".decoy-stage-"


@pytest.fixture(autouse=True)
def _home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DECOY_HOME", str(tmp_path / "decoy-home"))


def _proj(tmp_path: Path, tables: int = 2, targets: str = "relative", cell: str = "a"):
    root, yml = project(tmp_path, tables=tables, targets=targets)
    for i in range(tables):
        pd.DataFrame({"code": [cell, "b", "c", "d"]}).to_csv(root / f"in{i + 1}.csv", index=False)
    return root, yml


def _chunked(yml: Path, *args: str):
    return run(yml, "--chunked", "--chunk-size", "1", *args)


def _stream(
    monkeypatch: pytest.MonkeyPatch,
    request: pytest.FixtureRequest,
    *,
    fail: str | None = None,
    after: int = 2,
    empty: tuple[str, ...] = (),
    exc: BaseException | None = None,
) -> None:
    """Patch what the engine hands the target sink: `fail` raises after `after` batches, `empty`
    hands over none."""
    real = TargetSink.write_batches
    fired: list[str] = []

    def patched(self, table, batches, *, schema):
        if table in empty:
            fired.append(table)
            return real(self, table, iter(()), schema=schema)
        if table != fail:
            return real(self, table, batches, schema=schema)

        def gen():
            fired.append(table)
            for _ in range(after):
                yield next(batches)
            raise exc or RuntimeError("boom")

        return real(self, table, gen(), schema=schema)

    monkeypatch.setattr(TargetSink, "write_batches", patched)
    # A real source with no row and no header cell is a Parquet file (an empty CSV still has its
    # header, which is written), and it publishes nothing for a CSV target.
    real_header = TargetSink._header_for_empty
    monkeypatch.setattr(
        TargetSink,
        "_header_for_empty",
        lambda self, table: False if table in empty else real_header(self, table),
    )
    request.addfinalizer(lambda: _assert_fired(fired, fail, empty))


def _assert_fired(fired: list[str], fail: str | None, empty: tuple[str, ...]) -> None:
    """The hook ran for every table it was set on: a hook that never fires proves nothing."""
    assert set(fired) >= ({fail} if fail else set()) | set(empty)


def _count_reads(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """One entry per data read the lazy CSV reader starts. Building the reader reads no row."""
    from decoy_engine.profile._lazy_csv import CsvLazySource

    reads: list[str] = []
    for name in ("open_batches", "iter_batches"):
        real = getattr(CsvLazySource, name)

        def counting(self, *args, _real=real, _name=name, **kwargs):
            reads.append(_name)
            return _real(self, *args, **kwargs)

        monkeypatch.setattr(CsvLazySource, name, counting)
    return reads


def _names(folder: Path) -> list[str]:
    return sorted(p.name for p in folder.iterdir())


def _tables(doc: dict) -> dict[str, dict]:
    return {t["name"]: t for t in doc["tables"]}


def _shown(result) -> dict[str, str | None]:
    """The path each table shows in the top-level `--json` object (success or error)."""
    top = json.loads(result.output[result.output.index("{") :])
    return {t["name"]: t["path"] for t in top.get("tables", [])}


def _journal(folder: Path) -> bool:
    return (folder / JOURNAL_NAME).exists()


# --- AT-14c, AT-15, AT-76 ---------------------------------------------------------------------


@posix
def test_at14c_a_chunked_project_run_makes_both_tables_current_together(tmp_path: Path) -> None:
    root, yml = _proj(tmp_path)
    result = _chunked(yml)
    assert result.exit_code == 0, result.output
    (folder,) = runs(root)
    assert latest(root) == folder.name
    assert sorted(p.name for p in folder.glob("*.csv")) == ["t1.csv", "t2.csv"]
    assert stat.S_IMODE(folder.stat().st_mode) == 0o700
    doc = document(result)
    assert doc["delivery"]["mode"] == "strict"
    assert {t["delivery"]["state"] for t in doc["tables"]} == {"delivered"}
    assert litter(root) == [] or litter(root) == [".LATEST.decoy-lock"]


@posix
def test_at15_a_failed_second_table_leaves_the_previous_run_current(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, request: pytest.FixtureRequest
) -> None:
    root, yml = _proj(tmp_path, tables=3)
    assert _chunked(yml).exit_code == 0
    (first,) = runs(root)
    link = (root / "out" / "orders" / "current").resolve()
    _stream(monkeypatch, request, fail="t2", after=1)
    result = _chunked(yml)
    assert result.exit_code == 3, result.output[-400:]
    assert latest(root) == first.name
    assert (root / "out" / "orders" / "current").resolve() == link
    assert runs(root) == [first]
    assert litter(root) == [] or litter(root) == [".LATEST.decoy-lock"]


@posix
def test_at76_an_empty_csv_table_beside_a_good_one_reserves_no_member(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, request: pytest.FixtureRequest
) -> None:
    root, yml = _proj(tmp_path)
    placed: list[str] = []
    real = _delivery._Reserved.place

    def spy(self, table, raw):
        placed.append(table)
        return real(self, table, raw)

    monkeypatch.setattr(_delivery._Reserved, "place", spy)
    _stream(monkeypatch, request, empty=("t1",))
    result = _chunked(yml)
    doc = document(result)
    assert placed == ["t2"]
    tables = _tables(doc)
    assert tables["t1"]["delivery"]["state"] != "delivered"
    assert _shown(result)["t1"] is None
    assert tables["t2"]["delivery"]["state"] == "delivered"
    assert doc["delivery"]["outcome"] == "partial"
    (folder,) = runs(root)
    assert sorted(p.name for p in folder.glob("*.csv")) == ["t2.csv"]


@posix
def test_at76_every_csv_source_empty_delivers_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, request: pytest.FixtureRequest
) -> None:
    _root, yml = _proj(tmp_path)
    _stream(monkeypatch, request, empty=("t1", "t2"))
    result = _chunked(yml)
    doc = document(result)
    assert doc["delivery"]["outcome"] == "nothing"
    assert {t["delivery"]["state"] for t in doc["tables"]} == {"none"}
    assert set(_shown(result).values()) <= {None}


# --- AT-76b, AT-76c ---------------------------------------------------------------------------


@posix
@pytest.mark.parametrize("kind", ["run_folder", "fixed"])
def test_at76b_an_archive_csv_target_is_refused_before_any_chunk_is_read(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, kind: str
) -> None:
    root, yml = _proj(tmp_path, tables=1)
    cfg = yaml.safe_load(yml.read_text(encoding="utf-8"))
    cfg["targets"]["t1"]["path"] = "x.csv.zip"
    yml.write_text(yaml.safe_dump(cfg), encoding="utf-8")
    reads = _count_reads(monkeypatch)
    out = tmp_path / "o"
    args = ("--out-dir", str(out)) if kind == "fixed" else ()
    result = _chunked(yml, *args)
    assert result.exit_code != 0
    assert "cannot stream declared format" in result.output
    assert reads == []
    assert latest(root) is None and runs(root) == []
    assert not out.exists() or _names(out) == []
    cfg["targets"]["t1"]["path"] = "x.csv.gz"
    yml.write_text(yaml.safe_dump(cfg), encoding="utf-8")
    assert _chunked(yml, *args).exit_code == 0


def test_at76c_the_writer_refuses_an_archive_csv_before_it_reads_or_reserves(
    tmp_path: Path,
) -> None:
    pulled: list[int] = []
    slots: list[Path] = []

    def stream():
        pulled.append(1)
        yield None

    with pytest.raises(TargetFormatError) as caught:
        write_chunked_output(
            stream(),
            "csv",
            "x.csv.zip",
            RunLayout.fixed(tmp_path),
            empty_schema=None,
            name="t1",
            into=lambda final: slots.append(final) or final,
        )
    assert caught.value.code == STREAMING_UNSUPPORTED
    assert pulled == [] and slots == []


# --- AT-87a, AT-87b ---------------------------------------------------------------------------


@posix
def test_at87a_a_late_stream_fault_keeps_every_old_file_in_a_fixed_folder(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, request: pytest.FixtureRequest
) -> None:
    _root, yml = _proj(tmp_path)
    out = tmp_path / "o"
    _old(out, ["t1.csv", "t2.csv"])
    with monkeypatch.context() as bad:
        _stream(bad, request, fail="t2", after=3)
        result = _chunked(yml, "--out-dir", str(out))
    assert result.exit_code == 3, result.output[-400:]
    assert (out / "t1.csv").read_bytes() == b"old-t1.csv"
    assert (out / "t2.csv").read_bytes() == b"old-t2.csv"
    assert _names(out) == ["t1.csv", "t2.csv"]  # no stage, temp or journal
    control = _chunked(yml, "--out-dir", str(out))
    assert control.exit_code == 0, control.output[-400:]
    assert document(control)["delivery"]["mode"] == "strict"


@posix
def test_at87b_a_host_without_the_pointer_keeps_the_deferred_run_folder(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, request: pytest.FixtureRequest
) -> None:
    root, yml = _proj(tmp_path)
    monkeypatch.setattr(_pointer, "_pointer_supported", lambda: False)
    with monkeypatch.context() as bad:
        _stream(bad, request, fail="t2", after=3)
        failed = _chunked(yml)
    assert failed.exit_code == 3, failed.output[-400:]
    assert latest(root) is None
    assert runs(root) == []  # the run folder is removed
    control = _chunked(yml)
    assert control.exit_code == 0, control.output[-400:]
    assert document(control)["delivery"]["mode"] == "in_place"
    (folder,) = runs(root)
    for name in ("t1", "t2"):
        frame = pd.read_csv(folder / f"{name}.csv", dtype=str)
        assert list(frame.columns) == ["code"] and len(frame) == 4


# --- AT-CK01 to AT-CK06 -----------------------------------------------------------------------


@posix
@pytest.mark.parametrize("shape", ["out_dir", "absolute"])
def test_ck01_a_failed_second_replace_keeps_the_old_bytes_of_all_three(
    tmp_path: Path, shape: str
) -> None:
    root, yml = _proj(tmp_path, tables=3, targets="absolute" if shape == "absolute" else "relative")
    out = tmp_path / ("abs" if shape == "absolute" else "o")
    _old(out, ["t1.csv", "t2.csv", "t3.csv"])
    with _fail_batch_replace(2):
        result = _chunked(yml, *(() if shape == "absolute" else ("--out-dir", str(out))))
    assert result.exit_code == 3, result.output[-400:]
    assert "publication_failed" in result.output
    for name in ("t1.csv", "t2.csv", "t3.csv"):
        assert (out / name).read_bytes() == b"old-" + name.encode()
    assert _names(out) == ["t1.csv", "t2.csv", "t3.csv"]  # no backup, stage or journal
    assert latest(root) is None


@posix
def test_ck02_a_leftover_journal_is_rolled_back_before_the_first_chunk(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _root, yml = _proj(tmp_path)
    out = tmp_path / "o"
    _old(out, ["t1.csv"])
    _crash_at_commit(out, "t1.csv", "t2.csv")
    state: list[tuple[bytes, bool, bool]] = []
    real = TargetSink.write_batches

    def first_write_sees(self, *args, **kwargs):
        if not state:
            state.append(((out / "t1.csv").read_bytes(), (out / "t2.csv").exists(), _journal(out)))
        return real(self, *args, **kwargs)

    monkeypatch.setattr(TargetSink, "write_batches", first_write_sees)
    result = _chunked(yml, "--out-dir", str(out))
    assert result.exit_code == 0, result.output[-400:]
    assert state == [(b"old-t1.csv", False, False)]
    assert "delivery_rolled_back" in result.output


@posix
def test_ck03_the_delivery_mode_follows_the_stage_that_ran(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    modes = {}
    for label, patches in {
        "kind_r": [],
        "kind_a": [],
        "kind_a_no_lock": [(_private_file, "advisory_lock_available", lambda: False)],
        "kind_r_no_pointer": [(_pointer, "_pointer_supported", lambda: False)],
    }.items():
        case = tmp_path / label
        case.mkdir()
        _root, yml = _proj(case)
        args = ("--out-dir", str(case / "o")) if label.startswith("kind_a") else ()
        with monkeypatch.context() as m:
            for target, attr, value in patches:
                m.setattr(target, attr, value)
            result = _chunked(yml, *args)
        assert result.exit_code == 0, (label, result.output[-400:])
        modes[label] = document(result)["delivery"]["mode"]
    assert modes == {
        "kind_r": "strict",
        "kind_a": "strict",
        "kind_a_no_lock": "in_place",
        "kind_r_no_pointer": "in_place",
    }


@posix
def test_ck04_without_a_folder_lock_a_failed_replace_is_rolled_back_in_process(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _root, yml = _proj(tmp_path)
    out = tmp_path / "o"
    _old(out, ["t1.csv", "t2.csv"])
    monkeypatch.setattr(_private_file, "advisory_lock_available", lambda: False)
    with _fail_batch_replace(2):
        result = _chunked(yml, "--out-dir", str(out))
    assert result.exit_code == 3, result.output[-400:]
    assert (out / "t1.csv").read_bytes() == b"old-t1.csv"
    assert (out / "t2.csv").read_bytes() == b"old-t2.csv"
    assert _names(out) == ["t1.csv", "t2.csv"]  # no journal was ever written


def _chunked_bytes(tmp_path: Path, label: str, fmt: str, kind: str) -> bytes:
    case = tmp_path / label
    case.mkdir()
    root, yml = _proj(case, tables=1)
    cfg = yaml.safe_load(yml.read_text(encoding="utf-8"))
    cfg["targets"]["t1"] = {"type": "file", "format": fmt.split(".")[0], "path": f"t1.{fmt}"}
    yml.write_text(yaml.safe_dump(cfg), encoding="utf-8")
    out = case / "o"
    result = _chunked(yml, *(("--out-dir", str(out)) if kind == "fixed" else ()))
    assert result.exit_code == 0, result.output[-400:]
    folder = out if kind == "fixed" else runs(root)[0]
    return (folder / f"t1.{fmt}").read_bytes()


@posix
@pytest.mark.parametrize("kind", ["run_folder", "fixed"])
def test_ck05_the_codec_follows_the_target_name_not_the_stage_name(
    tmp_path: Path, kind: str
) -> None:
    plain = _chunked_bytes(tmp_path, "plain", "csv", kind)
    packed = _chunked_bytes(tmp_path, "packed", "csv.gz", kind)
    assert packed[:2] == b"\x1f\x8b"
    assert gzip.decompress(packed) == plain
    parquet = _chunked_bytes(tmp_path, "parquet", "parquet", kind)
    assert parquet[:4] == b"PAR1" and parquet[-4:] == b"PAR1"
    assert pq.read_table(io.BytesIO(parquet)).num_rows == 4


@posix
def test_ck06_a_symlinked_latest_stops_the_run_before_any_chunk_is_read(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root, yml = _proj(tmp_path)
    folder = root / "out" / "orders"
    folder.mkdir(parents=True)
    (tmp_path / "elsewhere").write_text("x\n", encoding="utf-8")
    (folder / "LATEST").symlink_to(tmp_path / "elsewhere")
    reads = _count_reads(monkeypatch)
    result = _chunked(yml)
    assert result.exit_code == 3, result.output[-400:]
    assert reads == []
    assert (folder / "LATEST").is_symlink()
    assert (tmp_path / "elsewhere").read_text(encoding="utf-8") == "x\n"


# --- AT-CK07, AT-CK08 -------------------------------------------------------------------------


def test_ck07_the_gate_and_the_sink_share_one_stage_rule(tmp_path: Path) -> None:
    import inspect

    from decoy.cli.io import _placement
    from decoy.cli.io._placement import OutputPlacement, layout_issues

    for func in (_placement.strict_route, _placement.batch_folder):
        assert "chunked" not in inspect.signature(func).parameters
    _root, yml = _proj(tmp_path, tables=1)
    cfg = yaml.safe_load(yml.read_text(encoding="utf-8"))
    cfg["targets"]["t1"]["path"] = "/".join(["d"] * 8) + "/t1.csv"
    out = tmp_path / "o"
    for placement in (
        lambda c: OutputPlacement(chunked=c),
        lambda c: OutputPlacement.fixed(out, chunked=c),
    ):
        seen = {
            flag: sorted(err.code for _loc, err in layout_issues(yml, cfg, placement(flag)))
            for flag in (False, True)
        }
        assert seen[False] == seen[True]
    codes = [err.code for _loc, err in layout_issues(yml, cfg, OutputPlacement(chunked=True))]
    if _pointer.pointer_supported():
        assert "layout.delivery_member_too_deep" in codes


@posix
def test_ck08_a_chunked_target_nine_folders_deep_is_refused_at_the_gate(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root, yml = _proj(tmp_path, tables=1)
    cfg = yaml.safe_load(yml.read_text(encoding="utf-8"))
    cfg["targets"]["t1"]["path"] = "/".join(["d"] * 8) + "/t1.csv"
    yml.write_text(yaml.safe_dump(cfg), encoding="utf-8")
    reads = _count_reads(monkeypatch)
    result = _chunked(yml)
    assert result.exit_code == 1, result.output[-400:]
    assert "layout.delivery_member_too_deep" in result.output
    assert "t1" in result.output
    assert reads == [] and not (root / "out").exists()


# --- AT-CK09 to AT-CK11 -----------------------------------------------------------------------


@posix
@pytest.mark.parametrize("shape", ["run_folder", "fixed"])
def test_ck09_json_human_and_evidence_agree_on_what_was_delivered(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, shape: str, request: pytest.FixtureRequest
) -> None:
    from typer.testing import CliRunner

    from decoy.__main__ import app

    root, yml = _proj(tmp_path)
    out = tmp_path / "o"
    where = ("--out-dir", str(out)) if shape == "fixed" else ()
    evidence = tmp_path / "e.json"
    result = _chunked(yml, *where, "--evidence-out", str(evidence))
    assert result.exit_code == 0, result.output[-400:]
    folder = out if shape == "fixed" else runs(root)[0]
    paths = sorted(p or "" for p in _shown(result).values())
    assert paths == sorted(str(folder.resolve() / f"{n}.csv") for n in ("t1", "t2"))
    assert all(Path(p).exists() for p in paths)
    manifest = json.loads(evidence.read_text(encoding="utf-8"))
    assert {"t1", "t2"} == set(manifest["output_fingerprints"])
    human_where = ("--out-dir", str(tmp_path / "o_human")) if shape == "fixed" else ()
    human = CliRunner().invoke(
        app, ["run", str(yml), "--chunked", "--chunk-size", "1", *human_where]
    )
    assert human.exit_code == 0, human.output[-400:]
    assert "t1.csv" in human.output and "t2.csv" in human.output
    # A failed table: no path anywhere, and the old evidence file is untouched.
    evidence.write_text('{"old": true}\n', encoding="utf-8")
    _stream(monkeypatch, request, fail="t2", after=1)
    failed = _chunked(yml, *where, "--evidence-out", str(evidence))
    assert failed.exit_code == 3, failed.output[-400:]
    assert json.loads(evidence.read_text(encoding="utf-8")) == {"old": True}
    assert set(_shown(failed).values()) <= {None}


@posix
def test_ck10_an_uncertain_final_sync_still_delivers_and_shows_no_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _root, yml = _proj(tmp_path)
    out = tmp_path / "o"
    real = _batch.publish_staged

    def committed_then_unsure(*args, **kwargs):
        real(*args, **kwargs)
        raise AtomicWriteError(_atomic.ATOMIC_SYNC_FAILED, errno.EIO)

    monkeypatch.setattr(_batch, "publish_staged", committed_then_unsure)
    result = _chunked(yml, "--out-dir", str(out))
    assert result.exit_code == 0, result.output[-400:]
    assert "folder_commit_uncertain" in result.output
    assert set(_shown(result).values()) == {None}
    assert _names(out) == ["t1.csv", "t2.csv"]
    assert len((out / "t1.csv").read_text(encoding="utf-8").splitlines()) == 5


@posix
@pytest.mark.parametrize("fault", ["stream", "replace", "journal", "busy"])
def test_ck11_no_failure_text_carries_a_cell_value_or_a_staged_name(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fault: str, request: pytest.FixtureRequest
) -> None:
    _root, yml = _proj(tmp_path, cell=SENTINEL)
    out = tmp_path / "o"
    _old(out, ["t1.csv", "t2.csv"])
    args: list[str] = ["--out-dir", str(out)]
    if fault == "stream":
        _stream(monkeypatch, request, fail="t2", after=1, exc=RuntimeError(f"bad {SENTINEL}"))
        result = _chunked(yml, *args)
    elif fault == "replace":
        with _fail_batch_replace(2):
            result = _chunked(yml, *args)
    elif fault == "journal":
        _crash_at_commit(out, "t1.csv")
        (out / "t1.csv").write_bytes(b"someone else's file")
        result = _chunked(yml, *args)
    else:
        live = tmp_path / "e.json"
        with _hold(live):
            result = _chunked(yml, *args, "--evidence-out", str(live))
    assert result.exit_code == 3, result.output[-400:]
    assert SENTINEL not in result.output
    assert STAGE not in result.output


# --- AT-CK12 to AT-CK14 (what is pinned, and what the retry closes) ---------------------------


@posix
def test_ck12_pin_a_non_posix_run_keeps_the_first_file_when_the_second_rename_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root, yml = _proj(tmp_path)
    monkeypatch.setattr(_pointer, "_pointer_supported", lambda: False)
    real = _atomic._publish
    final = {"n": 0}

    def second_fails(tmp, real_path, bits, mode):
        if Path(real_path).name in ("t1.csv", "t2.csv"):
            final["n"] += 1
            if final["n"] == 2:
                raise OSError(errno.EIO, "disk fault")
        return real(tmp, real_path, bits, mode)

    with mock.patch.object(_atomic, "_publish", second_fails):
        result = _chunked(yml)
    assert result.exit_code == 3, result.output[-400:]
    assert latest(root) is None
    (folder,) = runs(root)  # K1: the first file stays at its final path in a non-current folder
    assert [p.name for p in folder.glob("*.csv")] == ["t1.csv"]


@posix
def test_ck13_pin_an_all_empty_fixed_run_keeps_the_old_files_and_shows_no_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, request: pytest.FixtureRequest
) -> None:
    _root, yml = _proj(tmp_path)
    out = tmp_path / "o"
    _old(out, ["t1.csv", "t2.csv"])
    before = {"t1": hash_file(out / "t1.csv"), "t2": hash_file(out / "t2.csv")}
    evidence = tmp_path / "e.json"
    _stream(monkeypatch, request, empty=("t1", "t2"))
    result = _chunked(yml, "--out-dir", str(out), "--evidence-out", str(evidence))
    assert (out / "t1.csv").read_bytes() == b"old-t1.csv"
    assert (out / "t2.csv").read_bytes() == b"old-t2.csv"
    assert set(_shown(result).values()) <= {None}
    if evidence.exists():  # K2: the manifest hashes the old file, as it does on main
        prints = json.loads(evidence.read_text(encoding="utf-8"))["output_fingerprints"]
        assert {n: prints[n]["fingerprint"] for n in before} == before


@posix
def test_ck14_an_unappliable_journal_stops_a_run_whose_sources_are_all_empty(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, request: pytest.FixtureRequest
) -> None:
    _root, yml = _proj(tmp_path)
    out = tmp_path / "o"
    _old(out, ["t1.csv"])
    _crash_at_commit(out, "t1.csv", "t2.csv")
    new_t1 = (out / "t1.csv").read_bytes()

    def stuck(self: FolderJournal, hold: object) -> None:
        raise AtomicWriteError(_atomic.ATOMIC_ROLLBACK_INCOMPLETE)

    monkeypatch.setattr(FolderJournal, "recover", stuck)
    _stream(monkeypatch, request, empty=("t1", "t2"))
    result = _chunked(yml, "--out-dir", str(out))
    assert result.exit_code == 3, result.output[-400:]
    assert "publication_failed" in result.output
    assert (out / "t1.csv").read_bytes() == new_t1
    assert _journal(out)


@posix
def test_ck15_evidence_fingerprints_the_files_a_recovery_retry_restored(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, request: pytest.FixtureRequest
) -> None:
    _root, yml = _proj(tmp_path)
    out = tmp_path / "o"
    _old(out, ["t1.csv"])
    _crash_at_commit(out, "t1.csv", "t2.csv")  # t1 holds new bytes, t2 is a stray new file
    real = FolderJournal.recover
    calls: list[int] = []

    def fail_once(self: FolderJournal, hold: object) -> None:
        calls.append(1)
        if len(calls) == 1:
            raise AtomicWriteError(_atomic.ATOMIC_ROLLBACK_INCOMPLETE)
        real(self, hold)

    monkeypatch.setattr(FolderJournal, "recover", fail_once)
    _stream(monkeypatch, request, empty=("t1", "t2"))
    evidence = tmp_path / "e.json"
    result = _chunked(yml, "--out-dir", str(out), "--evidence-out", str(evidence))
    assert result.exit_code == 0, result.output[-400:]
    assert len(calls) >= 2
    assert (out / "t1.csv").read_bytes() == b"old-t1.csv"  # the retry restored it
    prints = json.loads(evidence.read_text(encoding="utf-8"))["output_fingerprints"]
    assert prints["t1"]["fingerprint"] == hash_file(out / "t1.csv")


@posix
@pytest.mark.parametrize("library", [[], ["--no-library"]], ids=["library", "no_library"])
def test_ck16_a_chunked_run_refuses_an_existing_fifo_as_the_plain_run_does(
    tmp_path: Path, library: list[str]
) -> None:
    import threading

    _root, yml = _proj(tmp_path, tables=1)
    out = tmp_path / "o"
    out.mkdir()
    os.mkfifo(out / "t1.csv")
    done: list[object] = []
    worker = threading.Thread(
        target=lambda: done.append(_chunked(yml, "--out-dir", str(out), *library)), daemon=True
    )
    worker.start()
    worker.join(timeout=30)
    if worker.is_alive():  # a run that opens the FIFO blocks for a reader: free it, then fail
        with contextlib.suppress(OSError):
            os.close(os.open(out / "t1.csv", os.O_RDONLY | os.O_NONBLOCK))
        worker.join(timeout=5)
        pytest.fail("the run blocked on the FIFO")
    result = done[0]
    assert result.exit_code == 3, result.output[-400:]  # type: ignore[attr-defined]
    assert stat.S_ISFIFO(os.lstat(out / "t1.csv").st_mode)
    assert _names(out) == ["t1.csv"]


@posix
@pytest.mark.parametrize("library", [[], ["--no-library"]], ids=["library", "no_library"])
def test_ck16c_an_empty_source_still_refuses_an_existing_fifo(
    tmp_path: Path, library: list[str]
) -> None:
    import threading

    import pyarrow as pa

    from tests.csv_sources import file_source

    root, yml = _proj(tmp_path, tables=1)
    src = root / "empty.parquet"
    pq.write_table(pa.table({"code": pa.array([], pa.string())}), src)
    cfg = yaml.safe_load(yml.read_text(encoding="utf-8"))
    cfg["sources"]["t1"] = file_source(src, "parquet")
    yml.write_text(yaml.safe_dump(cfg), encoding="utf-8")
    out = tmp_path / "o"
    out.mkdir()
    os.mkfifo(out / "t1.csv")
    done: list[object] = []
    worker = threading.Thread(
        target=lambda: done.append(_chunked(yml, "--out-dir", str(out), *library)), daemon=True
    )
    worker.start()
    worker.join(timeout=30)
    if worker.is_alive():  # a run that opens the FIFO blocks for a reader: free it, then fail
        with contextlib.suppress(OSError):
            os.close(os.open(out / "t1.csv", os.O_RDONLY | os.O_NONBLOCK))
        worker.join(timeout=5)
        pytest.fail("the run blocked on the FIFO")
    result = done[0]
    assert result.exit_code == 3, result.output[-400:]  # type: ignore[attr-defined]
    assert stat.S_ISFIFO(os.lstat(out / "t1.csv").st_mode)
    assert _names(out) == ["t1.csv"]


@posix
def test_ck18_a_chunked_target_in_a_new_subfolder_is_delivered(tmp_path: Path) -> None:
    _root, yml = _proj(tmp_path, tables=1)
    cfg = yaml.safe_load(yml.read_text(encoding="utf-8"))
    cfg["targets"]["t1"]["path"] = "nested/t1.csv"
    yml.write_text(yaml.safe_dump(cfg), encoding="utf-8")
    out = tmp_path / "o"
    result = _chunked(yml, "--out-dir", str(out))
    assert result.exit_code == 0, result.output[-400:]
    assert (out / "nested" / "t1.csv").is_file()


@posix
def test_ck15b_a_retry_with_a_slot_still_fingerprints_the_restored_files(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, request: pytest.FixtureRequest
) -> None:
    _root, yml = _proj(tmp_path)
    out = tmp_path / "o"
    _old(out, ["t1.csv"])
    _crash_at_commit(out, "t1.csv", "t2.csv")
    real = FolderJournal.recover
    calls: list[int] = []

    def fail_once(self: FolderJournal, hold: object) -> None:
        calls.append(1)
        if len(calls) == 1:
            raise AtomicWriteError(_atomic.ATOMIC_ROLLBACK_INCOMPLETE)
        real(self, hold)

    monkeypatch.setattr(FolderJournal, "recover", fail_once)
    _stream(monkeypatch, request, empty=("t1",))  # t2 has a slot
    evidence = tmp_path / "e.json"
    result = _chunked(yml, "--out-dir", str(out), "--evidence-out", str(evidence))
    assert result.exit_code == 0, result.output[-400:]
    assert (out / "t1.csv").read_bytes() == b"old-t1.csv"
    prints = json.loads(evidence.read_text(encoding="utf-8"))["output_fingerprints"]
    assert prints["t1"]["fingerprint"] == hash_file(out / "t1.csv")


@posix
def test_ck14b_an_unappliable_journal_stops_a_run_that_has_a_slot_and_leaves_no_stage(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, request: pytest.FixtureRequest
) -> None:
    _root, yml = _proj(tmp_path)
    out = tmp_path / "o"
    _old(out, ["t1.csv"])
    _crash_at_commit(out, "t1.csv", "t2.csv")
    crashed = (out / "t1.csv").read_bytes()

    def stuck(self: FolderJournal, hold: object) -> None:
        raise AtomicWriteError(_atomic.ATOMIC_ROLLBACK_INCOMPLETE)

    monkeypatch.setattr(FolderJournal, "recover", stuck)
    _stream(monkeypatch, request, empty=("t1",))  # t2 has a slot
    evidence = tmp_path / "e.json"
    result = _chunked(yml, "--out-dir", str(out), "--evidence-out", str(evidence))
    assert result.exit_code == 3, result.output[-400:]
    assert "publication_failed" in result.output
    assert (out / "t1.csv").read_bytes() == crashed
    assert _journal(out)
    assert not [p for p in [*out.iterdir(), *tmp_path.iterdir()] if STAGE in p.name]
