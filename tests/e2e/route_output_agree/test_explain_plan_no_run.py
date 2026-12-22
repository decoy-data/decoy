"""ROA C2: `decoy run --explain-plan` prints the initial plan and stops.

The plan is the engine's `explain_pipeline` answer for the same inputs a run uses. No executor
starts, and no target, run folder, `LATEST`, library record, evidence, report or notification is
written. Plan: ROUTE-OUTPUT-AGREE C2, sections 2 to 4.
"""

from __future__ import annotations

import dataclasses
import json as _json
import tempfile
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol

import pytest
from click.testing import Result
from decoy_engine import route_summary
from decoy_engine.run_result import route_name
from typer.testing import CliRunner

from decoy.__main__ import app
from decoy.cli.exit_codes import EXIT_INPUT
from decoy.cli.run._context import PlanView
from tests.e2e.pre_scan_run._fixtures import write_pipeline
from tests.e2e.route_output_agree.test_label_equals_engine import SHAPES, Shape
from tests.e2e.run_boundary import _harness as h
from tests.e2e.run_boundary._project import PIPELINE
from tests.e2e.run_boundary._project import Shape as ProjectShape
from tests.e2e.run_stream._chunked_cases import CASES
from tests.e2e.run_stream._support import PLAIN, single_build
from tests.e2e.test_duckdb_source import _config as duckdb_config
from tests.e2e.test_duckdb_source import _make_duckdb
from tests.e2e.test_run_native import _requires_real_companion
from tests.keyed_secret import TEST_MASK_SECRET, TEST_MASK_SECRET_ENV

pytestmark = pytest.mark.usefixtures("mask_secret")

runner = CliRunner()
HEADING = "Execution plan (not run)"
_EXEC = "decoy_engine.execution."
# Every engine function that executes a route. Each is called through its module attribute.
_EXECUTORS = (
    "_pipeline_route_dispatch.execute_route",
    "_pipeline_route_exec.run_sequential_route",
    "_pipeline_route_exec.run_out_of_core_route",
    "_pipeline_mixed_route.run_mixed_route",
    "_pipeline_full_frame.run_full_frame_route",
    "_unified_slice.maybe_run_unified_slice",
)


class Summary(Protocol):
    """The part of the engine's `route_summary` this file compares."""

    @property
    def planned_route(self) -> str | None: ...
    @property
    def planned_reason_code(self) -> str | None: ...
    @property
    def lane(self) -> str | None: ...


@dataclass
class Engine:
    """What the CLI sent to each engine entry point, and what came back."""

    plans: list[PlanView] = field(default_factory=list)
    metrics: list[dict] = field(default_factory=list)
    explain_kwargs: list[dict] = field(default_factory=list)
    run_kwargs: list[dict] = field(default_factory=list)


def _spy(monkeypatch: pytest.MonkeyPatch, shape: Shape | None = None) -> Engine:
    """Wrap both entry points; `shape.engine_kwargs` reaches both, so a small fixture takes the
    same route in the plan and in the run."""
    import decoy_engine

    extra = {} if shape is None else shape.engine_kwargs
    seen = Engine()
    real_run, real_explain = decoy_engine.run_pipeline, decoy_engine.explain_pipeline

    def run(config, sources, **kwargs):
        seen.run_kwargs.append(kwargs)
        result = real_run(config, sources, **{**kwargs, **extra})
        seen.metrics.append(result.quality_metrics)
        return result

    def explain(config, sources, **kwargs):
        seen.explain_kwargs.append(kwargs)
        plan = real_explain(config, sources, **{**kwargs, **extra})
        seen.plans.append(plan)
        return plan

    monkeypatch.setattr(decoy_engine, "run_pipeline", run)
    monkeypatch.setattr(decoy_engine, "explain_pipeline", explain)
    return seen


def _patch_executors(monkeypatch: pytest.MonkeyPatch, entered: list[str]) -> None:
    """Make every route executor record its entry and then raise."""
    for dotted in _EXECUTORS:

        def boom(*_args: object, _name: str = dotted, **_kwargs: object) -> None:
            entered.append(_name)
            raise RuntimeError("an executor ran")

        monkeypatch.setattr(_EXEC + dotted, boom)


def _json_of(result: Result) -> dict:
    return _json.loads(result.stdout)


def _plan_agrees(plan: PlanView, summary: Summary) -> None:
    """The plan names the route the run was planned onto, in the run's own words."""
    assert route_name(plan.route, plan.lane) == summary.planned_route
    assert plan.route_reason == summary.planned_reason_code
    assert plan.lane == summary.lane


def _agree(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, name: str, leg: tuple[str, ...]
) -> None:
    shape = SHAPES[name]
    config = shape.build(tmp_path)
    flags = (*shape.flags, *leg)
    eng = _spy(monkeypatch, shape)
    entered: list[str] = []
    with monkeypatch.context() as patched:
        _patch_executors(patched, entered)
        explained = runner.invoke(app, ["run", str(config), *flags, "--explain-plan", "--json"])
    assert explained.exit_code == 0, explained.output
    assert entered == [], "the plan reached a route executor"
    payload = _json_of(explained)
    assert payload["plan_only"] is True
    assert "result" not in payload
    assert not list(tmp_path.glob("*out.csv")), "the plan wrote a target"
    assert len(eng.plans) == 1 and eng.metrics == []

    ran = runner.invoke(app, ["run", str(config), *flags, "--json"])
    assert ran.exit_code == 0, ran.output
    plan, summary = eng.plans[-1], route_summary(eng.metrics[-1])
    # The plan was asked for what the run was asked for, the strict stream included.
    asked, sent = eng.explain_kwargs[-1], eng.run_kwargs[-1]
    # Each side prepares its own key provider, so only its presence is compared.
    same = {k for k in asked if k not in ("sink", "key_provider")}
    assert {k: asked[k] for k in same} == {k: sent[k] for k in same}
    assert ("key_provider" in asked) == ("key_provider" in sent)
    if "--chunked" in flags:
        assert asked["execution_mode"] == "stream"
        assert asked["stream_tables"] and asked["chunk_size_rows"]
    # The route precondition comes first: a fixture on the wrong route proves nothing.
    if shape.route is not None:
        assert summary.label is not None and summary.label.split(" ")[0] == shape.route
    # Both raw JSON fields are the plan the engine returned, not the run's label.
    fields = payload["execution_plan"]
    assert fields["route"] == plan.route and fields["lane"] == plan.lane
    assert fields["route_reason"] == plan.route_reason
    assert fields["probe_required"] is plan.probe_required
    if not plan.probe_required:
        _plan_agrees(plan, summary)
    if shape.transitions:
        assert len(summary.transitions) == 1
    if name in ("chunked_one", "chunked_three"):
        human = runner.invoke(app, ["run", str(config), *flags, "--explain-plan"])
        assert human.exit_code == 0, human.output
        lines = [ln.strip() for ln in human.stdout.splitlines() if ln.strip().startswith("Route:")]
        assert len(lines) == 1, human.stdout
        assert lines[0].split("Route:", 1)[1].strip() == summary.planned_route == "chunked"


@pytest.mark.parametrize("shape", sorted(SHAPES))
def test_explain_plan_matches_the_run_on_python(
    shape: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, force_absent_companion: None
) -> None:
    _agree(tmp_path, monkeypatch, shape, ("--no-native",))


@_requires_real_companion
@pytest.mark.parametrize("shape", sorted(SHAPES))
def test_explain_plan_matches_the_run_on_native(
    shape: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _agree(tmp_path, monkeypatch, shape, ())


@pytest.mark.parametrize("shape", ["full_frame", "chunked_one", "sequential", "mixed_declined"])
def test_the_executor_guard_trips_on_an_ordinary_run(
    shape: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, force_absent_companion: None
) -> None:
    """The guard of the matrix above is real: the same patches fire on a run."""
    config = SHAPES[shape].build(tmp_path)
    _spy(monkeypatch, SHAPES[shape])
    entered: list[str] = []
    _patch_executors(monkeypatch, entered)
    flags = (*SHAPES[shape].flags, "--no-native")
    ran = runner.invoke(app, ["run", str(config), *flags, "--json"])
    assert entered, "no executor was reached by a run"
    assert ran.exit_code != 0


# --- nothing is written -------------------------------------------------------------------


def _snapshot(root: Path) -> dict[str, str]:
    """Every file under the project (the library, targets, run folders and `LATEST` included)."""
    out = h.tree(root, (".",))
    out["LATEST"] = repr(h.read_latest(root))
    return out


_WRITES_NOTHING: dict[str, tuple[ProjectShape, tuple[str, ...]]] = {
    "full_frame": (ProjectShape(), ()),
    "chunked_three": (ProjectShape(tables=3), ("--chunked",)),
    "out_dir": (ProjectShape(), ("--out-dir", "fixed")),
}


@pytest.mark.usefixtures("force_absent_companion")
@pytest.mark.parametrize("case", sorted(_WRITES_NOTHING))
def test_explain_plan_writes_nothing(
    case: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    shape, flags = _WRITES_NOTHING[case]
    session = h.make_session(tmp_path, shape, monkeypatch)
    before = _snapshot(session.root)
    cap = session.invoke(["run", str(PIPELINE), *flags, "--explain-plan"])
    assert cap.exit_code == 0, cap.stderr
    assert HEADING in cap.stdout
    assert any(ln.strip().startswith("Route:") for ln in cap.stdout.splitlines())
    assert _snapshot(session.root) == before
    assert not (session.root / "fixed").exists()


@pytest.mark.usefixtures("force_absent_companion")
def test_explain_plan_quiet_prints_nothing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    session = h.make_session(tmp_path, ProjectShape(), monkeypatch)
    before = _snapshot(session.root)
    cap = session.invoke(["run", str(PIPELINE), "--explain-plan", "--quiet"])
    assert cap.exit_code == 0, cap.stderr
    assert cap.stdout == ""
    assert _snapshot(session.root) == before


# --- refusals and failures write nothing --------------------------------------------------


def _refusal(result: Result) -> tuple[int, tuple[str, ...], object]:
    document = h.parse_json(result.stdout)
    code = None if document is None else document.get("code")
    return result.exit_code, tuple(h.stderr_codes(result.stderr)), code


def _pre_scan_block(root: Path) -> tuple[Path, tuple[str, ...]]:
    fail = {"detectors": ["regex"], "on_findings": "fail"}
    cfg = write_pipeline(root, pre_scan=fail, email="passthrough", ssn="passthrough")
    return cfg, ("--json",)


def _best_effort(root: Path) -> tuple[Path, tuple[str, ...]]:
    build = single_build(root, columns=PLAIN, extra={"delivery": {"mode": "best_effort"}})
    return build(root)[0], ("--json",)


def _corrupt_footer(root: Path) -> tuple[Path, tuple[str, ...]]:
    return CASES["corrupt_footer_pq"].build(root), ("--chunked", "--chunk-size", "2", "--json")


def _planning_refusal(root: Path) -> tuple[Path, tuple[str, ...]]:
    return CASES["csv_fpe_hash"].build(root), ("--chunked", "--chunk-size", "2", "--json")


_FAILURES: dict[str, Callable[[Path], tuple[Path, tuple[str, ...]]]] = {
    "pre_scan_block": _pre_scan_block,
    "best_effort": _best_effort,
    "source_read": _corrupt_footer,
    "planning_refusal": _planning_refusal,
}
# These end in the CLI before the planner is called; only `planning_refusal` ends inside it.
_BEFORE_PLANNER = {"pre_scan_block", "best_effort", "source_read"}


def _private_env(monkeypatch: pytest.MonkeyPatch, home: Path) -> None:
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv(TEST_MASK_SECRET_ENV, TEST_MASK_SECRET)
    monkeypatch.delenv("DECOY_LIBRARY", raising=False)


@pytest.mark.usefixtures("force_absent_companion")
@pytest.mark.parametrize("case", sorted(_FAILURES))
def test_explain_plan_failure_writes_nothing(
    case: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The plan ends the way a run does and leaves its folder as it found it. Each side has its
    own folder, built from the same fixture."""
    _private_env(monkeypatch, tmp_path / "home")
    if case == "planning_refusal":
        from decoy_engine.execution.pipeline import _stream

        monkeypatch.setattr(_stream, "_compat_failure", lambda ctx, tables: "seeded decline")
    plan_dir, run_dir = tmp_path / "explain", tmp_path / "ordinary"
    plan_dir.mkdir()
    run_dir.mkdir()
    eng = _spy(monkeypatch)
    plan_cfg, flags = _FAILURES[case](plan_dir)
    run_cfg, _ = _FAILURES[case](run_dir)
    before = h.tree(plan_dir, (".",))
    explained = runner.invoke(app, ["run", str(plan_cfg), *flags, "--explain-plan"])
    ran = runner.invoke(app, ["run", str(run_cfg), *flags])
    assert explained.exit_code != 0 and ran.exit_code != 0, (explained.output, ran.output)
    assert _refusal(explained) == _refusal(ran)
    assert h.tree(plan_dir, (".",)) == before
    if case in _BEFORE_PLANNER:
        assert eng.explain_kwargs == [], "a refusal before the plan reached the planner"
    else:
        assert eng.explain_kwargs, "the refusal did not come from the planner"
    if case == "planning_refusal":
        assert explained.exit_code == EXIT_INPUT, explained.output
        assert "streaming_unavailable" in explained.output
    if case == "source_read":
        assert "7000000000" not in explained.output


@pytest.mark.usefixtures("force_absent_companion")
def test_explain_plan_interrupt_cleans_up(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _private_env(monkeypatch, tmp_path / "home")
    db = _make_duckdb(tmp_path / "in.duckdb")
    config = duckdb_config(tmp_path, {})
    made: list[Path] = []
    real_mkdtemp = tempfile.mkdtemp

    def mkdtemp(prefix: str | None = None, **kwargs: str) -> str:
        path = real_mkdtemp(prefix=prefix, **kwargs)
        if (prefix or "").startswith("decoy-duckdb-"):
            made.append(Path(path))
        return path

    def interrupted(config: dict, sources: object, **kwargs: object) -> None:
        assert made and made[0].is_dir() and any(made[0].iterdir()), "no staged snapshot"
        raise KeyboardInterrupt

    import decoy_engine

    monkeypatch.setattr(tempfile, "mkdtemp", mkdtemp)
    monkeypatch.setattr(decoy_engine, "explain_pipeline", interrupted)
    before = h.tree(tmp_path, (".",))
    result = runner.invoke(
        app, ["run", str(config), "--duckdb-source", f"people={db}", "--explain-plan"]
    )
    assert result.exit_code == 130, result.output
    assert len(made) == 1 and not made[0].exists()
    assert h.tree(tmp_path, (".",)) == before


# --- route inputs reach the plan ----------------------------------------------------------


@pytest.mark.usefixtures("force_absent_companion")
@pytest.mark.parametrize(
    ("flag", "keyword"), [("--fidelity", "fidelity_report"), ("--check-output", "post_validation")]
)
def test_explain_plan_report_flags_reach_the_plan(
    flag: str, keyword: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    shape = SHAPES["chunked_auto_split"]
    config = shape.build(tmp_path)
    eng = _spy(monkeypatch, shape)
    args = ["run", str(config), "--no-native", flag]
    explained = runner.invoke(app, [*args, "--explain-plan", "--json"])
    assert explained.exit_code == 0, explained.output
    assert eng.explain_kwargs and eng.explain_kwargs[-1][keyword] is True
    ran = runner.invoke(app, [*args, "--json"])
    assert ran.exit_code == 0, ran.output
    _plan_agrees(eng.plans[-1], route_summary(eng.metrics[-1]))


@pytest.mark.usefixtures("force_absent_companion")
@pytest.mark.parametrize("provisional", [True, False])
def test_explain_plan_probe_required(
    provisional: bool, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The engine owns the real probe decision (engine `test_explain_no_probe.py`); the CLI
    shows what it is told."""
    import decoy_engine

    real = decoy_engine.explain_pipeline

    def explain(config: dict, sources: object, **kwargs: object):
        plan = real(config, sources, **kwargs)
        return dataclasses.replace(plan, probe_required=provisional)

    monkeypatch.setattr(decoy_engine, "explain_pipeline", explain)
    config = SHAPES["full_frame"].build(tmp_path)
    as_json = runner.invoke(app, ["run", str(config), "--no-native", "--explain-plan", "--json"])
    assert as_json.exit_code == 0, as_json.output
    assert _json_of(as_json)["execution_plan"]["probe_required"] is provisional
    human = runner.invoke(app, ["run", str(config), "--no-native", "--explain-plan"])
    assert human.exit_code == 0, human.output
    assert ("Provisional:" in human.stdout) is provisional


# --- flags a plan refuses -----------------------------------------------------------------

_RUN_ONLY = {
    "--evidence-out": ("--evidence-out", "ev.json"),
    "--integrity-out": ("--integrity-out", "integrity.json"),
    "--notify": ("--notify", "bogus"),
    "--vault": ("--vault", "v.bin"),
    "--result": ("--result", "result.json"),
    "--sample": ("--sample", "5"),
    "--all": ("--all",),
}


@pytest.mark.usefixtures("force_absent_companion")
@pytest.mark.parametrize("flag", sorted(_RUN_ONLY))
def test_explain_plan_refuses_run_only_flags(
    flag: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    session = h.make_session(tmp_path, ProjectShape(), monkeypatch)
    before = _snapshot(session.root)
    args = ["run"] if flag == "--all" else ["run", str(PIPELINE)]
    cap = session.invoke([*args, *_RUN_ONLY[flag], "--explain-plan"])
    assert cap.exit_code == 2, cap.stderr
    assert "usage.explain_plan_flag" in cap.stderr
    assert _snapshot(session.root) == before
    assert not (session.root / "result.json").exists()
