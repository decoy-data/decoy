"""A chunked run keeps one type per text column when a whole chunk of it is empty.

A CSV source reads text as strings, so an all-empty chunk could reach the writer as an Arrow
`null` column while the other chunks are string. Parquet needs one schema for the file. The run
must exit 0 and write the same rows as the plain run, on the default route and on the pandas
oracle leg (`--no-native`). The oracle leg is checked against the engine's route evidence; the
default route is native only where the compiled companion is present.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import decoy_engine
import pyarrow as pa
import pyarrow.parquet as pq
import pytest
import yaml
from typer.testing import CliRunner

from decoy.__main__ import app
from tests.csv_sources import csv_source
from tests.keyed_secret import TEST_MASK_SECRET_REF

pytestmark = pytest.mark.usefixtures("mask_secret")

runner = CliRunner()

# Chunk size 2: the empty cells fill a whole chunk, first or middle.
_CASES = {
    "empty-middle-chunk": ["a", "b", "", "", "c", "d"],
    "empty-first-chunk": ["", "", "a", "b", "c", "d"],
}
_ROUTES = {"native": [], "pandas-oracle": ["--no-native"]}


def _config(tmp_path: Path, notes: list[str], out: Path, fmt: str) -> Path:
    src = tmp_path / "in.csv"
    lines = ["id,note"] + [f"id{i},{n}" for i, n in enumerate(notes)]
    src.write_text("\n".join(lines) + "\n", encoding="utf-8")
    cfg = {
        "version": 2,
        "global_settings": {"seed": 42, "mask_secret_ref": TEST_MASK_SECRET_REF},
        "sources": {"t": csv_source(src)},
        "tables": [
            {
                "name": "t",
                "columns": [
                    {"name": "id", "strategy": "hash", "namespace": "id_ns"},
                    {"name": "note", "strategy": "passthrough"},
                ],
            }
        ],
        "targets": {"t": {"type": "file", "format": fmt, "path": str(out)}},
    }
    path = tmp_path / f"{out.stem}.yaml"
    path.write_text(yaml.safe_dump(cfg), encoding="utf-8")
    return path


@pytest.fixture
def evidence(monkeypatch: pytest.MonkeyPatch) -> list[Any]:
    """The route evidence of every chunked table the run opened."""
    sinks: list[Any] = []
    real = decoy_engine.run_mask_chunked

    def spy(*args: object, **kwargs: object) -> object:
        sinks.append(kwargs.get("route_evidence_sink"))
        return real(*args, **kwargs)

    monkeypatch.setattr(decoy_engine, "run_mask_chunked", spy)
    return sinks


def _ran_native(sinks: list[Any]) -> bool:
    found = [e for s in sinks for e in (s or [])]
    assert found, "the run left no route evidence"
    return all(e.compiled_kernel_executed or e.pool_select_executed for e in found)


@pytest.mark.parametrize("flags", _ROUTES.values(), ids=_ROUTES.keys())
@pytest.mark.parametrize("notes", _CASES.values(), ids=_CASES.keys())
def test_chunked_parquet_with_an_empty_text_chunk(
    tmp_path: Path, notes: list[str], flags: list[str], evidence: list[Any]
) -> None:
    plain = tmp_path / "plain.parquet"
    chunked = tmp_path / "chunked.parquet"
    first = runner.invoke(app, ["run", str(_config(tmp_path, notes, plain, "parquet"))])
    assert first.exit_code == 0, first.output
    cfg = _config(tmp_path, notes, chunked, "parquet")
    second = runner.invoke(app, ["run", str(cfg), "--chunked", "--chunk-size", "2", *flags])
    assert second.exit_code == 0, second.output
    if flags:
        assert not _ran_native(evidence)  # the oracle leg ran, not the compiled kernels
    got, want = pq.read_table(chunked), pq.read_table(plain)
    assert got.num_rows == want.num_rows == len(notes)
    assert not pa.types.is_null(got.schema.field("note").type)
    assert got.column("note").to_pylist() == want.column("note").to_pylist()


@pytest.mark.parametrize("notes", _CASES.values(), ids=_CASES.keys())
def test_chunked_csv_with_an_empty_text_chunk(tmp_path: Path, notes: list[str]) -> None:
    plain = tmp_path / "plain.csv"
    chunked = tmp_path / "chunked.csv"
    first = runner.invoke(app, ["run", str(_config(tmp_path, notes, plain, "csv"))])
    assert first.exit_code == 0, first.output
    second = runner.invoke(
        app,
        ["run", str(_config(tmp_path, notes, chunked, "csv")), "--chunked", "--chunk-size", "2"],
    )
    assert second.exit_code == 0, second.output
    assert chunked.read_bytes() == plain.read_bytes()
