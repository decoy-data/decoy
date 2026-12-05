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

Covered shapes are the ones a person writes by habit. `eval`, `importlib.import_module` with a
computed name and a `**kwargs` variable built elsewhere are deliberate evasion (V2-LOG).
"""

from __future__ import annotations

import ast
from collections.abc import Iterator
from pathlib import Path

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


def sink_calls(source: str) -> list[tuple[int, str]]:
    """(line, scope) of each call that hands `sink` to `run_pipeline`, directly or by `partial`."""
    found = []
    seen = sites(ast.parse(source))
    runs = {id(s.node) for s in seen if leaf(s.node, s.bound) == RUN_ENTRY}
    for s in seen:
        node = s.node
        if not isinstance(node, ast.Call) or not _passes_sink(node):
            continue
        direct = id(node) in runs
        wrapped = any(id(a) in runs for a in node.args)  # functools.partial(run_pipeline, ...)
        if direct or wrapped:
            found.append((node.lineno, s.scope))
    return found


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
