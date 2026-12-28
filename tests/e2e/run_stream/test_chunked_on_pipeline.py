"""RUN-STREAM S2a: `decoy run --chunked` is the strict stream of the one `run_pipeline` call.

AT-S2b to AT-S2h, AT-S2j and AT-S2m of the plan (17.5, with the changes in 17.14 and 17.15).
The digest pin (AT-S2a) is `test_chunked_unified.py`; the read-failure, route-label and progress
cells (AT-S2i, S2k, S2l) are the existing tests that moved onto this route.
"""

from __future__ import annotations

import importlib
import json
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

import pytest
import yaml
from click.testing import Result
from typer.testing import CliRunner

from decoy.__main__ import app
from decoy.cli.exit_codes import EXIT_INPUT, EXIT_OK, EXIT_USAGE
from tests.csv_sources import csv_source, file_source
from tests.e2e.run_stream._chunked_cases import CASES
from tests.e2e.run_stream._support import install_probe
from tests.e2e.run_stream.test_chunked_unified import _expected, observe
from tests.e2e.test_run_native import _requires_real_companion
from tests.keyed_secret import TEST_MASK_SECRET_REF

pytestmark = pytest.mark.usefixtures("mask_secret")

runner = CliRunner()

_KEY_CHECK_CODE = "chunked_key_check_not_run"


def _build(tmp_path: Path, name: str) -> Path:
    root = tmp_path / "run"
    root.mkdir()
    return CASES[name].build(root)


def _run(cfg: Path, *flags: str, size: int = 2) -> Result:
    return runner.invoke(app, ["run", str(cfg), "--chunked", "--chunk-size", str(size), *flags])


def _spy_pipeline(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, Any]]:
    """One record per `run_pipeline` call: its sources, its keywords and its result."""
    import decoy_engine

    calls: list[dict[str, Any]] = []
    real = decoy_engine.run_pipeline

    def spy(config: dict, sources: Mapping[str, object], **kwargs: object) -> object:
        record: dict[str, Any] = {"sources": dict(sources), "kwargs": kwargs, "result": None}
        calls.append(record)
        record["result"] = real(config, sources, **kwargs)
        return record["result"]

    monkeypatch.setattr(decoy_engine, "run_pipeline", spy)
    return calls


def _watch(monkeypatch: pytest.MonkeyPatch, target: str) -> list[str]:
    """Wrap `module.name` so each call is recorded; the real function still runs."""
    module_path, _, name = target.rpartition(".")
    module = importlib.import_module(module_path)
    real = getattr(module, name)
    seen: list[str] = []

    def recorder(*args: object, **kwargs: object) -> object:
        seen.append(name)
        return real(*args, **kwargs)

    monkeypatch.setattr(module, name, recorder)
    return seen


class TestAtS2bRelationshipsWithoutIntegrity:
    def test_the_job_streams_and_both_warnings_are_reported(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        calls = _spy_pipeline(monkeypatch)
        result = _run(_build(tmp_path, "relationship_no_integrity"), "--json")
        assert result.exit_code == EXIT_OK, result.output
        (call,) = calls
        assert call["kwargs"]["execution_mode"] == "stream"
        codes = [w["code"] for w in json.loads(result.stdout)["warnings"]]
        assert _KEY_CHECK_CODE in codes
        # The engine's own deferred-gate warning comes through the same list.
        assert any(code != _KEY_CHECK_CODE for code in codes), codes


@_requires_real_companion
def test_at_s2c_no_native_chunked_runs_no_kernel_and_keeps_the_digest(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from decoy_engine import route_summary

    monkeypatch.chdir(tmp_path)
    calls = _spy_pipeline(monkeypatch)
    got = observe(tmp_path / "run", "csv_fpe_hash@2", "--no-native")
    (call,) = calls
    assert call["kwargs"]["tuning"].unified_slice is False
    assert route_summary(call["result"].quality_metrics).compiled_kernel_ran is False
    assert got == _expected()["entries"]["csv_fpe_hash@2"]


_FIXED_WIDTH_LAYOUT = {
    "columns": [
        {"name": "id", "start": 0, "width": 6},
        {"name": "name", "start": 6, "width": 10},
    ]
}


def _fixed_width_config(tmp_path: Path) -> Path:
    src = tmp_path / "people.dat"
    src.write_text("".join(f"A{i:05d}{n:<10}\n" for i, n in enumerate(["Alice", "Bob", "Carol"])))
    source = file_source(src, "fixed_width")
    source["layout"] = _FIXED_WIDTH_LAYOUT
    cfg = {
        "version": 2,
        "global_settings": {"seed": 42, "mask_secret_ref": TEST_MASK_SECRET_REF},
        "sources": {"people": source},
        "tables": [
            {
                "name": "people",
                "columns": [
                    {"name": "id", "strategy": "passthrough"},
                    {"name": "name", "strategy": "hash", "namespace": "name_ns"},
                ],
            }
        ],
        "targets": {"people": {"type": "file", "format": "csv", "path": str(tmp_path / "out.csv")}},
    }
    path = tmp_path / "pipeline.yaml"
    path.write_text(yaml.safe_dump(cfg), encoding="utf-8")
    return path


class TestAtS2dFixedWidthAndExplainPlan:
    def test_a_fixed_width_source_streams(self, tmp_path: Path) -> None:
        result = _run(_fixed_width_config(tmp_path))
        assert result.exit_code == EXIT_OK, result.output
        assert (tmp_path / "out.csv").read_text().splitlines()[0] == '"id","name"'

    def test_explain_plan_renders_the_route(self, tmp_path: Path) -> None:
        result = _run(_fixed_width_config(tmp_path), "--explain-plan")
        assert result.exit_code == EXIT_OK, result.output
        assert "Execution plan (not run)" in result.stdout
        assert not (tmp_path / "out.csv").exists()


@pytest.mark.parametrize("flag", ["--fidelity", "--check-output", "--check-output-enforce"])
def test_at_s2f_a_report_flag_is_refused_before_any_data_is_read(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, flag: str
) -> None:
    probe = install_probe(monkeypatch)
    lazy = _watch(monkeypatch, "decoy.cli.run._execute.lazy_sources")
    result = _run(_build(tmp_path, "csv_fpe_hash"), flag)
    assert result.exit_code == EXIT_USAGE, result.output
    assert flag in result.output
    assert "--chunked" in result.output
    assert probe.batches == 0
    assert lazy == []


class TestAtS2eADeclinedStrategyIsRefusedBeforeAnyRead:
    def test_a_decline_the_cli_check_cannot_see(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from decoy_engine.execution.pipeline import _stream

        monkeypatch.setattr(_stream, "_compat_failure", lambda ctx, tables: "seeded decline")
        probe = install_probe(monkeypatch)
        result = _run(_build(tmp_path, "csv_fpe_hash"), "--json")
        assert result.exit_code == EXIT_INPUT, result.output
        assert "streaming_unavailable" in result.output
        assert probe.batches == 0


_DECLARED_CASTING = {
    "name": "age",
    "strategy": "bucketize",
    "provider_config": {"width": 10, "format": "lower"},
    "logical_type": "integer",
    "parse_format": {"id": "integer/ascii/v1", "signed": True, "bit_width": 64},
    "error_policy": "fail",
    "output_format": {"id": "integer/zero-pad/v1", "width": 3, "width_unit": "code_points"},
}


def _declared_casting_config(tmp_path: Path) -> Path:
    src = tmp_path / "ages.csv"
    src.write_text("id,age\n" + "".join(f"{i},{i % 90}\n" for i in range(6)), encoding="utf-8")
    cfg = {
        "version": 2,
        "global_settings": {"seed": 5},
        "sources": {"ages": csv_source(src)},
        "tables": [
            {
                "name": "ages",
                "columns": [{"name": "id", "strategy": "passthrough"}, _DECLARED_CASTING],
            }
        ],
        "targets": {"ages": {"type": "file", "format": "csv", "path": str(tmp_path / "out.csv")}},
    }
    path = tmp_path / "pipeline.yaml"
    path.write_text(yaml.safe_dump(cfg), encoding="utf-8")
    return path


def test_at_s2g_declared_casting_is_refused_before_anything_reads_a_row(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    probe = install_probe(monkeypatch)
    spies = [
        _watch(monkeypatch, "decoy.cli.run._execute.lazy_sources"),
        _watch(monkeypatch, "decoy.cli.run._execute.read_source"),
        _watch(monkeypatch, "decoy.cli.run._prepare.acquire_relation"),
        _watch(monkeypatch, "decoy.cli.run._prepare.check_before_run"),
        _watch(monkeypatch, "decoy.cli.run._prepare.run_pre_scan"),
    ]
    result = _run(_declared_casting_config(tmp_path), "--json")
    assert result.exit_code == EXIT_INPUT, result.output
    assert "streaming_unavailable" in result.output
    assert probe.batches == 0
    assert [call for spy in spies for call in spy] == []
    assert not (tmp_path / "out.csv").exists()


class TestAtS2hASourceWithNoLazyReader:
    def test_it_is_refused_before_any_whole_read(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from decoy.cli.run import _execute

        real = _execute.lazy_sources
        monkeypatch.setattr(
            _execute, "lazy_sources", lambda c, b: {k: v for k, v in real(c, b).items() if k != "b"}
        )
        reads = _watch(monkeypatch, "decoy.cli.run._execute.read_source")
        result = _run(_build(tmp_path, "two_tables"), "--json")
        assert result.exit_code == EXIT_INPUT, result.output
        assert json.loads(result.stdout)["code"] == "chunked_source_not_lazy"
        assert reads == []


def test_at_s2j_a_large_string_source_runs_with_the_sink_and_the_stream(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from decoy.cli.io import TargetSink

    calls = _spy_pipeline(monkeypatch)
    result = _run(_build(tmp_path, "large_string_passthrough"), "--json")
    assert result.exit_code == EXIT_OK, result.output
    (call,) = calls
    assert isinstance(call["kwargs"]["sink"], TargetSink)
    assert call["kwargs"]["execution_mode"] == "stream"


def test_the_stream_gets_the_targeted_tables_and_their_sources_only(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """17.15: the engine checks every table of the config, and reads only the targeted ones."""
    calls = _spy_pipeline(monkeypatch)
    result = _run(_build(tmp_path, "fk_child_targetless_parent"))
    assert result.exit_code == EXIT_OK, result.output
    (call,) = calls
    assert call["kwargs"]["stream_tables"] == frozenset({"b"})
    assert set(call["sources"]) == {"b"}


class TestAtS2mAValueCarryingErrorLeavesNoCause:
    @pytest.mark.parametrize(
        "name", ["CHUNKED_PASSTHROUGH_VALUE_UNREPRESENTABLE", "SOURCE_DECODE_FAILED"]
    )
    def test_a_coded_error_is_rebuilt_without_its_cause(self, name: str) -> None:
        from decoy_engine import ExecutionError, reasons

        from decoy.cli.run._value_free import value_free_error

        code = getattr(reasons.runtime, name)
        try:
            try:
                raise ValueError("cell leakcell@x.com is bad")
            except ValueError as inner:
                raise ExecutionError(code=code, message="a value cannot be carried") from inner
        except ExecutionError as caught:
            fresh = value_free_error(caught)
        assert fresh is not None
        assert fresh.code == code  # type: ignore[attr-defined]
        assert fresh.__cause__ is None and fresh.__context__ is None
        assert "leakcell" not in str(fresh)

    @pytest.mark.parametrize(
        "make",
        [
            lambda: OSError("Corrupt snappy compressed data leakcell"),
            lambda: __import__("zlib").error("leakcell"),
            lambda: UnicodeDecodeError("utf-8", b"\xff", 0, 1, "leakcell"),
        ],
        ids=["decoder-oserror", "zlib", "unicode"],
    )
    def test_an_uncoded_read_error_gets_the_coded_refusal(
        self, make: Callable[[], BaseException]
    ) -> None:
        from decoy.cli.run._value_free import value_free_error

        fresh = value_free_error(make())
        assert fresh is not None
        assert fresh.code == "source_decode_failed"  # type: ignore[attr-defined]
        assert fresh.__cause__ is None and fresh.__context__ is None
        assert "leakcell" not in str(fresh)

    @pytest.mark.parametrize(
        "make",
        [
            lambda: FileNotFoundError(2, "No such file"),
            lambda: PermissionError(13, "denied"),
            lambda: MemoryError(),
            lambda: ValueError("a plain error"),
        ],
        ids=["missing-file", "permission", "memory", "value-error"],
    )
    def test_other_errors_are_left_alone(self, make: Callable[[], BaseException]) -> None:
        from decoy.cli.run._value_free import value_free_error

        assert value_free_error(make()) is None

    def test_a_replaced_error_prints_no_traceback(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        printed: list[str] = []
        monkeypatch.setattr(
            "decoy.cli.run._errors.print_traceback", lambda state: printed.append("traceback")
        )
        cfg = _build(tmp_path, "corrupt_row_group_pq")
        result = _run(cfg, "--verbose", size=50_000)
        assert result.exit_code == 3, result.output
        assert "source_decode_failed" in result.output
        assert printed == []
