"""The memory notice of a job that holds its data: once on stderr, once in every run record.

The engine sends it when a job may need more memory than the computer or container has. These
tests give the engine a very small limit, so an ordinary shuffle job is such a job.
"""

from __future__ import annotations

import functools
import importlib
import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from typer.testing import CliRunner, Result

from decoy.__main__ import app
from decoy.cli.exit_codes import EXIT_CAPACITY, EXIT_OK, EXIT_RUNTIME
from tests.e2e.run_progress.test_run_progress_events import _csv, _write, csv_source
from tests.keyed_secret import TEST_MASK_SECRET_REF, mask_secret  # noqa: F401

runner = CliRunner()
CODE = "memory_may_not_fit"
SAID = "Memory: this job may need about"
_LIMIT = "decoy_engine.execution.pipeline._memory_notice.memory_limit"


@pytest.fixture(autouse=True)
def _here(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    mask_secret: str,  # noqa: F811
) -> None:
    monkeypatch.chdir(tmp_path)


@pytest.fixture
def small(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(_LIMIT, lambda: (1024, False))


def _shuffle(tmp_path: Path, *, parquet: bool = False) -> dict[str, Any]:
    if parquet:
        path = tmp_path / "people.parquet"
        ids = [str(i) for i in range(50)]
        pq.write_table(pa.table({"pid": ids, "email": ids}), path)
        source = {"type": "file", "format": "parquet", "path": str(path)}
    else:
        source = csv_source(_csv(tmp_path / "people.csv", ["pid", "email"], 50))
    return {
        "version": 2,
        "global_settings": {"seed": 1, "mask_secret_ref": TEST_MASK_SECRET_REF},
        "sources": {"people": source},
        "tables": [
            {
                "name": "people",
                "columns": [
                    {"name": "pid", "strategy": "shuffle"},
                    {"name": "email", "strategy": "redact"},
                ],
            }
        ],
        "targets": {"people": {"type": "file", "format": "csv", "path": "people_out.csv"}},
    }


def _run(tmp_path: Path, command: list[str], *flags: str) -> Result:
    """`validate` advises on a Parquet source only, so its jobs get one."""
    shuffled = _shuffle(tmp_path, parquet=command[0] == "validate")
    config = str(_write(tmp_path, shuffled))
    return runner.invoke(app, [*command, config, *flags])


def _said(text: str) -> list[str]:
    return [line for line in text.splitlines() if line.startswith(SAID)]


def test_the_run_says_it_once_and_goes_on(tmp_path: Path, small: None) -> None:
    result = _run(tmp_path, ["run"])
    assert result.exit_code == EXIT_OK, result.output
    assert len(_said(result.stderr)) == 1, result.stderr
    assert "Warnings" in result.output


def test_json_carries_it_once_among_the_warnings(tmp_path: Path, small: None) -> None:
    result = _run(tmp_path, ["run"], "--json")
    assert result.exit_code == EXIT_OK, result.output
    assert len(_said(result.stderr)) == 1
    document = json.loads(result.stdout)
    [warning] = [w for w in document["warnings"] if w["code"] == CODE]
    assert warning["message"].startswith(SAID)


def test_the_run_result_carries_it_once(tmp_path: Path, small: None) -> None:
    stored = tmp_path / "result.json"
    result = _run(tmp_path, ["run"], "--result", str(stored))
    assert result.exit_code == EXIT_OK, result.output
    warnings = json.loads(stored.read_text(encoding="utf-8"))["warnings"]
    assert [w["code"] for w in warnings].count(CODE) == 1


def test_quiet_says_nothing_on_stderr(tmp_path: Path, small: None) -> None:
    result = _run(tmp_path, ["run"], "--quiet")
    assert result.exit_code == EXIT_OK, result.output
    assert _said(result.stderr) == []


def test_a_job_that_fits_says_nothing(tmp_path: Path) -> None:
    result = _run(tmp_path, ["run"], "--json")
    assert result.exit_code == EXIT_OK, result.output
    assert SAID not in result.output
    assert CODE not in result.stdout


def test_explain_plan_shows_the_same_assessment(tmp_path: Path, small: None) -> None:
    result = _run(tmp_path, ["run"], "--explain-plan", "--json")
    assert result.exit_code == EXIT_OK, result.output
    plan = json.loads(result.stdout)["execution_plan"]
    assert plan["memory_notice_due"] is True
    assert plan["memory"]["limit_bytes"] == 1024
    human = _run(tmp_path, ["run"], "--explain-plan")
    assert SAID in human.output, human.output


def test_validate_warns_with_the_same_sentence(tmp_path: Path, small: None) -> None:
    result = _run(tmp_path, ["validate"], "--json")
    assert result.exit_code == EXIT_OK, result.output
    assert result.stdout.count(SAID) == 1, result.stdout


def test_an_input_over_the_limit_is_refused_with_the_engines_text(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from decoy_engine import reasons
    from decoy_engine.execution._errors import PricedCapacity, fk_capacity_refusal

    def refuse(*_args: object, **_kwargs: object) -> None:
        raise fk_capacity_refusal(
            PricedCapacity(9_000, 9_000, 1_000, 1_000, "floor"),
            sequential_reason=reasons.route.CROSS_TABLE_CYCLE,
            ooc_code=None,
        )

    monkeypatch.setattr("decoy_engine.run_pipeline", refuse)
    result = _run(tmp_path, ["run"])
    # The engine files this one as a routing refusal, not as a capacity one.
    assert result.exit_code == EXIT_RUNTIME, result.output
    assert "input of this linked job alone is larger than the memory" in result.output


@pytest.mark.parametrize("command", [["validate"], ["validate", "preflight"]])
def test_the_memory_warning_changes_no_exit_code(
    tmp_path: Path, small: None, command: list[str]
) -> None:
    """A job that passes today passes with the warning, `--fail-on-warning` included."""
    result = _run(tmp_path, command, "--fail-on-warning", "--json")
    assert result.exit_code == EXIT_OK, result.output
    assert result.stdout.count(SAID) == 1, result.stdout


def _hashed(tmp_path: Path, **extra: object) -> str:
    """A job a run writes chunk by chunk to its target, once it is large enough."""
    pq.write_table(pa.table({"pid": [str(i) for i in range(400)]}), tmp_path / "people.parquet")
    key = {"name": "pid", "strategy": "hash", "namespace": "p", "deterministic": True}
    config = {
        "version": 2,
        "global_settings": {"seed": 1, "mask_secret_ref": TEST_MASK_SECRET_REF},
        "sources": {
            "people": {
                "type": "file",
                "format": "parquet",
                "path": str(tmp_path / "people.parquet"),
            }
        },
        "tables": [{"name": "people", "columns": [key]}],
        "targets": {"people": {"type": "file", "format": "parquet", "path": "people_out.parquet"}},
        **extra,
    }
    return str(_write(tmp_path, config))


@pytest.fixture
def chunked(monkeypatch: pytest.MonkeyPatch) -> None:
    """Plan a small job as a large one: over the engine's row count for writing in chunks."""
    import decoy_engine

    plan = functools.partial(decoy_engine.explain_pipeline, auto_chunk_threshold_rows=100)
    monkeypatch.setattr("decoy_engine.explain_pipeline", plan)


def test_a_job_that_streams_to_its_target_gets_no_warning(
    tmp_path: Path, small: None, chunked: None
) -> None:
    config = _hashed(tmp_path)
    before = sorted(p.name for p in tmp_path.iterdir())
    result = runner.invoke(app, ["validate", config, "--json"])
    assert result.exit_code == EXIT_OK, result.output
    assert SAID not in result.stdout, result.stdout
    assert sorted(p.name for p in tmp_path.iterdir()) == before
    explained = runner.invoke(app, ["run", config, "--explain-plan", "--json"])
    plan = json.loads(explained.stdout)["execution_plan"]
    assert (plan["lane"], plan["memory_notice_due"]) == ("chunked", False), plan


def test_the_same_job_gets_one_where_the_run_cannot_stream(
    tmp_path: Path, small: None, chunked: None
) -> None:
    config = _hashed(tmp_path, post_scan={"integrity": True})
    result = runner.invoke(app, ["validate", config, "--json"])
    assert result.exit_code == EXIT_OK, result.output
    assert result.stdout.count(SAID) == 1, result.stdout
    explained = runner.invoke(app, ["run", config, "--explain-plan", "--json"])
    plan = json.loads(explained.stdout)["execution_plan"]
    assert (plan["memory_notice_due"], plan["memory_notice_provisional"]) == (True, False), plan


def _linked(tmp_path: Path, **extra: object) -> str:
    """Parent and child Parquet tables, keys hashed: a run writes each as it goes and checks the
    keys before it publishes."""
    keys = [str(i) for i in range(400)]
    tables, sources, targets = [], {}, {}
    for name, column in (("parent", "id"), ("child", "parent_id")):
        pq.write_table(pa.table({column: keys}), tmp_path / f"{name}.parquet")
        sources[name] = {"type": "file", "format": "parquet", "path": f"{name}.parquet"}
        targets[name] = {"type": "file", "format": "parquet", "path": f"{name}_out.parquet"}
        key = {"name": column, "strategy": "hash", "namespace": "k"}
        tables.append({"name": name, "columns": [key]})
    config = {
        "version": 2,
        "global_settings": {"seed": 1, "mask_secret_ref": TEST_MASK_SECRET_REF},
        "sources": sources,
        "tables": tables,
        "relationships": [
            {
                "parent": {"table": "parent", "columns": ["id"]},
                "children": [{"table": "child", "columns": ["parent_id"]}],
                "orphan_policy": "fail",
                "namespace": "k",
            }
        ],
        "targets": targets,
        **extra,
    }
    return str(_write(tmp_path, config))


def test_a_linked_job_that_runs_in_chunks_gets_no_warning(tmp_path: Path, small: None) -> None:
    config = _linked(tmp_path)
    before = sorted(p.name for p in tmp_path.iterdir())
    result = runner.invoke(app, ["validate", config, "--json"])
    assert result.exit_code == EXIT_OK, result.output
    assert SAID not in result.stdout, result.stdout
    assert sorted(p.name for p in tmp_path.iterdir()) == before
    explained = runner.invoke(app, ["run", config, "--explain-plan", "--json"])
    plan = json.loads(explained.stdout)["execution_plan"]
    assert (plan["route"], plan["memory_notice_due"]) == ("out_of_core", False), plan


def test_a_linked_job_that_cannot_run_in_chunks_gets_one(tmp_path: Path, small: None) -> None:
    config = _linked(tmp_path, post_scan={"integrity": True})
    result = runner.invoke(app, ["validate", config, "--json"])
    assert result.exit_code == EXIT_OK, result.output
    assert result.stdout.count(SAID) == 1, result.stdout
    explained = runner.invoke(app, ["run", config, "--explain-plan", "--json"])
    plan = json.loads(explained.stdout)["execution_plan"]
    assert (plan["memory_notice_due"], plan["memory_notice_provisional"]) == (True, False), plan


def test_validate_and_the_plan_hand_the_engine_a_sink_that_asks_for_the_key_check(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import decoy_engine

    asks: list[object] = []
    real = decoy_engine.explain_pipeline

    def record(*args: object, **kwargs: object) -> object:
        asks.append(getattr(kwargs.get("sink"), "gate_checks_written_keys", None))
        return real(*args, **kwargs)

    monkeypatch.setattr("decoy_engine.explain_pipeline", record)
    config = _linked(tmp_path)
    assert runner.invoke(app, ["run", config, "--explain-plan"]).exit_code == EXIT_OK
    assert runner.invoke(app, ["validate", config]).exit_code == EXIT_OK
    assert asks == [True, True]


# -- advice changes nothing of validate ------------------------------------------------------------


@pytest.mark.parametrize("command", [["validate"], ["validate", "preflight"]])
def test_the_advice_does_not_make_the_status_a_warning(
    tmp_path: Path, small: None, command: list[str]
) -> None:
    result = _run(tmp_path, command, "--fail-on-warning", "--json")
    document = json.loads(result.stdout)
    assert (result.exit_code, document["status"]) == (EXIT_OK, "ok"), result.output
    assert document.get("warn_count", 0) == 0


@pytest.mark.parametrize("command", [["validate"], ["validate", "preflight"]])
def test_the_advice_is_no_refusal_under_quiet(
    tmp_path: Path, small: None, command: list[str]
) -> None:
    result = _run(tmp_path, command, "--fail-on-warning", "--quiet")
    assert (result.exit_code, result.stderr) == (EXIT_OK, ""), result.output


def test_the_advice_is_no_counted_warning_in_the_summary(tmp_path: Path, small: None) -> None:
    result = _run(tmp_path, ["validate", "preflight"], "--fail-on-warning")
    assert result.exit_code == EXIT_OK, result.output
    assert "--fail-on-warning is set" not in result.output


# -- validate reads no source whole and writes no row ----------------------------------------------


@pytest.fixture
def reads(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Record every whole read of a source and every staged write of rows."""
    seen: list[str] = []

    def spy(name: str) -> None:
        module, _, attribute = name.rpartition(".")
        real = getattr(importlib.import_module(module), attribute)

        def recorded(*args: object, **kwargs: object) -> object:
            seen.append(attribute)
            return real(*args, **kwargs)

        monkeypatch.setattr(name, recorded)

    spy("decoy_engine.execution.pipeline._lazy_input.materialize_source")
    spy("decoy_engine.execution._pipeline_sources.materialize_source")
    spy("decoy_engine.execution.pipeline._subset_stage.stage_typed_sources")
    return seen


_CAST = {
    "logical_type": "integer",
    "parse_format": {"id": "integer/ascii/v1"},
    "output_format": {"id": "integer/ascii/v1"},
}


def _needs_the_table(kind: str, tmp_path: Path) -> str:
    column: dict[str, Any] = {"name": "pid", "strategy": "passthrough"}
    extra: dict[str, object] = {}
    if kind == "resident-cast":
        column |= _CAST
    else:
        seed = {"table": "people", "mode": "sample", "key_columns": ["pid"], "fraction": 0.5}
        extra["subset"] = {"seeds": [seed]}
    pq.write_table(pa.table({"pid": [str(i) for i in range(400)]}), tmp_path / "people.parquet")
    config = {
        "version": 2,
        "global_settings": {"seed": 1},
        "sources": {
            "people": {
                "type": "file",
                "format": "parquet",
                "path": str(tmp_path / "people.parquet"),
            }
        },
        "tables": [{"name": "people", "columns": [column]}],
        "targets": {"people": {"type": "file", "format": "parquet", "path": "people_out.parquet"}},
        **extra,
    }
    return str(_write(tmp_path, config))


@pytest.mark.parametrize("kind", ["resident-cast", "subset"])
@pytest.mark.parametrize("command", [["validate"], ["validate", "preflight"]])
def test_validate_says_nothing_where_it_would_have_to_read_the_table(
    tmp_path: Path, small: None, reads: list[str], kind: str, command: list[str]
) -> None:
    result = runner.invoke(app, [*command, _needs_the_table(kind, tmp_path), "--json"])
    assert result.exit_code == EXIT_OK, result.output
    assert reads == []
    assert SAID not in result.stdout


@pytest.fixture
def passes(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Every pass that counts the rows of a text source."""
    seen: list[str] = []
    for name in (
        "decoy_engine.profile._lazy_csv.CsvLazySource",
        "decoy_engine.profile._lazy_fixed_width.FixedWidthLazySource",
    ):
        module, _, source = name.rpartition(".")
        real = getattr(importlib.import_module(module), source)._measure

        def recorded(
            self: object, real: Callable[[object], object] = real, source: str = source
        ) -> object:
            seen.append(source)
            return real(self)

        monkeypatch.setattr(f"{name}._measure", recorded)
    return seen


def _text_source(kind: str, tmp_path: Path) -> str:
    config = _shuffle(tmp_path)
    if kind == "fixed-width":
        path = tmp_path / "people.dat"
        path.write_text("".join(f"{i:04d}a@b.c\n" for i in range(50)), encoding="utf-8")
        columns = [
            {"name": "pid", "start": 0, "width": 4},
            {"name": "email", "start": 4, "width": 5},
        ]
        config["sources"]["people"] = {
            "type": "file",
            "format": "fixed_width",
            "path": str(path),
            "layout": {"columns": columns},
        }
    return str(_write(tmp_path, config))


@pytest.mark.parametrize("kind", ["csv", "fixed-width"])
@pytest.mark.parametrize("command", [["validate"], ["validate", "preflight"]])
def test_validate_counts_no_rows_of_a_text_source(
    tmp_path: Path, small: None, passes: list[str], kind: str, command: list[str]
) -> None:
    config = _text_source(kind, tmp_path)
    result = runner.invoke(app, [*command, config, "--json"])
    assert result.exit_code == EXIT_OK, result.output
    assert passes == []
    assert SAID not in result.stdout
    # The plan still counts them, so the spy does see a pass where there is one.
    assert runner.invoke(app, ["run", config, "--explain-plan"]).exit_code == EXIT_OK
    assert passes != []


# -- validate asks with the run's own options ------------------------------------------------------


def test_validate_and_the_plan_ask_with_the_same_options(
    tmp_path: Path, small: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    import decoy_engine

    asked: list[dict[str, Any]] = []
    real = decoy_engine.explain_pipeline

    def record(*args: object, **kwargs: object) -> object:
        asked.append(kwargs)
        return real(*args, **kwargs)

    monkeypatch.setattr("decoy_engine.explain_pipeline", record)
    monkeypatch.setenv("DECOY_MAX_MEMORY", "3GiB")
    config = _hashed(tmp_path)
    assert runner.invoke(app, ["run", config, "--explain-plan"]).exit_code == EXIT_OK
    assert runner.invoke(app, ["validate", config]).exit_code == EXIT_OK
    plan, validated = asked
    assert plan["out_of_core_budget_bytes"] == validated["out_of_core_budget_bytes"] == 3 * 2**30
    # A key provider is the run's secret, not an option: `validate` leaves the config's own
    # reference to the engine.
    assert plan.keys() - {"key_provider"} == validated.keys()
    for name in ("engine_version", "vault_writer", "fidelity_report", "post_validation"):
        assert plan[name] == validated[name], name
    assert ("sink" in plan) == ("sink" in validated)


# -- the notice is recorded when it arrives --------------------------------------------------------


@pytest.mark.parametrize("flags", [[], ["--quiet"]], ids=["default", "quiet"])
def test_a_run_that_fails_after_the_notice_still_records_it(
    tmp_path: Path, small: None, monkeypatch: pytest.MonkeyPatch, flags: list[str]
) -> None:
    import decoy_engine

    real = decoy_engine.run_pipeline

    def fail_late(*args: object, **kwargs: object) -> None:
        real(*args, **kwargs)
        raise MemoryError

    monkeypatch.setattr("decoy_engine.run_pipeline", fail_late)
    stored = tmp_path / "result.json"
    result = _run(tmp_path, ["run"], "--result", str(stored), *flags)
    assert result.exit_code == EXIT_CAPACITY, result.output
    warnings = json.loads(stored.read_text(encoding="utf-8"))["warnings"]
    assert [w["code"] for w in warnings].count(CODE) == 1
