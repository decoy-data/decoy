"""KEY-ONE C3: the mask key is admitted before any source is touched.

In `decoy/cli/run/_prepare.py` the calls that read or stage a source (or make the DuckDB temp
dir) appear only inside `_stage_and_load`. That function takes an `AdmittedRun`, which only
`_admit` builds, and `prepare` calls `_admit` first. A new source touch in `prepare` or `_admit`
is red here, so the order cannot drift back.
"""

from __future__ import annotations

import ast
from pathlib import Path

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
    "mkdtemp",
}

# `--rows` runs the gate on a scaled copy of the config and reads no source and no key (it has
# no mask table), so it has nothing to admit.
PREVIEW_GATE = {("prepare_preview", "check_before_run")}


def _called_name(call: ast.Call) -> str | None:
    func = call.func
    if isinstance(func, ast.Name):
        return func.id
    if isinstance(func, ast.Attribute):
        return func.attr
    return None


def _functions(tree: ast.Module) -> dict[str, ast.FunctionDef]:
    return {n.name: n for n in tree.body if isinstance(n, ast.FunctionDef)}


def _calls(node: ast.AST) -> list[ast.Call]:
    return sorted(
        (n for n in ast.walk(node) if isinstance(n, ast.Call)),
        key=lambda n: (n.lineno, n.col_offset),
    )


def _prepare_tree() -> ast.Module:
    return ast.parse(PREPARE.read_text(encoding="utf-8"))


def test_source_touches_sit_only_in_stage_and_load() -> None:
    funcs = _functions(_prepare_tree())
    stray = {
        (name, _called_name(c))
        for name, fn in funcs.items()
        if name != "_stage_and_load"
        for c in _calls(fn)
        if _called_name(c) in SOURCE_TOUCHES
    }
    assert stray - PREVIEW_GATE == set()
    # Not vacuous: every watched call is still made inside `_stage_and_load`.
    inside = {_called_name(c) for c in _calls(funcs["_stage_and_load"])}
    assert SOURCE_TOUCHES <= inside


def test_stage_and_load_requires_an_admitted_run() -> None:
    args = _functions(_prepare_tree())["_stage_and_load"].args.args
    assert [a.arg for a in args][1:] == ["admitted"]
    annotation = args[1].annotation
    assert isinstance(annotation, ast.Name) and annotation.id == "AdmittedRun"


def test_admitted_run_is_built_only_in_admit() -> None:
    builders: set[tuple[str, str]] = set()
    for path in sorted(SRC.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for top in ast.walk(tree):
            if not isinstance(top, ast.FunctionDef):
                continue
            for c in _calls(top):
                if _called_name(c) == "AdmittedRun":
                    builders.add((path.relative_to(SRC).as_posix(), top.name))
    assert builders == {("cli/run/_prepare.py", "_admit")}


def test_prepare_admits_before_it_stages() -> None:
    names = [_called_name(c) for c in _calls(_functions(_prepare_tree())["prepare"])]
    assert names.index("_admit") < names.index("_stage_and_load")
