"""S1b-2 SINK-COVERAGE, failures and spill (AT-S1d, j, l), per delivery kind.

Each cell proves the table really streamed first, then checks that an interrupt after the
engine's commit publishes nothing and that the engine's hold-back spill lands in the folder the
kind names and leaves nothing behind.
"""

from __future__ import annotations

import json
import stat
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from unittest import mock

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
import yaml
from decoy_engine.publication import DeliveryStage

from decoy.cli.io import TargetSink
from tests.csv_sources import file_source
from tests.e2e.delivery_sink._support import latest, run, run_flags, runs
from tests.e2e.run_stream._support import SinkSpy, install_probe, spy_sink
from tests.e2e.run_stream.test_sink_wiring import (
    FORCE_OFF,
    KINDS,
    _assert_streamed,
    _invoke,
    _project,
    _visible,
    posix,
)
from tests.keyed_secret import TEST_MASK_SECRET_REF, secret_env


@pytest.fixture(autouse=True)
def _secret(monkeypatch: pytest.MonkeyPatch) -> None:
    for var, value in secret_env().items():
        monkeypatch.setenv(var, value)


# AT-S1d: an interrupt after the engine committed ----------------------------------------------


def _stop_after_commit(monkeypatch: pytest.MonkeyPatch, where: str) -> list[int]:
    """Count `commit()` calls, then raise Ctrl-C inside `stage_resident` (still in the `with`) or
    from `record_rows` (the `with` has exited and `_deliver` has not run)."""
    commits: list[int] = []
    real_commit = TargetSink.commit

    def commit(self: TargetSink) -> None:
        commits.append(1)
        real_commit(self)

    monkeypatch.setattr(TargetSink, "commit", commit)
    real_stage = TargetSink.stage_resident

    def stage_then_stop(self: TargetSink, outputs: dict) -> None:
        real_stage(self, outputs)
        raise KeyboardInterrupt

    def stop(*_a: object, **_k: object) -> None:
        raise KeyboardInterrupt

    if where == "inside":
        monkeypatch.setattr(TargetSink, "stage_resident", stage_then_stop)
    else:
        monkeypatch.setattr("decoy.cli.run._execute.record_rows", stop)
    return commits


_CELLS = [
    pytest.param("inside", "strict", marks=posix),
    ("inside", "fixed"),
    ("inside", "pass_through"),
    pytest.param("after", "strict", marks=posix),
    ("after", "fixed"),
]


@pytest.mark.parametrize(("where", "kind"), _CELLS)
def test_at_s1d_an_interrupt_after_the_engine_commit_publishes_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, where: str, kind: str
) -> None:
    yml = _project(tmp_path)
    root = yml.parents[2]
    assert _invoke(kind, yml, monkeypatch).exit_code == 0  # the previous run is what must survive
    before = ({p: p.read_bytes() for p in _visible(kind, yml)}, runs(root), latest(root))
    install_probe(monkeypatch, chunk_rows=1)
    spy = spy_sink(monkeypatch)
    commits = _stop_after_commit(monkeypatch, where)
    result = _invoke(kind, yml, monkeypatch)
    _assert_streamed(spy, ["t1", "t2"])
    assert commits == [1], "the engine committed before the interrupt"
    assert result.exit_code == 130, result.output
    assert ({p: p.read_bytes() for p in _visible(kind, yml)}, runs(root), latest(root)) == before
    assert not list(root.rglob("._decoy*")) and not list(root.rglob("*_hold*"))


# AT-S1j and AT-S1l: the engine's hold-back spill ------------------------------------------------

CHUNK = 10
ROWS = 16 * CHUNK
LATE_NULL_CHUNKS = 4


@dataclass
class Spill:
    """What the engine's spill did: each stage it made, its parent, and the run metrics."""

    stages: list[Path] = field(default_factory=list)
    parents: list[Path] = field(default_factory=list)
    at_write: list[list[str]] = field(default_factory=list)
    metrics: list[dict] = field(default_factory=list)
    stage_dirs: list[Path] = field(default_factory=list)


def _late_project(root: Path, target: str, *, project: bool = True) -> Path:
    """One Parquet table whose date column stays null for the first four chunks.

    A passthrough column resolves on chunk one, so the late type comes from a `bucket_perturb`
    column: the engine cannot open its writer until chunk five and must hold chunks back.
    """
    root.mkdir(parents=True)
    nulls = LATE_NULL_CHUNKS * CHUNK
    dates = [f"2021-{1 + (i % 12):02d}-15" for i in range(ROWS - nulls)]
    table = pa.table(
        {
            "h": [f"u{i}@x.example" for i in range(ROWS)],
            "val": pa.array([None] * nulls + dates, pa.string()),
        }
    )
    pq.write_table(table, root / "in.parquet", row_group_size=40)
    cfg = {
        "version": 2,
        "global_settings": {"seed": 3, "mask_secret_ref": TEST_MASK_SECRET_REF},
        "sources": {"t": file_source(root / "in.parquet", "parquet")},
        "tables": [
            {
                "name": "t",
                "columns": [
                    {"name": "h", "strategy": "hash", "namespace": "hn"},
                    {
                        "name": "val",
                        "strategy": "bucket_perturb",
                        "namespace": "tier_ns",
                        "provider_config": {"date_format": "%Y-%m-%d", "bucket": "month"},
                    },
                ],
            }
        ],
        "targets": {"t": {"type": "file", "format": "csv", "path": target}},
    }
    if project:
        (root / "decoy.yaml").write_text("kind: decoy-project/v1\n", encoding="utf-8")
        yml = root / "pipelines" / "orders" / "pipeline.yaml"
        yml.parent.mkdir(parents=True)
    else:
        yml = root / "pipeline.yaml"
    yml.write_text(yaml.safe_dump(cfg), encoding="utf-8")
    return yml


def _resident_bytes(tmp_path: Path) -> bytes:
    """The delivered CSV of the same job with the sink forced off and no streaming."""
    yml = _late_project(tmp_path / "base", "t.csv")
    with mock.patch(FORCE_OFF, return_value="run.sink_unused.vault"):
        assert run(yml).exit_code == 0
    (found,) = {p.resolve() for p in (yml.parents[2] / "out").rglob("t.csv")}
    return found.read_bytes()


def _force_spill(monkeypatch: pytest.MonkeyPatch, spy: SinkSpy) -> Spill:
    """Make the late column spill after two chunks, and record where the engine puts the stage.

    Installed after `spy_sink` so the observers wrap its wrappers. `at_write` is the stage's
    contents when the sink is first asked to write, i.e. after the spill writes completed.
    """
    import decoy_engine
    from decoy_engine.fileaccess import ScratchArena

    monkeypatch.setattr("decoy_engine.execution._chunked_output_sink.ROW_GROUP_ROWS", 2 * CHUNK)
    seen = Spill()
    real_fresh: Callable[..., ScratchArena] = ScratchArena.fresh

    def fresh(*, under: str | Path | None = None) -> ScratchArena:
        before = set(Path(under).iterdir()) if under is not None and Path(under).is_dir() else set()
        arena = real_fresh(under=under)
        if under is not None:  # the sink's spill arena; the engine's own stage uses no `under`
            (made,) = set(Path(under).iterdir()) - before
            seen.stages.append(made)
            seen.parents.append(Path(under).resolve())
        return arena

    monkeypatch.setattr(ScratchArena, "fresh", staticmethod(fresh))
    real_write: Callable[..., object] = TargetSink.write_batches

    def write(self: TargetSink, table: str, *args: object, **kwargs: object) -> object:
        seen.at_write.append(sorted(f.name for s in seen.stages for f in s.rglob("*.arrow")))
        return real_write(self, table, *args, **kwargs)

    monkeypatch.setattr(TargetSink, "write_batches", write)
    real_dir = DeliveryStage.stage_dir

    def stage_dir(self: DeliveryStage) -> Path:
        path = real_dir(self)
        seen.stage_dirs.append(Path(path).resolve())
        return path

    monkeypatch.setattr(DeliveryStage, "stage_dir", stage_dir)
    real_run: Callable[..., Any] = decoy_engine.run_pipeline

    def run_pipeline(config: object, sources: object, **kwargs: object) -> object:
        result = real_run(config, sources, **kwargs)
        seen.metrics.append(result.quality_metrics["auto_chunk"]["output"])
        return result

    monkeypatch.setattr(decoy_engine, "run_pipeline", run_pipeline)
    return seen


def _spilled(
    monkeypatch: pytest.MonkeyPatch, *, fault_on: int | None = None, swallow: str | None = None
) -> tuple[SinkSpy, Spill]:
    install_probe(monkeypatch, chunk_rows=CHUNK)
    spy = spy_sink(monkeypatch, fault_on=fault_on, swallow=swallow)
    return spy, _force_spill(monkeypatch, spy)


def _litter(root: Path) -> list[Path]:
    return [
        p for p in root.rglob("*") if p.name.startswith(("_decoy_hold_", "decoy-arena-", "._decoy"))
    ]


def _assert_spilled_in_arena(seen: Spill, spilled_chunks: int) -> None:
    """Every counted spilled chunk was a `.arrow` file inside the one arena made under the
    expected folder, seen when the sink was first asked to write."""
    assert seen.at_write and len(seen.at_write[0]) == spilled_chunks, (
        seen.at_write,
        spilled_chunks,
    )


@pytest.mark.parametrize("kind", KINDS)
def test_at_s1j_the_spill_lands_in_the_stage_folder_of_its_kind_and_is_removed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, kind: str
) -> None:
    expected_bytes = _resident_bytes(tmp_path)
    yml = _late_project(tmp_path / "run", "t.csv")
    root = yml.parents[2]
    spy, seen = _spilled(monkeypatch)
    result = _invoke(kind, yml, monkeypatch)
    assert not spy.raised, result.output
    _assert_streamed(spy, ["t"])
    assert result.exit_code == 0, result.output
    (block,) = seen.metrics
    assert block["spilled_chunks"] > 0 and block["held_back_chunks"] == LATE_NULL_CHUNKS
    (stage,) = seen.stages
    assert not stage.exists()
    _assert_spilled_in_arena(seen, block["spilled_chunks"])
    expected = {
        "strict": seen.stage_dirs[-1:] if seen.stage_dirs else [],
        "fixed": [(root / "fixed").resolve()],
        "pass_through": [runs(root)[0].resolve()] if runs(root) else [],
    }[kind]
    assert seen.parents == expected, (seen.parents, expected)
    (delivered,) = {p.resolve() for p in _visible(kind, yml)}
    assert delivered.read_bytes() == expected_bytes
    assert _litter(root) == []
    if kind == "strict":
        descriptor = (runs(root)[0] / "_decoy_publication.json").read_text(encoding="utf-8")
        assert "hold" not in descriptor and stage.name not in descriptor


@pytest.mark.parametrize("kind", [pytest.param("fixed"), "pass_through"])
def test_at_s1j_a_fault_after_a_spill_write_removes_the_stage(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, kind: str
) -> None:
    yml = _late_project(tmp_path / "run", "t.csv")
    root = yml.parents[2]
    spy, seen = _spilled(monkeypatch, fault_on=1)
    result = _invoke(kind, yml, monkeypatch)
    assert spy.streamed, result.output
    (stage,) = seen.stages
    assert spy.fired and seen.at_write and seen.at_write[0], "a spill write completed first"
    assert result.exit_code == 3, result.output
    assert not stage.exists()
    assert _visible(kind, yml) == [] and _litter(root) == []


CLEANUP_LINE = "warning: delivery finished, but cleaning up after it did not"
_ENDS = {
    "success": 0,
    "engine_failure": 3,
    "ctrl_c": 130,
    "delivery_refusal": 3,
}


def _retained_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, end: str, flag: str | None, *, retained: bool
):
    """One spilled run to a fixed folder that ends as `end`; the spill arena is reported RETAINED
    when `retained`, else removed as usual."""
    from decoy_engine.fileaccess import CleanupReport, ScratchArena
    from decoy_engine.fileaccess._scratch_reports import Disposition

    from decoy.cli.io import SideFileBusy
    from decoy.cli.run import _deliver

    if retained:
        real_reclaim = ScratchArena.reclaim

        def reclaim(self: ScratchArena) -> CleanupReport:
            real_reclaim(self)  # the bytes go; only the report says they stayed
            return CleanupReport(disposition=Disposition.RETAINED)

        monkeypatch.setattr(ScratchArena, "reclaim", reclaim)
    yml = _late_project(tmp_path / "run", "t.csv")
    _, _ = _spilled(monkeypatch, fault_on=1 if end == "engine_failure" else None)
    if end == "ctrl_c":

        def interrupt(self: TargetSink, *a: object, **k: object) -> object:
            raise KeyboardInterrupt

        monkeypatch.setattr(TargetSink, "write_batches", interrupt)
    if end == "delivery_refusal":  # after the engine committed, before the delivery publishes

        def busy(*_a: object, **_k: object) -> object:
            raise SideFileBusy

        monkeypatch.setattr(_deliver.DeliverySink, "deliver", busy)
    flags = ["--out-dir", str(yml.parents[2] / "fixed"), *([flag] if flag else [])]
    return run_flags(yml, *flags)  # no flag the caller did not ask for, `--json` included


@pytest.mark.parametrize("end", _ENDS)
@pytest.mark.parametrize("flag", [None, "--quiet", "--json"], ids=["human", "quiet", "json"])
def test_at_s1j_a_retained_spill_arena_is_warned_about_once_however_the_run_ends(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, end: str, flag: str | None
) -> None:
    result = _retained_run(tmp_path, monkeypatch, end, flag, retained=True)
    assert result.exit_code == _ENDS[end], (result.stdout, result.stderr)
    lines = [ln for ln in result.stderr.splitlines() if ln.startswith(CLEANUP_LINE)]
    if flag == "--json":
        assert lines == [], result.stderr
        records = [
            w
            for w in json.loads(result.stdout[result.stdout.index("{") :]).get("warnings", [])
            if w["code"] == "delivery_cleanup_incomplete"
        ]
        assert len(records) == 1, result.stdout
    else:
        assert len(lines) == 1, result.stderr
        assert CLEANUP_LINE not in result.stdout
        if flag == "--quiet":
            assert result.stdout == ""


@posix
def test_at_s1j_a_fixed_folder_made_for_the_spill_is_private(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    yml = _late_project(tmp_path / "run", "t.csv")
    out = yml.parents[2] / "fixed"
    assert not out.exists()
    spy, seen = _spilled(monkeypatch)
    # An explicit report path keeps anything else from making the folder before the spill does.
    result = _invoke("fixed", yml, monkeypatch, "--integrity-out", str(tmp_path / "integrity.json"))
    _assert_streamed(spy, ["t"])
    assert result.exit_code == 0, result.output
    assert seen.parents == [out.resolve()]
    assert stat.S_IMODE(out.stat().st_mode) == 0o700


@pytest.mark.parametrize("folder_exists", [True, False], ids=["exists", "absent"])
def test_at_s1l_absolute_targets_spill_into_their_own_folder(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, folder_exists: bool
) -> None:
    expected_bytes = _resident_bytes(tmp_path)
    dest = tmp_path / "dest"
    if folder_exists:
        dest.mkdir()
    yml = _late_project(tmp_path / "run", str(dest / "t.csv"), project=False)

    # `.decoy` is the CLI's own state folder, made by any run; no output may land beside the YAML.
    def beside() -> list[str]:
        return sorted(p.name for p in yml.parent.iterdir() if p.name != ".decoy")

    beside_yaml = beside()
    spy, seen = _spilled(monkeypatch)
    result = run(yml)
    assert not spy.raised, result.output
    _assert_streamed(spy, ["t"])
    assert result.exit_code == 0, result.output
    assert seen.metrics and seen.metrics[0]["spilled_chunks"] > 0
    (stage,) = seen.stages
    _assert_spilled_in_arena(seen, seen.metrics[0]["spilled_chunks"])
    assert seen.parents == [dest.resolve()] and not stage.exists()
    assert sorted(p.name for p in dest.iterdir()) == ["t.csv"]
    assert (dest / "t.csv").read_bytes() == expected_bytes
    assert beside() == beside_yaml
