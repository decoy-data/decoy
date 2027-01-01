"""A linked masking job writes its tables through the target sink, and the engine checks the keys
it wrote before anything is published.

Each cell compares against the run that holds its tables, and first proves the other one really
streamed. The three sample jobs run on the committed Synthea subset.
"""

from __future__ import annotations

import json
import shutil
from collections.abc import Iterable, Iterator
from pathlib import Path
from unittest import mock

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
import yaml
from click.testing import Result

from decoy.__main__ import app
from decoy.cli.io import _pointer
from tests.e2e.delivery_sink._support import document, latest, run, runner, runs
from tests.e2e.run_stream._support import SinkSpy, spy_sink
from tests.e2e.run_stream.test_sink_wiring import FORCE_OFF, posix
from tests.e2e.synthea._support import NATIVE_ARGS, SMALL, new_project
from tests.keyed_secret import TEST_MASK_SECRET_REF, secret_env

pytestmark = posix

JOBS = Path(__file__).resolve().parents[3] / "docs/qa/prodsim"
SAMPLES = {
    "synthea": SMALL / "mask.yaml",
    "prodsim-linked": JOBS / "mask-linked.yaml",
    "prodsim-dates": JOBS / "mask-dates.yaml",
}
# These declare `observations.units` as text. A declared column type keeps a linked job held.
DECLARED_TYPE = ("prodsim-linked", "prodsim-dates")


@pytest.fixture(autouse=True)
def _secret(monkeypatch: pytest.MonkeyPatch) -> None:
    for var, value in secret_env().items():
        monkeypatch.setenv(var, value)


def _sample(root: Path, name: str) -> Path:
    project = new_project(root, *(path.name for path in SMALL.glob("*.csv")))
    return Path(shutil.copy(SAMPLES[name], project / "pipeline.yaml"))


def _args(*more: str) -> tuple[str, ...]:
    return ("--mask-secret", TEST_MASK_SECRET_REF, *NATIVE_ARGS, *more)


def _resident(yml: Path, *args: str):
    """The run as it was: no sink, every table held."""
    with mock.patch(FORCE_OFF, return_value="run.sink_unused.vault"):
        return run(yml, *args)


def _capture_reports(monkeypatch: pytest.MonkeyPatch) -> list[object]:
    """The engine's key report of each run."""
    import decoy_engine

    found: list[object] = []
    real = decoy_engine.run_pipeline

    def spied(*args: object, **kwargs: object) -> object:
        result = real(*args, **kwargs)
        report = result.quality_metrics["post_scan_integrity"]
        found.append((report["keys"], report["verdict"]))
        return result

    monkeypatch.setattr(decoy_engine, "run_pipeline", spied)
    return found


def _envelope(result: Result) -> dict[str, object]:
    return json.loads(result.output[result.output.index("{") :])


def _folder(result: Result) -> Path:
    return Path(_envelope(result)["output_dir"])


def _contents(folder: Path) -> dict[str, object]:
    found: dict[str, object] = {}
    for path in sorted(folder.rglob("*")):
        if path.suffix == ".csv":
            found[path.name] = path.read_bytes()
        elif path.suffix == ".parquet":
            table = pq.read_table(path)
            found[path.name] = (table.schema.remove_metadata(), table.to_pylist())
    return found


def _tables_of(yml: Path) -> list[str]:
    return sorted(yaml.safe_load(yml.read_text(encoding="utf-8"))["targets"])


def _assert_streamed(spy: SinkSpy, yml: Path) -> None:
    assert spy.sink_passed[-1] is True
    assert sorted(set(spy.streamed)) == _tables_of(yml)
    assert spy.outputs[-1] == [], "the engine returned a resident table"


@pytest.mark.parametrize("name", list(SAMPLES))
def test_a_sample_job_streams_and_delivers_what_it_did_held(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    reports = _capture_reports(monkeypatch)
    held = _resident(_sample(tmp_path / "held", name), *_args())
    assert held.exit_code == 0, held.output
    yml = _sample(tmp_path / "sink", name)
    spy = spy_sink(monkeypatch)

    result = run(yml, *_args())

    assert result.exit_code == 0, result.output
    if name in DECLARED_TYPE:
        assert spy.sink_passed[-1] is False
    else:
        _assert_streamed(spy, yml)
    assert _contents(_folder(result)) == _contents(_folder(held))
    assert len(reports) == 2 and reports[0] == reports[1]


# The two-table job of the delivery cells ------------------------------------------------------


def _linked(root: Path, *, rows: int = 40) -> Path:
    project = root / "proj"
    folder = project / "pipelines" / "orders"
    folder.mkdir(parents=True)
    (project / "decoy.yaml").write_text("kind: decoy-project/v1\n", encoding="utf-8")
    _sources(project, [f"k{i}" for i in range(rows)])
    source = {"type": "file", "format": "csv", "has_header": True}
    hashed = {"strategy": "hash", "namespace": "k", "dtype": "string"}  # `--chunked` needs it
    cfg = {
        "version": 2,
        "global_settings": {"seed": 2, "mask_secret_ref": TEST_MASK_SECRET_REF},
        "sources": {n: {**source, "path": f"../../{n}.csv"} for n in ("a", "b")},
        "tables": [
            {"name": "a", "columns": [{**hashed, "name": "id"}]},
            {"name": "b", "columns": [{**hashed, "name": "a_id"}]},
        ],
        "relationships": [
            {
                "parent": {"table": "a", "columns": ["id"]},
                "children": [{"table": "b", "columns": ["a_id"]}],
                "orphan_policy": "remap",  # the one policy `--chunked` takes
                "namespace": "k",
            }
        ],
        "targets": {n: {"type": "file", "format": "csv", "path": f"{n}.csv"} for n in ("a", "b")},
    }
    yml = folder / "pipeline.yaml"
    yml.write_text(yaml.safe_dump(cfg), encoding="utf-8")
    return yml


def _sources(project: Path, keys: list[str]) -> None:
    (project / "a.csv").write_text("id\n" + "".join(f"{k}\n" for k in keys), encoding="utf-8")
    (project / "b.csv").write_text("a_id\n" + "".join(f"{k}\n" for k in keys), encoding="utf-8")


def _live(kind: str, yml: Path) -> dict[str, bytes]:
    root = yml.parents[2]
    base = root / "fixed" if kind == "fixed" else root / "out"
    return {p.relative_to(base).name: p.read_bytes() for p in sorted(base.rglob("*.csv"))}


def _flags(kind: str, yml: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[str, ...]:
    if kind == "pass_through":
        monkeypatch.setattr(_pointer, "pointer_supported", lambda: False)
    return ("--out-dir", str(yml.parents[2] / "fixed")) if kind == "fixed" else ()


@pytest.mark.parametrize("kind", ["fixed", "pass_through"])
def test_a_second_run_replaces_the_first(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, kind: str
) -> None:
    yml = _linked(tmp_path)
    flags = _flags(kind, yml, monkeypatch)
    assert run(yml, *flags).exit_code == 0
    first = _live(kind, yml)
    _sources(yml.parents[2], [f"n{i}" for i in range(25)])
    spy = spy_sink(monkeypatch)

    result = run(yml, *flags)

    assert result.exit_code == 0, result.output
    _assert_streamed(spy, yml)
    second = _live(kind, yml)
    assert second != first
    assert _resident(yml, *flags).exit_code == 0
    assert _live(kind, yml) == second


def test_a_failure_at_the_second_replacement_leaves_what_the_held_run_leaves(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from decoy.cli.io import _delivery

    real = _delivery.publish_one
    left = []
    for label in ("held", "sink"):
        yml = _linked(tmp_path / label)
        flags = _flags("pass_through", yml, monkeypatch)
        monkeypatch.setattr(_delivery, "publish_one", real)
        assert run(yml, *flags).exit_code == 0
        _sources(yml.parents[2], [f"n{i}" for i in range(25)])
        calls: list[int] = []

        def second_fails(*args: object, _calls: list[int] = calls, **kwargs: object) -> object:
            _calls.append(1)
            if len(_calls) == 2:
                raise OSError(5, "made to fail")
            return real(*args, **kwargs)

        monkeypatch.setattr(_delivery, "publish_one", second_fails)
        spy = spy_sink(monkeypatch)
        result = (_resident if label == "held" else run)(yml, *flags)
        assert spy.sink_passed == [label == "sink"] and len(calls) == 2
        left.append((result.exit_code, _live("pass_through", yml)))
    assert left[0] == left[1] and left[0][0] != 0


def _orphan_in_what_is_written(monkeypatch: pytest.MonkeyPatch) -> list[int]:
    from decoy_engine.validators import _sink as observers

    real = observers._ObservedStreamingSink.write_batches
    fired: list[int] = []

    def stray(batches: Iterable[pa.RecordBatch]) -> Iterator[pa.RecordBatch]:
        for batch in batches:
            fired.append(1)
            broken = pa.array(["no-parent"] * batch.num_rows, batch.schema.field("a_id").type)
            yield batch.set_column(0, batch.schema.field(0), broken)

    def write_batches(
        self: object, table: str, batches: Iterable[pa.RecordBatch], *, schema: pa.Schema
    ) -> None:
        real(self, table, stray(batches) if table == "b" else batches, schema=schema)

    monkeypatch.setattr(observers._ObservedStreamingSink, "write_batches", write_batches)
    return fired


def test_an_orphan_in_what_is_written_publishes_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    yml = _linked(tmp_path)
    root = yml.parents[2]
    assert run(yml).exit_code == 0
    before = (runs(root), latest(root), _live("strict", yml))
    fired = _orphan_in_what_is_written(monkeypatch)
    spy = spy_sink(monkeypatch)

    result = run(yml)

    assert fired and spy.sink_passed == [True]
    assert result.exit_code == 4, result.output
    assert (runs(root), latest(root), _live("strict", yml)) == before


def test_a_chunked_run_of_linked_tables_asks_for_no_check(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from decoy.cli.io import TargetSink

    asked: list[object] = []
    real = TargetSink.write_batches

    def write_batches(self: TargetSink, *args: object, **kwargs: object) -> None:
        asked.append(getattr(self, "gate_checks_written_keys", False))
        real(self, *args, **kwargs)

    monkeypatch.setattr(TargetSink, "write_batches", write_batches)
    yml = _linked(tmp_path)

    result = run(yml, "--chunked")

    assert result.exit_code == 0, result.output
    assert asked and not any(asked)
    assert "post_scan_output_unreadable" in result.output


def test_a_linked_run_that_checks_its_output_holds_its_tables(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    yml = _linked(tmp_path)
    spy = spy_sink(monkeypatch)

    result = run(yml, "--check-output")

    assert result.exit_code == 0, result.output
    assert spy.sink_passed == [False] and spy.outputs == [["a", "b"]]
    assert sorted(_live("strict", yml)) == ["a.csv", "b.csv"]


def test_explain_and_validate_write_nothing_and_the_run_takes_the_explained_route(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import decoy_engine

    asks: list[object] = []
    real = decoy_engine.explain_pipeline

    def explain_pipeline(*args: object, **kwargs: object) -> object:
        asks.append(getattr(kwargs.get("sink"), "gate_checks_written_keys", None))
        return real(*args, **kwargs)

    monkeypatch.setattr(decoy_engine, "explain_pipeline", explain_pipeline)
    yml = _linked(tmp_path)
    root = yml.parents[2]
    before = sorted(p.relative_to(root) for p in root.rglob("*"))

    explained = run(yml, "--explain-plan", *NATIVE_ARGS)

    assert explained.exit_code == 0, explained.output
    assert asks == [True], "the planning sink asks for what the run's sink asks for"
    for command in (["validate", "config"], ["validate", "preflight"]):
        validated = runner.invoke(app, [*command, str(yml), "--json"])
        assert validated.exit_code == 0, validated.output
    assert sorted(p.relative_to(root) for p in root.rglob("*")) == before

    ran = run(yml, *NATIVE_ARGS)

    assert ran.exit_code == 0, ran.output
    planned = _envelope(explained)["execution_plan"]["route"]
    assert planned == document(ran)["route"]["execution_mode"] == "out_of_core"


# Admission decides the sink and the request together ----------------------------------------------


def _wide_parquet(yml: Path) -> None:
    """The same job over Parquet, its keys `large_string` in and Parquet out."""
    project = yml.parents[2]
    keys = pa.array([f"k{i}" for i in range(40)], pa.large_string())
    pq.write_table(pa.table({"id": keys}), project / "a.parquet")
    pq.write_table(pa.table({"a_id": keys}), project / "b.parquet")
    cfg = yaml.safe_load(yml.read_text(encoding="utf-8"))
    cfg["sources"] = {
        n: {"type": "file", "format": "parquet", "path": f"../../{n}.parquet"} for n in ("a", "b")
    }
    cfg["targets"] = {
        n: {"type": "file", "format": "parquet", "path": f"{n}.parquet"} for n in ("a", "b")
    }
    yml.write_text(yaml.safe_dump(cfg), encoding="utf-8")


def test_wide_text_keys_into_parquet_stream_and_deliver_what_the_held_run_does(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    held_yml = _linked(tmp_path / "held")
    _wide_parquet(held_yml)
    held = _resident(held_yml)
    assert held.exit_code == 0, held.output
    yml = _linked(tmp_path / "sink")
    _wide_parquet(yml)
    spy = spy_sink(monkeypatch)

    result = run(yml)

    assert result.exit_code == 0, result.output
    _assert_streamed(spy, yml)
    written = _contents(_folder(result))
    assert sorted(written) == ["a.parquet", "b.parquet"]
    assert written == _contents(_folder(held))


def test_a_sample_of_a_linked_job_gets_no_sink_and_the_run_gets_a_checking_one(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from decoy.cli.io import TargetSink

    asked: list[object] = []
    real = TargetSink.write_batches

    def write_batches(self: TargetSink, *args: object, **kwargs: object) -> None:
        asked.append(self.gate_checks_written_keys)
        real(self, *args, **kwargs)

    monkeypatch.setattr(TargetSink, "write_batches", write_batches)
    yml = _linked(tmp_path)
    spy = spy_sink(monkeypatch)

    sample = run(yml, "--sample", "10")

    assert sample.exit_code == 0, sample.output
    assert spy.sink_passed == [False]

    asked.clear()  # the sample's resident tables are staged through the same class
    full = run(yml)

    assert full.exit_code == 0, full.output
    assert spy.sink_passed == [False, True] and asked and all(asked)
