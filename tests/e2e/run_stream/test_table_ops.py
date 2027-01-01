"""A job with table transforms runs in chunks through `decoy run` and delivers what the
whole-table run delivers; a job the engine does not admit keeps the whole table."""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.csv as pacsv
import pyarrow.parquet as pq
import pytest

from decoy.__main__ import app
from tests.csv_sources import file_source
from tests.e2e.run_stream._support import (
    install_probe,
    run_both,
    runner,
    write_config,
)
from tests.keyed_secret import TEST_MASK_SECRET_REF, secret_env

ROWS = 5_000
OPS: dict[str, list[dict[str, Any]]] = {
    # A text column: a csv source has no number type for the filter to compare with.
    "filter": [{"op": "filter", "expression": "first != 'f1'"}],
    "derive": [{"op": "derive", "column": "full", "expression": "first + ' ' + email"}],
    "drop_column": [{"op": "drop_column", "columns": ["note"]}],
    "limit": [{"op": "limit", "n": 1_200}],
}
OPS["all_four"] = [op for ops in list(OPS.values()) for op in ops]
# Dedupe on named columns keeps the first row of each pair of values.
OPS["dedupe_named"] = [{"op": "dedupe", "columns": ["first", "age"]}]


@pytest.fixture(autouse=True)
def _secret(monkeypatch: pytest.MonkeyPatch) -> None:
    for var, value in secret_env().items():
        monkeypatch.setenv(var, value)


def _table() -> pa.Table:
    return pa.table(
        {
            "id": pa.array(range(ROWS)),
            "age": pa.array([None if i % 97 == 5 else i * 7 % 90 for i in range(ROWS)]),
            "first": pa.array([f"f{i % 400}" for i in range(ROWS)]),
            "email": pa.array([f"user{i}@example.invalid" for i in range(ROWS)]),
            "note": pa.array([f"n{i % 13}" for i in range(ROWS)]),
        }
    )


def _build(
    tmp: Path, ops: list[dict[str, Any]], fmt: str, quarantine: bool = False
) -> Callable[[Path], tuple[Path, list[Path]]]:
    data = tmp / f"in.{fmt}"
    if fmt == "csv":
        pacsv.write_csv(_table(), data)
    else:
        pq.write_table(_table(), data, row_group_size=500)
    dropped = [op for op in ops if op["op"] == "drop_column"]
    names = {name for op in dropped for name in op["columns"]}
    columns = [
        {"name": "id", "strategy": "passthrough"},
        {"name": "age", "strategy": "passthrough"},
        {"name": "first", "strategy": "truncate", "provider_config": {"length": 2}},
        {"name": "email", "strategy": "hash", "namespace": "em"},
        {"name": "note", "strategy": "redact"},
    ]
    if any(op["op"] == "derive" for op in ops):
        columns.append({"name": "full", "strategy": "hash", "namespace": "full"})

    def build(out: Path) -> tuple[Path, list[Path]]:
        target = out / f"people.{fmt}"
        cfg = {
            "version": 2,
            "global_settings": {"seed": 5, "mask_secret_ref": TEST_MASK_SECRET_REF},
            "sources": {"people": file_source(data, fmt)},
            "tables": [
                {
                    "name": "people",
                    "columns": [c for c in columns if c["name"] not in names],
                    "transforms": ops,
                }
            ],
            "targets": {"people": {"type": "file", "format": fmt, "path": str(target)}},
        }
        if quarantine:  # its file belongs to the delivery folder of the target
            cfg["quarantine"] = {"enabled": True, "output_path": str(out / "q.jsonl")}
        return write_config(out / "p.yaml", cfg), [target]

    return build


def _lane_notes(monkeypatch: pytest.MonkeyPatch) -> list[Any]:
    """The engine's `table_ops` note of each run, `None` where it wrote none."""
    import decoy_engine

    real = decoy_engine.run_pipeline
    notes: list[Any] = []

    def run(config: object, sources: object, **kwargs: object) -> object:
        result = real(config, sources, **kwargs)
        notes.append(result.quality_metrics.get("table_ops"))
        return result

    monkeypatch.setattr(decoy_engine, "run_pipeline", run)
    return notes


def _rows(data: bytes, tmp: Path, fmt: str) -> pa.Table:
    path = tmp / f"read.{fmt}"
    path.write_bytes(data)
    if fmt == "csv":
        return pacsv.read_csv(path)
    return pq.read_table(path).replace_schema_metadata(None)


@pytest.mark.parametrize("fmt", ["csv", "parquet"])
@pytest.mark.parametrize("name", OPS)
def test_a_job_with_transforms_runs_in_chunks_with_todays_output(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, name: str, fmt: str
) -> None:
    install_probe(monkeypatch, chunk_rows=700)
    notes = _lane_notes(monkeypatch)

    lazy, base, _ = run_both(monkeypatch, tmp_path, _build(tmp_path, OPS[name], fmt))

    assert (lazy.exit_code, base.exit_code) == (0, 0), lazy.output + base.output
    # The first run took the lane; the second was handed tables read whole.
    assert notes == [{"lane": "stream"}, None]
    (got,), (want,) = lazy.files.values(), base.files.values()
    if fmt == "csv":
        assert got == want
    else:
        assert _rows(got, tmp_path, fmt).equals(_rows(want, tmp_path, fmt))


@pytest.mark.parametrize(
    ("quarantine", "args"), [(True, ()), (False, ("--fidelity",))], ids=["quarantine", "fidelity"]
)
def test_a_job_the_engine_does_not_admit_keeps_the_whole_table(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, quarantine: bool, args: tuple[str, ...]
) -> None:
    install_probe(monkeypatch, chunk_rows=700)
    notes = _lane_notes(monkeypatch)

    build = _build(tmp_path, OPS["filter"], "parquet", quarantine)
    lazy, base, _ = run_both(monkeypatch, tmp_path, build, args=args)

    assert (lazy.exit_code, base.exit_code) == (0, 0), lazy.output + base.output
    assert notes[0]["lane"] == "full_frame"
    (got,), (want,) = lazy.files.values(), base.files.values()
    assert _rows(got, tmp_path, "parquet").equals(_rows(want, tmp_path, "parquet"))


def test_the_plan_says_that_the_run_decides_from_the_data(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    install_probe(monkeypatch)
    monkeypatch.setenv("COLUMNS", "200")
    import decoy_engine

    real = decoy_engine.explain_pipeline

    def small(config: object, sources: object, **kwargs: object) -> object:
        kwargs.update(chunk_size_rows=700, auto_chunk_threshold_rows=1)
        return real(config, sources, **kwargs)

    monkeypatch.setattr(decoy_engine, "explain_pipeline", small)
    out = tmp_path / "out"
    out.mkdir()
    config, targets = _build(tmp_path, OPS["filter"], "parquet")(out)

    result = runner.invoke(app, ["run", str(config), "--explain-plan"])

    assert result.exit_code == 0, result.output
    shown = " ".join(result.output.split())
    assert "a run reads the columns the transforms name first and may run in chunks" in shown
    assert "table_ops" not in shown
    assert not targets[0].exists()


def test_the_card_the_evidence_and_the_result_count_the_rows_delivered(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    install_probe(monkeypatch, chunk_rows=700)
    notes = _lane_notes(monkeypatch)
    out = tmp_path / "out"
    out.mkdir()
    config, _ = _build(tmp_path, OPS["filter"], "parquet")(out)
    evidence, document = out / "evidence.json", out / "result.json"
    files = ["--evidence-out", str(evidence), "--result", str(document)]

    result = runner.invoke(app, ["run", str(config), "--json", *files])

    assert result.exit_code == 0, result.output
    assert notes == [{"lane": "stream"}]
    kept = ROWS - len(range(1, ROWS, 400))  # the rows whose `first` is not f1
    assert [t["rows"] for t in json.loads(result.stdout)["tables"]] == [kept]
    assert [t["rows_out"] for t in json.loads(document.read_text())["tables"]] == [kept]
    assert json.loads(evidence.read_text())["row_counts"] == {"people": kept}


@pytest.mark.parametrize("expression", ["first != 'f1'", "age > 1000"], ids=["stream", "fallback"])
def test_a_source_cut_short_after_the_first_read_leaves_the_target_as_it_was(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, expression: str
) -> None:
    from decoy_engine.execution.chunked import _table_ops_route

    install_probe(monkeypatch, chunk_rows=700)
    real = _table_ops_route.prepass_table_ops
    source = tmp_path / "in.parquet"

    def then_cut(*args: object, **kwargs: object) -> object:
        made = real(*args, **kwargs)
        other = tmp_path / "cut.parquet"
        other.write_bytes(source.read_bytes()[: source.stat().st_size // 2])
        other.replace(source)
        return made

    monkeypatch.setattr(_table_ops_route, "prepass_table_ops", then_cut)
    out = tmp_path / "out"
    out.mkdir()
    ops = [{"op": "filter", "expression": expression}]
    config, (target,) = _build(tmp_path, ops, "parquet")(out)
    target.write_bytes(b"as it was")

    result = runner.invoke(app, ["run", str(config), "--json"])

    assert result.exit_code == 3, result.output
    assert "lazy_source_changed" in result.output
    assert target.read_bytes() == b"as it was"


def test_the_plan_of_a_sorting_job_offers_no_chunks(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import decoy_engine

    real = decoy_engine.explain_pipeline

    def small(config: object, sources: object, **kwargs: object) -> object:
        kwargs.update(chunk_size_rows=700, auto_chunk_threshold_rows=1)
        return real(config, sources, **kwargs)

    monkeypatch.setattr(decoy_engine, "explain_pipeline", small)
    monkeypatch.setenv("COLUMNS", "200")
    out = tmp_path / "out"
    out.mkdir()
    config, _ = _build(tmp_path, [{"op": "sort", "by": ["age"]}], "parquet")(out)

    result = runner.invoke(app, ["run", str(config), "--explain-plan"])

    assert result.exit_code == 0, result.output
    assert "may run in chunks" not in " ".join(result.output.split())
