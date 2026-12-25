"""G-ONE-SINK: one place a run decides on a sink, one `TransactionalSink`, no I/O in it.

Rules, from the RUN-STREAM plan (section 8):

* `run_pipeline(..., sink=...)` is called in one function, `execute`. The keyword may be spelled
  `sink=`, `**{"sink": ...}` (the form `execute` uses) or `**dict(sink=...)`.
* One class defines `write_batches` (`TargetSink`) and one function is named
  `sink_unused_reason`. Each is an exact `(path, name)` entry; the allowlist has three entries
  and may not grow.
* `src/decoy/cli/io/` never imports `decoy.cli.run` (H5), in any import shape, function-local
  imports included.
* `delivery/_engine_sink.py` does no I/O of its own: it names none of the writers, and
  `place_target` only inside `TargetSink.committed_table_path`.
* Every code `sink_unused_reason` returns is a member of `SINK_UNUSED_CODES`.
* G-ONE-PIPELINE (RUN-STREAM S2b): under `src/decoy/cli/run/` `run_pipeline` is called exactly
  once in `execute` and once in `execute_preview`, and `run_mask_chunked` is named nowhere under
  `src/decoy/`: `--chunked` is the strict stream of the one call, not a second path.
* Every read-failure case of `decoy run --chunked` has a plain-run twin (AT-S2i).

Covered shapes are the ones a person writes by habit. `eval`, `importlib.import_module` with a
computed name and a `**kwargs` variable built elsewhere are deliberate evasion (out of scope).
"""

from __future__ import annotations

import ast
import json
import subprocess
import sys
from collections import Counter
from collections.abc import Iterator
from pathlib import Path

from tests.child_env import child_env
from tests.sentry.io_policy._calls import leaf, sites

ROOT = Path(__file__).resolve().parents[3]
SRC = ROOT / "src"
IO = SRC / "decoy" / "cli" / "io"
ENGINE_SINK = "src/decoy/cli/io/delivery/_engine_sink.py"
POLICY = "src/decoy/cli/run/_sink_policy.py"

ALLOWED = frozenset(
    {
        ("sink_call", "src/decoy/cli/run/_execute.py", "execute"),
        ("writer", ENGINE_SINK, "TargetSink"),
        ("policy", POLICY, "sink_unused_reason"),
    }
)
RUN_ENTRY = "run_pipeline"
SINK = "sink"
FORBIDDEN_IO = frozenset(
    {
        "open",
        "write_text",
        "write_bytes",
        "staged_local_target",
        "write_table",
        "write_target",
        "write_targets",
        "write_chunked_output",
        "ExitStack",
    }
)
PLACE = "place_target"
PLACE_SCOPE = "TargetSink.committed_table_path"
RUN_PACKAGE = "decoy.cli.run"


# --- run_pipeline(sink=...) -------------------------------------------------------------------


def _dict_has_sink(node: ast.AST) -> bool:
    """A `**` operand that carries the key: a dict display (in any branch of an `if`) or `dict(...)`."""
    for part in ast.walk(node):
        if isinstance(part, ast.Dict) and any(
            isinstance(k, ast.Constant) and k.value == SINK for k in part.keys
        ):
            return True
        if (
            isinstance(part, ast.Call)
            and isinstance(part.func, ast.Name)
            and part.func.id == "dict"
            and any(k.arg == SINK for k in part.keywords)
        ):
            return True
    return False


def _passes_sink(call: ast.Call) -> bool:
    return any(
        (k.arg == SINK) or (k.arg is None and _dict_has_sink(k.value)) for k in call.keywords
    )


# A call that takes `run_pipeline` as a positional argument runs it later (`partial(run_pipeline)`,
# `pool.submit(run_pipeline, ...)`, `copy_context().run(run_pipeline, ...)`). These helpers only
# inspect it and are not calls.
INSPECTORS = frozenset({"run_pipeline_kwargs"})


def run_entry_calls(source: str) -> list[tuple[ast.Call, str]]:
    """(call, scope) of each call that runs `run_pipeline`: direct, or any call that takes it as a
    positional argument, bar the named `INSPECTORS`.

    The one recognizer for both the sink rule and the one-call-per-entry rule."""
    found = []
    for s in sites(ast.parse(source)):
        node = s.node
        if not isinstance(node, ast.Call):
            continue
        direct = leaf(node, s.bound) == RUN_ENTRY
        wrapped = leaf(node, s.bound) not in INSPECTORS and any(
            isinstance(a, (ast.Name, ast.Attribute)) and leaf(a, s.bound) == RUN_ENTRY
            for a in node.args
        )
        if direct or wrapped:
            found.append((node, s.scope))
    return found


def sink_calls(source: str) -> list[tuple[int, str]]:
    """(line, scope) of each call that hands `sink` to `run_pipeline`, directly or wrapped."""
    return [(c.lineno, scope) for c, scope in run_entry_calls(source) if _passes_sink(c)]


def _walk_src() -> Iterator[tuple[str, str]]:
    for path in sorted((SRC / "decoy").rglob("*.py")):
        yield str(path.relative_to(ROOT)), path.read_text(encoding="utf-8")


def _qualify(scope: str) -> str:
    return scope.split(".")[0]


def defs(source: str) -> list[tuple[str, int, str]]:
    """The three kinds of site: ("sink_call", line, function), ("writer", line, class), ("policy", line, name)."""
    tree = ast.parse(source)
    found: list[tuple[str, int, str]] = [
        ("sink_call", line, _qualify(scope)) for line, scope in sink_calls(source)
    ]
    for node in ast.walk(tree):
        if isinstance(node, ast.ClassDef):
            for item in node.body:
                named = (
                    isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef))
                    and item.name == "write_batches"
                ) or (
                    isinstance(item, ast.Assign)
                    and any(
                        isinstance(t, ast.Name) and t.id == "write_batches" for t in item.targets
                    )
                )
                if named:
                    found.append(("writer", item.lineno, node.name))
        if (
            isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
            and node.name == "sink_unused_reason"
        ):
            found.append(("policy", node.lineno, node.name))
        if (
            isinstance(node, ast.Name)
            and node.id == "sink_unused_reason"
            and isinstance(node.ctx, ast.Store)
        ):
            found.append(("policy", node.lineno, node.id))
    return found


def violations(source: str, rel: str) -> list[str]:
    """Each site in `source` (a file at `rel`) that is not an exact allowlisted entry."""
    return sorted(
        f"{rel}:{line}: {kind} site {name} is not allowlisted"
        for kind, line, name in defs(source)
        if (kind, rel, name) not in ALLOWED
    )


def _scan() -> tuple[list[str], set[tuple[str, str, str]]]:
    bad: list[str] = []
    hit: set[tuple[str, str, str]] = set()
    for rel, source in _walk_src():
        bad.extend(violations(source, rel))
        hit.update((k, rel, name) for k, _l, name in defs(source) if (k, rel, name) in ALLOWED)
    return bad, hit


def test_every_sink_site_is_allowlisted() -> None:
    assert _scan()[0] == []


def test_the_allowlist_is_three_exact_entries_and_each_is_found() -> None:
    assert len(ALLOWED) == 3
    assert _scan()[1] == ALLOWED


def test_seeded_second_sink_call_in_the_sample_path_is_caught() -> None:
    source = (
        "def run_sample(ctx, target):\n"
        "    from decoy_engine import run_pipeline\n"
        "    return run_pipeline(ctx.cfg, ctx.sources, sink=target)\n"
    )
    assert violations(source, "src/decoy/cli/run/_sample.py") == [
        "src/decoy/cli/run/_sample.py:3: sink_call site run_sample is not allowlisted"
    ]


def test_seeded_splat_spellings_are_caught() -> None:
    for tail in (
        '**{"sink": target}',
        "**dict(sink=target)",
        '**({} if t is None else {"sink": t})',
    ):
        source = (
            "import decoy_engine as de\n"
            f"def other(c, s, target, t):\n    return de.run_pipeline(c, s, {tail})\n"
        )
        assert violations(source, "src/decoy/cli/run/_x.py"), tail


def test_seeded_copy_context_run_of_run_pipeline_is_caught() -> None:
    source = (
        "from contextvars import copy_context\n"
        "from decoy_engine import run_pipeline\n"
        "def other(cfg, sources, t):\n"
        "    return copy_context().run(run_pipeline, cfg, sources, sink=t)\n"
    )
    assert violations(source, "src/decoy/cli/run/_x.py")


def test_seeded_partial_of_run_pipeline_is_caught() -> None:
    source = (
        "import functools\n"
        "from decoy_engine import run_pipeline\n"
        "def other(target):\n"
        "    return functools.partial(run_pipeline, sink=target)\n"
    )
    assert violations(source, "src/decoy/cli/run/_x.py")


def test_a_sink_keyword_on_another_call_is_not_a_run_pipeline_call() -> None:
    source = "def f(x, s):\n    return other(x, sink=s)\n"
    assert violations(source, "src/decoy/ci/runner.py") == []


def test_run_pipeline_without_a_sink_is_fine() -> None:
    source = "from decoy_engine import run_pipeline\ndef execute_preview(c):\n    return run_pipeline(c, {})\n"
    assert violations(source, "src/decoy/cli/run/_execute.py") == []


def test_seeded_second_writer_class_is_caught() -> None:
    source = "class Other:\n    def write_batches(self, table, batches, *, schema): ...\n"
    assert violations(source, "src/decoy/cli/io/_other.py") == [
        "src/decoy/cli/io/_other.py:2: writer site Other is not allowlisted"
    ]


def test_seeded_second_policy_function_is_caught() -> None:
    source = "def sink_unused_reason(ctx):\n    return None\n"
    assert violations(source, "src/decoy/cli/run/_sample.py")


def test_seeded_sink_call_inside_the_writer_class_is_caught() -> None:
    """The writer's scope is `TargetSink`; that must not also sanction an engine call there."""
    source = (
        "from decoy_engine import run_pipeline\n"
        "class TargetSink:\n"
        "    def write_batches(self): ...\n"
        "    def go(self, c, s):\n"
        "        return run_pipeline(c, s, sink=self)\n"
    )
    assert violations(source, ENGINE_SINK) == [
        f"{ENGINE_SINK}:5: sink_call site TargetSink is not allowlisted"
    ]


def test_the_same_names_at_another_path_are_not_the_allowlisted_entries() -> None:
    source = "class TargetSink:\n    def write_batches(self): ...\n"
    assert violations(source, "src/decoy/cli/io/_copy.py")


# --- H5: cli/io never imports cli/run ----------------------------------------------------------


def _package_of(rel: Path) -> list[str]:
    parts = list(rel.with_suffix("").parts)
    return parts[:-1]  # the module's package; `__init__` is its own package


def _imported_modules(source: str, package: list[str]) -> list[tuple[int, str]]:
    found: list[tuple[int, str]] = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            found.extend((node.lineno, a.name) for a in node.names)
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                base = package[: len(package) - (node.level - 1)]
                module = ".".join([*base, *([node.module] if node.module else [])])
            else:
                module = node.module or ""
            found.append((node.lineno, module))
            found.extend((node.lineno, f"{module}.{a.name}") for a in node.names)
    return found


def _is_run(module: str) -> bool:
    return module == RUN_PACKAGE or module.startswith(f"{RUN_PACKAGE}.")


def io_run_imports(source: str, rel: Path) -> list[str]:
    """Each import in a module under `src/` that names `decoy.cli.run` or a module inside it."""
    package = _package_of(rel.relative_to("src"))
    hits = {(line, mod) for line, mod in _imported_modules(source, package) if _is_run(mod)}
    return sorted({f"{rel}:{line}: imports {RUN_PACKAGE}" for line, _mod in hits})


def test_cli_io_imports_nothing_from_cli_run() -> None:
    found = []
    for path in sorted(IO.rglob("*.py")):
        found.extend(io_run_imports(path.read_text(encoding="utf-8"), path.relative_to(ROOT)))
    assert found == []


def test_seeded_import_shapes_are_all_caught() -> None:
    rel = Path("src/decoy/cli/io/_x.py")
    shapes = [
        "import decoy.cli.run",
        "import decoy.cli.run._execute as e",
        "from decoy.cli.run import x",
        "from decoy.cli.run._context import RunContext",
        "from decoy.cli import run",
        "from ..run import x",
        "from .. import run",
        "def f():\n    from decoy.cli.run._context import RunContext",
    ]
    for shape in shapes:
        assert io_run_imports(shape + "\n", rel), shape
    nested = Path("src/decoy/cli/io/delivery/_x.py")
    assert io_run_imports("from ...run import x\n", nested)
    assert not io_run_imports("from ..run import x\n", nested)  # that is decoy.cli.io.run


def test_a_neighbour_with_a_similar_name_is_not_the_run_package() -> None:
    rel = Path("src/decoy/cli/io/_x.py")
    assert io_run_imports("from decoy.cli import runner\nimport decoy.cli.runtime\n", rel) == []


# --- TargetSink does no I/O of its own ----------------------------------------------------------


def io_violations(source: str) -> list[str]:
    tree = ast.parse(source)
    found = []
    for s in sites(tree):
        name = leaf(s.node, s.bound)
        resolved = s.name
        if name in FORBIDDEN_IO or resolved == "os.replace":
            found.append(f"{s.lineno}: names {name}")
        if name == PLACE and s.scope != PLACE_SCOPE:
            found.append(f"{s.lineno}: {PLACE} outside {PLACE_SCOPE}")
    for node in ast.walk(tree):
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            for a in node.names:
                if a.name.split(".")[-1] in FORBIDDEN_IO:
                    found.append(f"{node.lineno}: imports {a.name}")
    return sorted(set(found))


def test_the_engine_sink_does_no_io() -> None:
    source = (ROOT / ENGINE_SINK).read_text(encoding="utf-8")
    assert io_violations(source) == []
    assert any(s.scope == PLACE_SCOPE for s in sites(ast.parse(source))), "scope moved"


def test_seeded_io_shapes_are_caught() -> None:
    cases = [
        "def commit(self):\n    self._stack.enter_context(staged_local_target(p))\n",
        "def commit(self):\n    open('x', 'w')\n",
        "def commit(self, p):\n    p.write_text('x')\n",
        "import os\ndef commit(self):\n    os.replace('a', 'b')\n",
        "from decoy.cli.io._targets import write_chunked_output\n",
        "import pyarrow.parquet as pq\ndef commit(self):\n    pq.write_table(t, p)\n",
        "from contextlib import ExitStack\ndef commit(self):\n    ExitStack()\n",
        "class TargetSink:\n    def write(self, raw):\n        return self._layout.place_target(raw)\n",
    ]
    for source in cases:
        assert io_violations(source), source


def test_place_target_is_allowed_in_its_one_scope() -> None:
    source = (
        "class TargetSink:\n"
        "    def committed_table_path(self, raw):\n"
        "        return self._layout.place_target(raw)\n"
    )
    assert io_violations(source) == []


# --- the codes ----------------------------------------------------------------------------------


def returned_codes(source: str) -> list[str]:
    """What `sink_unused_reason` returns: names and literals other than `None`."""
    tree = ast.parse(source)
    fn = next(
        n
        for n in ast.walk(tree)
        if isinstance(n, ast.FunctionDef) and n.name == "sink_unused_reason"
    )
    consts = {
        t.id: n.value.value
        for n in tree.body
        if isinstance(n, ast.Assign) and isinstance(n.value, ast.Constant)
        for t in n.targets
        if isinstance(t, ast.Name)
    }
    out: list[str] = []
    for node in ast.walk(fn):
        if not (isinstance(node, ast.Return) and node.value is not None):
            continue
        v = node.value
        if isinstance(v, ast.Constant):
            if v.value is not None:
                out.append(str(v.value))
        elif isinstance(v, ast.Name):
            out.append(str(consts.get(v.id, v.id)))
        else:
            out.append(ast.unparse(v))
    return out


def test_every_returned_code_is_registered() -> None:
    from decoy.cli.run._sink_policy import SINK_UNUSED_CODES

    codes = returned_codes((ROOT / POLICY).read_text(encoding="utf-8"))
    assert codes and set(codes) <= set(SINK_UNUSED_CODES)
    assert set(codes) == set(SINK_UNUSED_CODES)


def test_seeded_unregistered_literal_is_caught() -> None:
    from decoy.cli.run._sink_policy import SINK_UNUSED_CODES

    source = 'def sink_unused_reason(ctx):\n    return "run.sink_unused.new"\n'
    assert not set(returned_codes(source)) <= set(SINK_UNUSED_CODES)


def test_every_code_but_cloud_has_a_surface_cell() -> None:
    from tests.e2e.run_stream.test_sink_surface import CODE_CELLS

    from decoy.cli.run._sink_policy import CLOUD, SINK_UNUSED_CODES

    assert set(CODE_CELLS) == set(SINK_UNUSED_CODES) - {CLOUD}


# --- G-ONE-PIPELINE: one `run_pipeline` call per run entry, no `run_mask_chunked` -----------------

RUN_DIR = "src/decoy/cli/run/"
EXECUTE = "src/decoy/cli/run/_execute.py"
# Ratchet of two exact entries, each called once. A third call, or a second call in `execute`,
# is a second execution path.
PIPELINE_CALLS = {(EXECUTE, "execute"): 1, (EXECUTE, "execute_preview"): 1}
OLD_CHUNKED = "run_mask_chunked"


def pipeline_calls(source: str) -> list[tuple[int, str]]:
    """(line, top-level function) of each call to `run_pipeline`, or `partial(run_pipeline, ...)`."""
    return [(c.lineno, _qualify(scope)) for c, scope in run_entry_calls(source)]


def pipeline_violations(source: str, rel: str) -> list[str]:
    """Each `run_pipeline` call in a `cli/run` file at `rel` beyond the two allowed entries."""
    counts = Counter(scope for _line, scope in pipeline_calls(source))
    return sorted(
        f"{rel}: {n} run_pipeline calls in {scope}, allowed {PIPELINE_CALLS.get((rel, scope), 0)}"
        for scope, n in counts.items()
        if n > PIPELINE_CALLS.get((rel, scope), 0)
    )


def old_chunked_uses(source: str) -> list[int]:
    """Lines that name the deleted engine entry: a call, a reference, an import (aliased or not),
    `de.run_mask_chunked`, or `getattr(x, "run_mask_chunked")` with a literal name."""
    lines = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.ImportFrom) and any(a.name == OLD_CHUNKED for a in node.names):
            lines.add(node.lineno)
        elif isinstance(node, ast.Name) and node.id == OLD_CHUNKED:
            lines.add(node.lineno)
        elif isinstance(node, ast.Attribute) and node.attr == OLD_CHUNKED:
            lines.add(node.lineno)
        elif (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id in {"getattr", "hasattr"}
            and len(node.args) >= 2
            and isinstance(node.args[1], ast.Constant)
            and node.args[1].value == OLD_CHUNKED
        ):
            lines.add(node.lineno)
    return sorted(lines)


def test_run_pipeline_is_called_once_per_run_entry() -> None:
    counts: Counter[tuple[str, str]] = Counter()
    bad: list[str] = []
    for rel, source in _walk_src():
        if not rel.startswith(RUN_DIR):
            continue
        bad.extend(pipeline_violations(source, rel))
        counts.update((rel, scope) for _line, scope in pipeline_calls(source))
    assert bad == []
    assert dict(counts) == PIPELINE_CALLS  # an entry that lost its call is a moved scope


def test_the_pipeline_allowlist_is_two_exact_entries() -> None:
    assert len(PIPELINE_CALLS) == 2
    assert set(PIPELINE_CALLS.values()) == {1}


def test_seeded_third_pipeline_call_is_caught() -> None:
    source = (
        "from decoy_engine import run_pipeline\n"
        "def execute(ctx):\n    return run_pipeline(ctx.a)\n"
        "def _stream(ctx):\n    return run_pipeline(ctx.a, execution_mode='stream')\n"
    )
    assert pipeline_violations(source, EXECUTE) == [
        f"{EXECUTE}: 1 run_pipeline calls in _stream, allowed 0"
    ]


def test_seeded_second_call_inside_execute_is_caught() -> None:
    source = (
        "import decoy_engine as de\n"
        "def execute(ctx):\n"
        "    if ctx.chunked:\n        return de.run_pipeline(ctx.a)\n"
        "    return de.run_pipeline(ctx.a)\n"
    )
    assert pipeline_violations(source, EXECUTE) == [
        f"{EXECUTE}: 2 run_pipeline calls in execute, allowed 1"
    ]


def test_seeded_partial_and_alias_of_run_pipeline_are_caught() -> None:
    for source in (
        "import functools\nfrom decoy_engine import run_pipeline\n"
        "def other():\n    return functools.partial(run_pipeline, x=1)\n",
        "from decoy_engine import run_pipeline as go\ndef other(c):\n    return go(c)\n",
    ):
        assert pipeline_violations(source, "src/decoy/cli/run/_x.py"), source


def test_seeded_copy_context_run_is_a_pipeline_call_and_an_inspector_is_not() -> None:
    source = (
        "from contextvars import copy_context\n"
        "from decoy_engine import run_pipeline\n"
        "def other(cfg, sources, t):\n"
        "    return copy_context().run(run_pipeline, cfg, sources, sink=t)\n"
    )
    assert pipeline_violations(source, "src/decoy/cli/run/_x.py")
    inspector = (
        "from decoy_engine import run_pipeline\n"
        "def execute(ctx):\n    return _progress.run_pipeline_kwargs(run_pipeline, ctx.p)\n"
    )
    assert pipeline_violations(inspector, EXECUTE) == []


def test_the_old_chunked_entry_is_named_nowhere_under_src() -> None:
    found = [f"{rel}:{line}" for rel, source in _walk_src() for line in old_chunked_uses(source)]
    assert found == []


def test_seeded_old_chunked_shapes_are_all_caught() -> None:
    shapes = [
        "def f(c):\n    run_mask_chunked(c, [])\n",
        "from decoy_engine import run_mask_chunked as go\n",
        "import decoy_engine as de\ndef f(c):\n    de.run_mask_chunked(c, [])\n",
        "import decoy_engine\ndef f():\n    return getattr(decoy_engine, 'run_mask_chunked')\n",
    ]
    for source in shapes:
        assert old_chunked_uses(source), source
    assert old_chunked_uses("def f(c):\n    return run_mask_chunked_other(c)\n") == []


# --- AT-S2i: every chunked read-failure case has a plain-run twin --------------------------------

READ_FAILURES = "tests/e2e/chunked_route/test_chunked_read_failures.py"
ROUTES = frozenset({"chunked", "plain"})
# The child prints one JSON row per collected case. `callspec.params` holds every parametrized
# argument and fixture parameter, so the grouping does not depend on how pytest spells the id.
_COLLECT = """
import json, sys, pytest
from _pytest.skipping import evaluate_skip_marks, evaluate_xfail_marks
rows = []
class Grab:
    def pytest_collection_modifyitems(self, items):
        for it in items:
            spec = getattr(it, "callspec", None)
            params = {k: repr(v) for k, v in (spec.params if spec else {}).items()}
            rows.append({
                "test": it.nodeid.split("[")[0],
                "params": params,
                # What pytest itself decides at setup: skip, skipif (evaluated) or xfail(run=False).
                "skipped": evaluate_skip_marks(it) is not None
                or getattr(evaluate_xfail_marks(it), "run", True) is False,
            })
code = pytest.main(
    ["--collect-only", "-q", "-p", "no:cacheprovider", "-p", "no:xdist", "-p", "no:randomly",
     "-o", "addopts=", sys.argv[1]],
    plugins=[Grab()],
)
print("ROWS" + json.dumps(rows))
sys.exit(int(code))
"""


def twin_gaps(rows: list[dict]) -> list[str]:
    """Each case group (one test, all non-route params equal) that lacks a runnable plain or
    chunked case. An empty collection is a gap: a guard over nothing guards nothing."""
    if not rows:
        return ["nothing was collected"]
    groups: dict[tuple, set[str]] = {}
    for row in rows:
        rest = tuple(sorted((k, v) for k, v in row["params"].items() if k != "route"))
        seen = groups.setdefault((row["test"], rest), set())
        route = row["params"].get("route", "").strip("'\"")
        if route in ROUTES and not row["skipped"]:
            seen.add(route)
    return sorted(
        f"{test} {dict(rest)}: missing {sorted(ROUTES - seen)}"
        for (test, rest), seen in groups.items()
        if seen != ROUTES
    )


def _collect(path: str) -> list[dict]:
    res = subprocess.run(
        [sys.executable, "-c", _COLLECT, path],
        cwd=ROOT,
        env=child_env(drop_prefixes=("PYTEST_",)),
        capture_output=True,
        text=True,
        timeout=300,
    )
    assert res.returncode == 0, "collection failed:\n" + (res.stdout + res.stderr)[-2000:]
    line = next((x for x in res.stdout.splitlines() if x.startswith("ROWS")), None)
    assert line is not None, "collector printed no rows:\n" + res.stdout[-2000:]
    return json.loads(line[len("ROWS") :])


def test_read_failure_cells_have_plain_twins() -> None:
    rows = _collect(READ_FAILURES)
    assert len(rows) >= 10, f"too few cases collected to mean anything: {len(rows)}"
    assert twin_gaps(rows) == []


def _row(test: str, route: str, flag: str, skipped: bool = False) -> dict:
    return {
        "test": test,
        "params": {"route": repr(route), "flag": repr(flag)},
        "skipped": skipped,
    }


def test_seeded_missing_plain_xz_case_is_caught() -> None:
    full = [_row("t::xz", r, f) for r in ("chunked", "plain") for f in ("--json", "--verbose")]
    assert twin_gaps(full) == []
    assert twin_gaps(
        [
            x
            for x in full
            if not (x["params"]["route"] == "'plain'" and x["params"]["flag"] == "'--verbose'")
        ]
    ) == ["t::xz {'flag': \"'--verbose'\"}: missing ['plain']"]


def test_the_collector_treats_skipif_true_and_xfail_norun_as_not_runnable(tmp_path: Path) -> None:
    """A twin that is `skipif(True)` or `xfail(run=False)` never runs, so it is not a twin."""
    mod = tmp_path / "test_twins.py"
    mod.write_text(
        "import pytest\n"
        "@pytest.fixture(params=['chunked', 'plain'])\n"
        "def route(request):\n    return request.param\n"
        "def test_ok(route):\n    pass\n"
        "@pytest.mark.parametrize('route', ['chunked', pytest.param('plain', marks=pytest.mark.skipif(True, reason='x'))])\n"
        "def test_skipif(route):\n    pass\n"
        "@pytest.mark.parametrize('route', ['chunked', pytest.param('plain', marks=pytest.mark.xfail(run=False))])\n"
        "def test_noxfail(route):\n    pass\n",
        encoding="utf-8",
    )
    rows = _collect(str(mod))
    # Node ids may carry a directory prefix (a --basetemp inside the checkout, possibly with a
    # space in it), so compare only what follows the last "::".
    assert sorted(g.rpartition("::")[2] for g in twin_gaps(rows)) == [
        "test_noxfail {}: missing ['plain']",
        "test_skipif {}: missing ['plain']",
    ]


def test_seeded_skipped_twin_empty_and_routeless_collections_are_caught() -> None:
    assert twin_gaps([_row("t::a", "chunked", "x"), _row("t::a", "plain", "x", skipped=True)])
    assert twin_gaps([]) == ["nothing was collected"]
    assert twin_gaps([{"test": "t::b", "params": {}, "skipped": False}])
