"""KEY-ONE C3: the mask key is admitted before any source is touched.

In `decoy/cli/run/_prepare.py` the calls that read or stage a source (or make the DuckDB temp
dir) appear only inside `_stage_and_load`. That function takes an `AdmittedRun`, which only
`_admit` builds, and `prepare` calls `_admit` first. A new source touch in `prepare` or `_admit`
is red here, so the order cannot drift back.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest
from tests.sentry.io_policy._calls import Site, leaf, sites

# The host-resource sentry flags these AST tests (clock, memory); they run serially.
pytestmark = pytest.mark.serial

ROOT = Path(__file__).resolve().parents[3]
SRC = ROOT / "src" / "decoy"
PREPARE = SRC / "cli" / "run" / "_prepare.py"

SOURCE_TOUCHES = {
    "acquire_relation",
    "check_declared_before_acquire",
    "check_static_before_acquire",
    "check_before_run",
    "check_before_read",
    "run_pre_scan",
    "_load_chunked_sources",
    "_load_sources_from_config",
    "_snapshot_folder",
}

# `--rows` runs the gate on a scaled copy of the config and reads no source and no key (it has
# no mask table), so it has nothing to admit.
PREVIEW_GATE = {("prepare_preview", "check_before_run")}


def _calls(tree: ast.AST) -> list[tuple[str, str | None, Site]]:
    """Every call as (top-level function, resolved member name, site), in source order.

    The shared scanner resolves an aliased import to what it stands for, so `_ar(...)` after
    `from x import acquire_relation as _ar` counts as `acquire_relation`.
    """
    found = [
        (s.scope.split(".")[0], leaf(s.node, s.bound), s)
        for s in sites(tree)
        if isinstance(s.node, ast.Call)
    ]
    return sorted(found, key=lambda t: (t[2].lineno, t[2].node.col_offset))


def _stray(tree: ast.AST) -> set[tuple[str, str | None]]:
    return {
        (fn, name)
        for fn, name, _s in _calls(tree)
        if fn != "_stage_and_load" and name in SOURCE_TOUCHES
    }


def _functions(tree: ast.Module) -> dict[str, ast.FunctionDef]:
    return {n.name: n for n in tree.body if isinstance(n, ast.FunctionDef)}


def _prepare_tree() -> ast.Module:
    return ast.parse(PREPARE.read_text(encoding="utf-8"))


def test_source_touches_sit_only_in_stage_and_load() -> None:
    tree = _prepare_tree()
    assert _stray(tree) - PREVIEW_GATE == set()
    # Not vacuous: every watched call is still made inside `_stage_and_load`.
    inside = {name for fn, name, _s in _calls(tree) if fn == "_stage_and_load"}
    assert SOURCE_TOUCHES <= inside


def test_an_aliased_source_call_in_admit_is_caught() -> None:
    planted = ast.parse(
        "def _admit(cfg):\n"
        "    from decoy.cli._duckdb_source import acquire_relation as _ar\n"
        "    return _ar(cfg)\n"
        "def _stage_and_load(cfg, admitted):\n"
        "    from decoy.cli._duckdb_source import acquire_relation\n"
        "    return acquire_relation(cfg)\n"
    )
    assert _stray(planted) == {("_admit", "acquire_relation")}


def test_stage_and_load_requires_an_admitted_run() -> None:
    args = _functions(_prepare_tree())["_stage_and_load"].args.args
    assert [a.arg for a in args][1:] == ["admitted"]
    annotation = args[1].annotation
    assert isinstance(annotation, ast.Name) and annotation.id == "AdmittedRun"


def test_admitted_run_is_built_only_in_admit() -> None:
    builders: set[tuple[str, str]] = set()
    for path in sorted(SRC.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for fn, name, _s in _calls(tree):
            if name == "AdmittedRun":
                builders.add((path.relative_to(SRC).as_posix(), fn))
    assert builders == {("cli/run/_prepare.py", "_admit")}


def test_prepare_admits_before_it_stages() -> None:
    names = [name for fn, name, _s in _calls(_prepare_tree()) if fn == "prepare"]
    assert names.index("_admit") < names.index("_stage_and_load")
