"""`TargetSink.for_planning()` is the engine's stand-in for the run's sink during `--explain-plan`.

The planner reads the sink for routing only, so the stand-in must look like the run's sink to the
engine and refuse every write. `explain` passes it exactly when the run would pass the real sink.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import pyarrow as pa
import pytest
from decoy_engine.execution._chunked_output_sink import TransactionalSink
from tests.unit.run_stream.test_sink_policy import _ctx, _lazy, _targets

from decoy.cli.io import Ledger, TargetSink
from decoy.cli.run import _execute
from decoy.cli.run._sink_policy import SINK_UNUSED_CODES, open_target_sink

_CSV = _targets(t="t.csv")
_LARGE = pa.schema([("c", pa.large_string())])


def _real_sink() -> TargetSink:
    return TargetSink(mock.Mock(), _CSV, mock.Mock(), Ledger())


def _cases(tmp_path: Path) -> dict[str, tuple[dict, dict]]:
    """One context per code `sink_unused_reason` can return, plus the eligible one."""
    large = {"t": _lazy(tmp_path / "in.parquet", _LARGE)}
    return {
        "eligible": (_CSV, {}),
        "run.sink_unused.vault": (_CSV, {"vault_writer": object()}),
        "run.sink_unused.post_scan": ({**_CSV, "post_scan": {"integrity": True}}, {}),
        "run.sink_unused.target_format": (
            {"targets": {"t": {"type": "file", "format": "fixed_width", "path": "t.txt"}}},
            {},
        ),
        "run.sink_unused.large_text": (_targets(t="t.parquet"), {"sources": large}),
        "run.sink_unused.cloud": (
            {"targets": {"t": {"type": "s3", "bucket": "b", "key": "k"}}},
            {},
        ),
    }


def test_plan_only_sink_matches_run_sink() -> None:
    planning, real = TargetSink.for_planning(), _real_sink()
    for sink in (planning, real):
        assert isinstance(sink, TransactionalSink)
        assert sink.bounded_write_batches is True


def test_the_cases_cover_every_unused_code(tmp_path: Path) -> None:
    assert set(_cases(tmp_path)) == {"eligible", *SINK_UNUSED_CODES}


@pytest.mark.parametrize("case", ["eligible", *SINK_UNUSED_CODES])
def test_explain_passes_the_planning_sink_exactly_when_the_run_passes_its_sink(
    case: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config, over = _cases(tmp_path)[case]
    ctx = _ctx(config, **over)
    ctx.config = Path("p.yaml")
    seen: list[dict] = []
    monkeypatch.setattr(_execute, "pipeline_kwargs", lambda _ctx: {})
    monkeypatch.setattr(_execute, "resolved_source_config", lambda cfg, _base: cfg)
    monkeypatch.setattr("decoy_engine.explain_pipeline", lambda cfg, src, **kw: seen.append(kw))
    run_sink = open_target_sink(SimpleNamespace(**{**vars(ctx), "layout": mock.Mock()}))
    _execute.explain(ctx)
    assert len(seen) == 1
    assert ("sink" in seen[0]) is (run_sink is not None) is (case == "eligible")
    if "sink" in seen[0]:
        assert isinstance(seen[0]["sink"], TargetSink)
    # Planning decides nothing the run reads back.
    assert ctx._sink_fact is None


class _Poison:
    """Fails when the sink touches it, so an early conversion shows."""

    def to_batches(self) -> list:
        raise AssertionError("batches were requested")

    def __getattr__(self, name: str) -> object:
        raise AssertionError(f"attribute {name} was read")


def test_plan_only_sink_never_written() -> None:
    sink = TargetSink.for_planning()
    calls = [
        lambda: sink.write("t", _Poison()),  # type: ignore[arg-type]
        lambda: sink.write_batches("t", _Poison(), schema=pa.schema([])),  # type: ignore[arg-type]
        sink.commit,
    ]
    messages = set()
    for call in calls:
        with pytest.raises(RuntimeError) as seen:
            call()
        messages.add(str(seen.value))
        assert seen.value.__cause__ is None and seen.value.__context__ is None
    assert len(messages) == 1
    sink.abort()
    sink.abort()
    with pytest.raises(RuntimeError):
        sink.commit()
