"""S1b-1 SINK-WIRING: a plain `decoy run` hands the engine the target sink (AT-S1a, c, n, o, o2,
p, m-lite).

Each cell first proves the tables really streamed: the `TargetSink` spy saw `write_batches` for
them and `run_pipeline` returned no output for them. A cell whose precondition fails is a failure.
"""

from __future__ import annotations

import contextlib
import gzip
import sys
from decimal import Decimal
from pathlib import Path
from typing import Any
from unittest import mock

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
import yaml

from decoy.cli.io import _pointer, _targets
from tests.csv_sources import csv_source, file_source
from tests.e2e.delivery_sink._support import document, latest, run, runs
from tests.e2e.run_stream._support import install_probe, spy_sink
from tests.keyed_secret import TEST_MASK_SECRET_REF, secret_env

posix = pytest.mark.skipif(sys.platform == "win32", reason="the strict stage is POSIX only")
KINDS = [pytest.param("strict", marks=posix), "fixed", "pass_through"]
FORCE_OFF = "decoy.cli.run._sink_policy.sink_unused_reason"


def _project(
    tmp_path: Path, names: tuple[str, ...] = ("t1", "t2"), rows: int = 6, plain: bool = False
) -> Path:
    """A project of csv mask tables with relative targets; returns the pipeline."""
    root = tmp_path / ("plain" if plain else "proj")
    root.mkdir(parents=True)
    if not plain:
        (root / "decoy.yaml").write_text("kind: decoy-project/v1\n", encoding="utf-8")
    cfg: dict[str, Any] = {
        "version": 2,
        "global_settings": {"seed": 3, "mask_secret_ref": TEST_MASK_SECRET_REF},
        "sources": {},
        "tables": [],
        "targets": {},
    }
    for i, name in enumerate(names):
        src = root / f"in{i}.csv"
        src.write_text("code\n" + "".join(f"v{j}\n" for j in range(rows)), encoding="utf-8")
        cfg["sources"][name] = csv_source(src)
        cfg["tables"].append({"name": name, "columns": [{"name": "code", "strategy": "redact"}]})
        cfg["targets"][name] = {"type": "file", "format": "csv", "path": f"{name}.csv"}
    if plain:  # no project: a relative path lands beside the config, and quarantine is on
        cfg["quarantine"] = {
            "enabled": True,
            "output_path": "rows.jsonl",
            "triggers": ["format_error"],
        }
    yml = root / "pipeline.yaml" if plain else root / "pipelines" / "orders" / "pipeline.yaml"
    yml.parent.mkdir(parents=True, exist_ok=True)
    yml.write_text(yaml.safe_dump(cfg), encoding="utf-8")
    return yml


def _plain(tmp_path: Path) -> tuple[Path, Path]:
    yml = _project(tmp_path, plain=True)
    return yml, yml.parent / "rows.jsonl"


@pytest.fixture(autouse=True)
def _secret(monkeypatch: pytest.MonkeyPatch) -> None:
    for var, value in secret_env().items():
        monkeypatch.setenv(var, value)


def _invoke(kind: str, yml: Path, monkeypatch: pytest.MonkeyPatch, *args: str):
    if kind == "pass_through":
        monkeypatch.setattr(_pointer, "pointer_supported", lambda: False)
    if kind == "fixed":
        args = (*args, "--out-dir", str(yml.parents[2] / "fixed"))
    return run(yml, *args)


def _visible(kind: str, yml: Path) -> list[Path]:
    root = yml.parents[2]
    base = root / "fixed" if kind == "fixed" else root / "out"
    return sorted(p for p in base.rglob("*.csv") if p.is_file()) if base.exists() else []


def _assert_streamed(spy: Any, tables: list[str], *, resident: bool = False) -> None:
    assert spy.streamed == tables, spy.streamed
    assert spy.sink_passed == [True]
    if not resident:
        assert spy.outputs == [[]], "the engine returned a resident table"


def _source(tmp_path: Path, kind: str) -> tuple[dict, list[str]]:
    data = tmp_path / "data"
    data.mkdir(exist_ok=True)
    n = 300
    if kind == "csv_nullable_int":
        text = "id,name\n" + "".join(f"{'' if i % 7 == 0 else i},n{i}\n" for i in range(n))
        (data / "s.csv").write_text(text, encoding="utf-8")
        return csv_source(data / "s.csv"), ["id", "name"]
    if kind == "parquet_decimal":
        extra = pa.array([Decimal(i) / 100 for i in range(n)], pa.decimal128(10, 2))
    else:
        extra = pa.array([f"t{i % 5}" for i in range(n)]).dictionary_encode()
    pq.write_table(
        pa.table({"id": list(range(n)), "x": extra}), data / "s.parquet", row_group_size=60
    )
    return file_source(data / "s.parquet", "parquet"), ["id", "x"]


def _fixture_run(tmp_path: Path, label: str, source: dict, cols: list[str], target: str):
    root = tmp_path / label
    (root / "pipelines" / "p").mkdir(parents=True)
    (root / "decoy.yaml").write_text("kind: decoy-project/v1\n", encoding="utf-8")
    fmt = "parquet" if target.endswith("parquet") else "csv"
    cfg = {
        "version": 2,
        "global_settings": {"seed": 3},
        "sources": {"t": source},
        "tables": [
            {"name": "t", "columns": [{"name": c, "strategy": "passthrough"} for c in cols]}
        ],
        "targets": {"t": {"type": "file", "format": fmt, "path": target}},
    }
    yml = root / "pipelines" / "p" / "pipeline.yaml"
    yml.write_text(yaml.safe_dump(cfg), encoding="utf-8")
    return root, yml


def _delivered(root: Path, target: str) -> Any:
    (path,) = {p.resolve() for p in (root / "out").rglob(target) if p.is_file()}
    if target.endswith(".parquet"):
        table = pq.read_table(path)
        return table.schema, table.to_pylist()
    raw = path.read_bytes()
    return gzip.decompress(raw) if target.endswith(".gz") else raw


@posix
@pytest.mark.parametrize("target", ["t.csv", "t.csv.gz", "t.parquet"])
@pytest.mark.parametrize("kind", ["csv_nullable_int", "parquet_decimal", "parquet_dictionary"])
def test_at_s1a_the_sink_writes_the_bytes_the_resident_writer_writes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, kind: str, target: str
) -> None:
    source, cols = _source(tmp_path, kind)
    install_probe(monkeypatch, chunk_rows=50)
    spy = spy_sink(monkeypatch)
    root, yml = _fixture_run(tmp_path, "sink", source, cols, target)
    assert run(yml).exit_code == 0
    _assert_streamed(spy, ["t"])
    with mock.patch(FORCE_OFF, return_value="run.sink_unused.vault"):
        root2, yml2 = _fixture_run(tmp_path, "plain", source, cols, target)
        assert run(yml2).exit_code == 0
    assert spy.sink_passed == [True, False]
    assert _delivered(root, target) == _delivered(root2, target)


@pytest.mark.parametrize("kind", KINDS)
def test_at_s1c_a_fault_after_the_first_streamed_table_publishes_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, kind: str
) -> None:
    yml = _project(tmp_path)
    before: dict[Path, bytes] = {}
    if kind == "fixed":
        assert _invoke(kind, yml, monkeypatch).exit_code == 0
        before = {p: p.read_bytes() for p in _visible(kind, yml)}
    install_probe(monkeypatch, chunk_rows=1)
    spy = spy_sink(monkeypatch, fault_on=2)
    result = _invoke(kind, yml, monkeypatch)
    assert spy.fired and spy.raised and spy.streamed[:1] == ["t1"], spy.streamed
    assert result.exit_code == 3, result.output
    assert {p: p.read_bytes() for p in _visible(kind, yml)} == before
    root = yml.parents[2]
    assert not list(root.rglob("*_hold*")) and not list(root.rglob("._decoy*"))
    if kind != "fixed":
        assert runs(root) == [] and latest(root) is None


@pytest.mark.parametrize("kind", [pytest.param("strict", marks=posix), "fixed"])
def test_at_s1n_a_withheld_sink_run_follows_the_stage_rule(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, kind: str
) -> None:
    from decoy.cli.run import _deliver

    yml = _project(tmp_path)
    install_probe(monkeypatch, chunk_rows=1)
    spy = spy_sink(monkeypatch)
    with mock.patch.object(_deliver, "_enforced", lambda *a, **k: True):
        result = _invoke(kind, yml, monkeypatch, "--post-validate-enforce")
    _assert_streamed(spy, ["t1", "t2"], resident=True)
    assert result.exit_code == 4, result.output
    root = yml.parents[2]
    if kind == "strict":
        assert _visible(kind, yml) == [] and latest(root) is None
    else:
        assert sorted(p.name for p in _visible(kind, yml)) == ["t1.csv", "t2.csv"]


def test_at_s1n_a_withheld_sample_run_removes_its_scratch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from decoy.cli.run import _deliver
    from tests.e2e.sample._support import home_env, init_library, scratch_dirs
    from tests.e2e.sample._support import run as sample_run

    home_env(monkeypatch, tmp_path / "home")
    yml = _project(tmp_path)
    root = yml.parents[2]
    init_library(root)
    spy = spy_sink(monkeypatch)
    with mock.patch.object(_deliver, "_enforced", lambda *a, **k: True):
        result = sample_run(yml, "--sample", "5", "--post-validate-enforce")
    _assert_streamed(spy, ["t1", "t2"], resident=True)
    assert result.exit_code == 4, result.output[-400:]
    assert scratch_dirs(root) == []


def test_at_s1o_a_streamed_table_is_not_missing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    yml = _project(tmp_path, ("t1",))
    install_probe(monkeypatch, chunk_rows=1)
    spy = spy_sink(monkeypatch)
    result = run(yml)
    _assert_streamed(spy, ["t1"])
    assert result.exit_code == 0, result.output


@pytest.mark.parametrize("kind", [pytest.param("strict", marks=posix), "fixed"])
def test_at_s1o2_a_table_in_neither_place_still_refuses(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, kind: str
) -> None:
    yml = _project(tmp_path)
    install_probe(monkeypatch, chunk_rows=1)
    spy = spy_sink(monkeypatch, swallow="t2")
    result = _invoke(kind, yml, monkeypatch)
    assert spy.streamed == ["t1", "t2"] and spy.outputs == [[]]
    assert result.exit_code == 3, result.output
    assert "target.table_missing" in result.output
    assert _visible(kind, yml) == []
    assert latest(yml.parents[2]) is None


def _plant_quarantine(monkeypatch: pytest.MonkeyPatch, rows: int) -> list[bytes]:
    """Wrap the engine: write `rows` quarantine lines where it was told to and report them."""
    import decoy_engine

    real = decoy_engine.run_pipeline
    emitted: list[bytes] = []

    def wrapped(*args: Any, **kwargs: Any) -> Any:
        result = real(*args, **kwargs)
        path = kwargs.get("quarantine_path")
        if path is not None and rows:
            data = b'{"row": 1}\n' * rows
            Path(path).write_bytes(data)
            emitted.append(data)
            result.quality_metrics["quarantine"] = {"total_quarantined": rows, "output_path": path}
        return result

    monkeypatch.setattr(decoy_engine, "run_pipeline", wrapped)
    return emitted


def test_at_s1p_a_clean_pass_through_run_publishes_its_quarantine(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    yml, side = _plain(tmp_path)
    emitted = _plant_quarantine(monkeypatch, 1)
    install_probe(monkeypatch, chunk_rows=1)
    spy = spy_sink(monkeypatch)
    result = _invoke("pass_through", yml, monkeypatch)
    _assert_streamed(spy, ["t1", "t2"], resident=True)
    assert result.exit_code == 0, result.output
    (found,) = side.parent.rglob("rows.jsonl")
    assert found.read_bytes() == emitted[0]


def test_at_s1p_a_failed_table_replace_publishes_no_quarantine(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    yml, side = _plain(tmp_path)
    _plant_quarantine(monkeypatch, 1)
    install_probe(monkeypatch, chunk_rows=1)
    spy = spy_sink(monkeypatch)
    real, calls = _targets.staged_local_target, []

    @contextlib.contextmanager
    def last_replace_fails(path: Path):
        calls.append(path)
        with real(path) as tmp:
            yield tmp
            if len(calls) == 2:  # the final table's publish, when the deferred stack unwinds
                spy.fired = True
                raise OSError("replace failed")

    monkeypatch.setattr(_targets, "staged_local_target", last_replace_fails)
    result = _invoke("pass_through", yml, monkeypatch)
    assert spy.fired and spy.streamed == ["t1", "t2"], spy
    assert result.exit_code == 3, result.output
    left = {p.name for p in side.parent.rglob("*") if p.is_file()}
    assert not left & {"rows.jsonl", "t1.csv", "t2.csv"}, left
    assert not [p for p in (side.parent / "out").rglob("*") if p.name.startswith("._decoy")]


@posix
def test_at_s1m_lite_a_streamed_table_counts_in_json(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    yml = _project(tmp_path, ("sales@west",), rows=9)
    install_probe(monkeypatch, chunk_rows=2)
    spy = spy_sink(monkeypatch)
    result = run(yml)
    _assert_streamed(spy, ["sales@west"])
    assert result.exit_code == 0, result.output
    (table,) = document(result)["tables"]
    assert (table["outcome"], table["rows_source"], table["rows_out"]) == (
        "succeeded",
        "outputs",
        9,
    )
