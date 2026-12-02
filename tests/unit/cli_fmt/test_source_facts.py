"""`pipeline_source_facts`: which sources of a config give the compile a schema, and which do not."""

from __future__ import annotations

import os
import threading
from pathlib import Path
from typing import NoReturn

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from decoy_engine.contracts.column_shape import NO_SOURCES

from decoy.cli.io import pipeline_source_facts

SCHEMA = pa.schema([("id", pa.int64()), ("balance", pa.float64())])


def _write(path: Path) -> Path:
    pq.write_table(pa.table({"id": [1, 2], "balance": [1.5, 2.5]}, schema=SCHEMA), path)
    return path


def _parquet(path: str) -> dict[str, str]:
    return {"type": "file", "format": "parquet", "path": path}


def test_a_parquet_table_maps_to_its_footer_schema(tmp_path: Path) -> None:
    _write(tmp_path / "t.parquet")
    facts = pipeline_source_facts(
        {"sources": {"t": _parquet(str(tmp_path / "t.parquet"))}}, tmp_path
    )
    assert dict(facts.schemas) == {"t": SCHEMA}
    assert facts.resident == frozenset({"t"})


def test_a_relative_path_resolves_against_the_base_dir(tmp_path: Path) -> None:
    (tmp_path / "data").mkdir()
    _write(tmp_path / "data" / "t.parquet")
    facts = pipeline_source_facts({"sources": {"t": _parquet("data/t.parquet")}}, tmp_path)
    assert dict(facts.schemas) == {"t": SCHEMA}


def test_an_entry_without_type_file_is_skipped(tmp_path: Path) -> None:
    """The run resolves and reads only `type: file` entries, so the facts follow the same rule."""
    _write(tmp_path / "t.parquet")
    entry = {"format": "parquet", "path": str(tmp_path / "t.parquet")}
    assert pipeline_source_facts({"sources": {"t": entry}}, tmp_path) == NO_SOURCES


def test_csv_and_fixed_width_get_no_facts(tmp_path: Path) -> None:
    """A table in the facts is resident, and a resident table is shaped by its Arrow type, so a
    CSV table here would lose its text rule."""
    (tmp_path / "t.csv").write_text("id,balance\n1,1.5\n", encoding="utf-8")
    sources = {
        "c": {"type": "file", "format": "csv", "path": str(tmp_path / "t.csv")},
        "f": {"type": "file", "format": "fixed_width", "path": str(tmp_path / "t.csv")},
    }
    facts = pipeline_source_facts({"sources": sources}, tmp_path)
    assert dict(facts.schemas) == {}
    assert facts.resident == frozenset()


@pytest.mark.parametrize("kind", ["s3", "gcs"])
def test_cloud_sources_are_skipped(kind: str, tmp_path: Path) -> None:
    entry = {"type": kind, "format": "parquet", "path": f"{kind}://bucket/t.parquet"}
    assert pipeline_source_facts({"sources": {"t": entry}}, tmp_path) == NO_SOURCES


def test_a_staged_table_is_skipped_and_its_file_never_opened(tmp_path: Path) -> None:
    _write(tmp_path / "staged.parquet")
    _write(tmp_path / "other.parquet")
    sources = {"t": _parquet("staged.parquet"), "u": _parquet("other.parquet")}
    facts = pipeline_source_facts({"sources": sources}, tmp_path, staged={"t"})
    assert set(facts.schemas) == {"u"}


@pytest.mark.parametrize("sources", [None, [], "x", 3, {"t": None}, {"t": "path"}, {"t": {}}])
def test_a_config_with_no_usable_sources_equals_no_sources(sources: object, tmp_path: Path) -> None:
    assert pipeline_source_facts({"sources": sources}, tmp_path) == NO_SOURCES


def test_a_config_with_no_sources_key_equals_no_sources(tmp_path: Path) -> None:
    assert pipeline_source_facts({}, tmp_path) == NO_SOURCES


@pytest.mark.parametrize("path", [None, "", 3])
def test_an_entry_with_no_usable_path_is_skipped(path: object, tmp_path: Path) -> None:
    entry = {"type": "file", "format": "parquet", "path": path}
    assert pipeline_source_facts({"sources": {"t": entry}}, tmp_path) == NO_SOURCES


@pytest.mark.parametrize("exc", [OSError, ValueError, RuntimeError, pa.ArrowInvalid])
def test_an_unreadable_footer_gives_no_facts_and_no_exception(
    exc: type[Exception], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def refuse(path: Path) -> NoReturn:
        raise exc(f"cannot read {path}")

    monkeypatch.setattr("decoy.cli.io._source_facts.parquet_schema", refuse)
    _write(tmp_path / "t.parquet")
    sources = {"t": _parquet(str(tmp_path / "t.parquet"))}
    assert pipeline_source_facts({"sources": sources}, tmp_path) == NO_SOURCES


def test_a_real_missing_directory_and_garbage_file_give_no_facts(tmp_path: Path) -> None:
    (tmp_path / "dir.parquet").mkdir()
    (tmp_path / "bad.parquet").write_bytes(bytes(range(256)) * 4)
    sources = {
        "missing": _parquet("absent.parquet"),
        "dir": _parquet("dir.parquet"),
        "bad": _parquet("bad.parquet"),
    }
    assert pipeline_source_facts({"sources": sources}, tmp_path) == NO_SOURCES


def test_any_other_exception_is_a_defect_and_propagates(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken(path: Path) -> NoReturn:
        raise KeyError("defect")

    monkeypatch.setattr("decoy.cli.io._source_facts.parquet_schema", broken)
    _write(tmp_path / "t.parquet")
    with pytest.raises(KeyError):
        pipeline_source_facts({"sources": {"t": _parquet("t.parquet")}}, tmp_path)


def _loop(tmp_path: Path, name: str = "loop.parquet") -> str:
    """A relative symlink that points at itself; resolving it raises on Python 3.11."""
    (tmp_path / name).symlink_to(name)
    return name


def test_a_symlink_loop_on_an_excluded_source_costs_nothing(tmp_path: Path) -> None:
    """Staged, CSV, fixed-width and cloud entries are skipped before their path is touched."""
    _write(tmp_path / "ok.parquet")
    loop = _loop(tmp_path)
    sources = {
        "ok": _parquet("ok.parquet"),
        "staged": _parquet(loop),
        "csv": {"type": "file", "format": "csv", "path": loop},
        "fw": {"type": "file", "format": "fixed_width", "path": loop},
        "cloud": {"type": "s3", "format": "parquet", "path": loop},
    }
    facts = pipeline_source_facts({"sources": sources}, tmp_path, staged={"staged"})
    assert set(facts.schemas) == {"ok"}


def test_a_symlink_loop_on_an_eligible_source_gives_no_facts_for_it_alone(tmp_path: Path) -> None:
    _write(tmp_path / "ok.parquet")
    sources = {"ok": _parquet("ok.parquet"), "bad": _parquet(_loop(tmp_path))}
    facts = pipeline_source_facts({"sources": sources}, tmp_path)
    assert set(facts.schemas) == {"ok"}


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="needs os.mkfifo")
def test_an_idle_fifo_is_never_opened(tmp_path: Path) -> None:
    os.mkfifo(tmp_path / "pipe.parquet")
    result: list[object] = []
    worker = threading.Thread(
        target=lambda: result.append(
            pipeline_source_facts({"sources": {"t": _parquet("pipe.parquet")}}, tmp_path)
        ),
        daemon=True,
    )
    worker.start()
    worker.join(timeout=20)
    assert not worker.is_alive(), "the footer read blocked on a FIFO with no writer"
    assert result == [NO_SOURCES]
