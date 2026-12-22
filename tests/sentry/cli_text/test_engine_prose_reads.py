"""Engine prose stays out of the CLI: three reads that may happen in one place each.

The engine writes a table, column or source name into the prose of some refusals and warnings.
So, across `src/decoy`:

- the `.text` of a config problem (a name bound by `for p in <refusal>.problems`) is read only in
  `problem_text`, which returns the code's fixed catalog summary;
- the items of `plan_compile.warnings` are never read, only counted with `len(...)`;
- `SafeName.identifier` is called only in `decoy/_safe_slots.py`, behind the display rule.

No baseline: the tree has zero findings.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
SRC = ROOT / "src" / "decoy"
REFUSALS = frozenset({"exc", "err", "error", "refusal", "ex", "e"})
TEXT_OWNER = "problem_text"
MINT_OWNER = "_safe_slots.py"


def _functions(tree: ast.AST) -> dict[int, str]:
    """Map each node id to the name of the innermost function that holds it."""
    owner: dict[int, str] = {}

    def walk(node: ast.AST, current: str) -> None:
        for child in ast.iter_child_nodes(node):
            name = (
                child.name
                if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef))
                else current
            )
            owner[id(child)] = name
            walk(child, name)

    walk(tree, "")
    return owner


def problem_text_reads(source: str, name: str = "<scratch>") -> list[str]:
    """A read of `.text` on a name bound by `for X in <refusal>.problems`, outside `problem_text`."""
    tree = ast.parse(source)
    owner = _functions(tree)
    found: list[str] = []
    for loop in (n for n in ast.walk(tree) if isinstance(n, (ast.For, ast.comprehension))):
        it = loop.iter
        if not (
            isinstance(it, ast.Attribute)
            and it.attr == "problems"
            and isinstance(it.value, ast.Name)
            and it.value.id in REFUSALS
            and isinstance(loop.target, ast.Name)
        ):
            continue
        scope = loop if isinstance(loop, ast.For) else tree
        for node in ast.walk(scope):
            if (
                isinstance(node, ast.Attribute)
                and node.attr == "text"
                and isinstance(node.value, ast.Name)
                and node.value.id == loop.target.id
                and owner.get(id(node), "") != TEXT_OWNER
            ):
                found.append(f"{name}:{node.lineno}: `.text` of a config problem")
    # `problem_text(problem)` itself reads `problem.text`; that one function is the owner.
    for fn in (
        n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name != TEXT_OWNER
    ):
        params = {a.arg for a in fn.args.args}
        if "problem" not in params:
            continue
        found += [
            f"{name}:{n.lineno}: `.text` of a config problem"
            for n in ast.walk(fn)
            if isinstance(n, ast.Attribute)
            and n.attr == "text"
            and isinstance(n.value, ast.Name)
            and n.value.id == "problem"
        ]
    return found


def warning_reads(source: str, name: str = "<scratch>") -> list[str]:
    """A read of `.plan_compile.warnings` that is not the argument of `len(...)`."""
    tree = ast.parse(source)
    parents = {id(c): p for p in ast.walk(tree) for c in ast.iter_child_nodes(p)}
    found: list[str] = []
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Attribute)
            and node.attr == "warnings"
            and isinstance(node.value, ast.Attribute)
            and node.value.attr == "plan_compile"
        ):
            parent = parents.get(id(node))
            counted = (
                isinstance(parent, ast.Call)
                and isinstance(parent.func, ast.Name)
                and parent.func.id == "len"
            )
            if not counted:
                found.append(f"{name}:{node.lineno}: plan_compile.warnings read beyond a count")
    return found


def mint_calls(source: str, name: str = "<scratch>") -> list[str]:
    """A call of `SafeName.identifier`."""
    return [
        f"{name}:{n.lineno}: SafeName.identifier outside _safe_slots"
        for n in ast.walk(ast.parse(source))
        if isinstance(n, ast.Call)
        and isinstance(n.func, ast.Attribute)
        and n.func.attr == "identifier"
        and isinstance(n.func.value, ast.Name)
        and n.func.value.id == "SafeName"
    ]


def forwarder_reads(source: str, name: str = "<scratch>") -> list[str]:
    """An import or call of the engine's `render_failure`, in any spelling, outside `_safe_messages`.

    `render_failure` passes on the text an engine error was raised with and its cause chain. The
    CLI decides engine text in one place, `engine_summary`, which keeps only the registry summary
    of the error's own code. An alias, a qualified call or a module import is the same read.
    """
    tree = ast.parse(source)
    found: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and any(a.name == "render_failure" for a in node.names):
            found.append(f"{name}:{node.lineno}: imports render_failure")
        elif isinstance(node, ast.Attribute) and node.attr == "render_failure":
            found.append(f"{name}:{node.lineno}: reads .render_failure")
        elif isinstance(node, ast.Name) and node.id == "render_failure":
            found.append(f"{name}:{node.lineno}: names render_failure")
    return found


def _scan(rule, skip: str | None = None) -> list[str]:  # type: ignore[no-untyped-def]
    bad: list[str] = []
    for path in sorted(SRC.rglob("*.py")):
        if skip is not None and path.name == skip:
            continue
        bad += rule(path.read_text(encoding="utf-8"), path.relative_to(SRC).as_posix())
    return bad


def test_a_config_problem_text_is_read_only_by_problem_text() -> None:
    assert _scan(problem_text_reads) == []


def test_compile_warnings_are_only_counted() -> None:
    assert _scan(warning_reads) == []


def test_only_the_slot_module_mints_a_name() -> None:
    assert _scan(mint_calls, skip=MINT_OWNER) == []


@pytest.mark.parametrize(
    "code",
    [
        "def f(exc):\n    for p in exc.problems:\n        use(p.text)\n",
        "def f(refusal):\n    return [p.text for p in refusal.problems]\n",
        "def g(problem):\n    return problem.text\n",
    ],
)
def test_each_problem_text_spelling_is_flagged(code: str) -> None:
    assert problem_text_reads(code)


def test_problem_text_itself_is_clean() -> None:
    assert problem_text_reads("def problem_text(problem):\n    return str(problem.text)\n") == []


@pytest.mark.parametrize(
    "code",
    [
        "w = list(plan.plan_compile.warnings)\n",
        "for w in plan.plan_compile.warnings:\n    use(w)\n",
        "x = plan.plan_compile.warnings[0]\n",
    ],
)
def test_each_warning_read_is_flagged(code: str) -> None:
    assert warning_reads(code)


def test_a_warning_count_is_clean() -> None:
    assert warning_reads("n = len(plan.plan_compile.warnings)\n") == []


def test_a_mint_call_is_flagged() -> None:
    assert mint_calls("x = SafeName.identifier(name)\n")
    assert mint_calls("x = other.identifier(name)\n") == []


def test_no_cli_module_reads_the_engine_forwarder() -> None:
    assert _scan(forwarder_reads) == []


@pytest.mark.parametrize(
    "code",
    [
        "from decoy_engine.safe_output import render_failure\n",
        "from decoy_engine.safe_output import render_failure as rf\n",
        "import decoy_engine.safe_output as so\nx = so.render_failure(e)\n",
        "x = decoy_engine.safe_output.render_failure(e)\n",
    ],
)
def test_each_forwarder_spelling_is_flagged(code: str) -> None:
    assert forwarder_reads(code)
