"""Error context keys and owned words come from literals and registries, never the command line.

`error_context(...)` takes its keys as keyword names, so a key is a source literal. A `**spread`
would let a dynamic mapping supply keys, so none is allowed in a call. `operands.owned(x)` marks a
word a registry returned; passing a function's own parameter would let the caller choose the word,
so a bare parameter name is refused there.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest
from tests.sentry.run.test_one_result_builder import _bound_names, _references

SRC = Path(__file__).resolve().parents[4] / "src" / "decoy"


def spread_calls(source: str, name: str = "<scratch>") -> list[str]:
    """A call of `error_context` with a `**` spread."""
    found: list[str] = []
    for node in ast.walk(ast.parse(source)):
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id == "error_context"
            and any(kw.arg is None for kw in node.keywords)
        ):
            found.append(f"{name}:{node.lineno}: error_context call with a ** spread")
    return found


def owned_parameter_calls(source: str, name: str = "<scratch>") -> list[str]:
    """A call of `owned(...)` whose argument is a bare parameter of the enclosing function."""
    found: list[str] = []
    for fn in (n for n in ast.walk(ast.parse(source)) if isinstance(n, ast.FunctionDef)):
        params = {a.arg for a in (*fn.args.args, *fn.args.kwonlyargs)}
        for node in ast.walk(fn):
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, (ast.Name, ast.Attribute))
                and getattr(node.func, "id", getattr(node.func, "attr", "")) == "owned"
                and node.args
                and isinstance(node.args[0], ast.Name)
                and node.args[0].id in params
            ):
                found.append(f"{name}:{node.lineno}: owned() of a parameter")
    return found


def _scan(rule) -> list[str]:  # type: ignore[no-untyped-def]
    bad: list[str] = []
    for path in sorted(SRC.rglob("*.py")):
        bad += rule(path.read_text(encoding="utf-8"), path.relative_to(SRC).as_posix())
    return bad


def test_no_error_context_call_spreads_a_mapping() -> None:
    assert _scan(spread_calls) == []


def test_owned_never_wraps_a_function_parameter() -> None:
    assert _scan(owned_parameter_calls) == []


@pytest.mark.parametrize(
    "code",
    ["x = error_context(a=1, **other)\n", "x = error_context(**{'k': 1})\n"],
)
def test_each_spread_spelling_is_flagged(code: str) -> None:
    assert spread_calls(code)


def test_a_spread_free_call_is_clean() -> None:
    assert spread_calls("x = error_context(a=1, b=token_text('c'))\n") == []


def test_owned_of_a_parameter_is_flagged() -> None:
    assert owned_parameter_calls("def f(name):\n    return operands.owned(name)\n")
    assert owned_parameter_calls("def f(name):\n    return owned(name)\n")
    assert owned_parameter_calls("def f(xs):\n    return [owned(x) for x in xs]\n") == []


# -- locations: the lookup of a failed run's files carries no operand text ----------------------

_LOCATION_OWNER = "operands/_location.py"
_REPORT_OWNER = "cli/io/_integrity_report.py"
# Every spelling that turns a destination into text: the path rules and the file-name helper.
_PATH_HELPERS = ("path_slot", "path_text", "shown_path", "file_name_text", "resolve")
# The writer and the one failed-write text it uses (`write_failed_text`).
_FAILED_WRITE_FUNCTIONS = ("_write", "write_failed_text")
_MINTS = ("verified_payload", "verified_result")
# Exact owners of each mint, by qualified identity: module and function.
_MINT_OWNERS = {
    "verified_payload": ("cli/run/_result.py", "_build"),
    "verified_result": ("cli/run/_result.py", "error_members"),
}


def _function_of(tree: ast.Module) -> dict[int, str]:
    """The name of the innermost function around each node (by `id`); module level is `""`."""
    owner: dict[int, str] = {}

    def walk(node: ast.AST, name: str) -> None:
        for child in ast.iter_child_nodes(node):
            inner = child.name if isinstance(child, ast.FunctionDef) else name
            owner[id(child)] = inner
            walk(child, inner)

    walk(tree, "")
    return owner


def location_constructions(source: str, name: str = "<scratch>") -> list[str]:
    """A `PublicLocation(...)` call outside its own module: only its factories may mint one.

    Alias-aware: `from m import PublicLocation as P` then `P(...)` is the same call."""
    if name == _LOCATION_OWNER:
        return []
    tree = ast.parse(source)
    bound = _bound_names(tree, ("PublicLocation",))
    return [
        f"{name}:{node.lineno}: PublicLocation built outside its factories"
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and (
            (
                isinstance(node.func, ast.Name)
                and bound.get(node.func.id, node.func.id) == "PublicLocation"
            )
            or (isinstance(node.func, ast.Attribute) and node.func.attr == "PublicLocation")
        )
    ]


def _is_owned_part(value: ast.AST) -> bool:
    return isinstance(value, ast.Call) and getattr(value.func, "id", "") in (
        "_owned_part",
        "_index_part",
        "_scope_parts",
    )


def _checks_root(fn: ast.FunctionDef) -> bool:
    """Whether `fn` refuses a `root` outside the closed target roots before it builds anything:
    `if root not in _TARGET_ROOTS: raise ...`."""
    return any(
        isinstance(node, ast.If)
        and ast.unparse(node.test) == "root not in _TARGET_ROOTS"
        and any(isinstance(inner, ast.Raise) for inner in node.body)
        for node in ast.walk(fn)
    )


def factory_parts(source: str, name: str = "<scratch>") -> list[str]:
    """A part of a location that is neither a string literal, `_owned_part(...)`,
    `_index_part(...)`, the scope's own parts nor a `root` the factory checked.

    A factory that passes a config stem or a path through as a fixed part would put an operand
    in the lookup. `root` is a closed word only in a function that refuses a root outside
    `_TARGET_ROOTS`; any other name (`kind`, `parts`, an unchecked `root`) is an unowned part. The
    scan covers every dict a factory builds, whether it is the argument or a local that is
    filled in later (`parts |= ...`, `parts["k"] = ...`)."""
    found: list[str] = []
    # The module-level factories only: a class's own methods hold the lookup, they do not build it.
    factories = [n for n in ast.parse(source).body if isinstance(n, ast.FunctionDef)]
    for fn in factories:
        checked = _checks_root(fn)
        for node in ast.walk(fn):
            values: list[ast.AST] = []
            if isinstance(node, ast.Dict):
                values = [v for k, v in zip(node.keys, node.values, strict=True) if k is not None]
                if any(k is None for k in node.keys):
                    found.append(f"{name}:{node.lineno}: a location part spread from a mapping")
            elif isinstance(node, ast.AugAssign):
                values = [node.value]
            elif isinstance(node, ast.Assign) and any(
                isinstance(t, ast.Subscript) for t in node.targets
            ):
                values = [node.value]
            for value in values:
                literal = isinstance(value, ast.Constant) and isinstance(value.value, str)
                closed_root = checked and isinstance(value, ast.Name) and value.id == "root"
                if not (literal or _is_owned_part(value) or closed_root):
                    found.append(
                        f"{name}:{getattr(value, 'lineno', 0)}: a location part that is not owned"
                    )
    return found


def _functions(tree: ast.Module, names: tuple[str, ...]) -> list[ast.FunctionDef]:
    return [n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name in names]


def failed_write_path_helpers(source: str, name: str = "<scratch>") -> list[str]:
    """Anything that turns a destination into text inside the failed-write functions.

    Counts every reference to a path helper (alias, attribute or string spelling), an f-string,
    a `.format` call, a `%` format and the destination's own `.path`. `_write` may return only
    `None` or `write_failed_text(destination.location, reason)`: the one failed-write text."""
    tree = ast.parse(source)
    found: list[str] = []
    for fn in _functions(tree, _FAILED_WRITE_FUNCTIONS):
        for _symbol, node in _references(tree, _PATH_HELPERS, scope=fn):
            found.append(f"{name}:{getattr(node, 'lineno', 0)}: a path in the failed-write text")
        for node in ast.walk(fn):
            text = (
                isinstance(node, ast.JoinedStr)
                or (isinstance(node, ast.Attribute) and node.attr == "format")
                or (isinstance(node, ast.BinOp) and isinstance(node.op, ast.Mod))
                or (
                    fn.name == "write_failed_text"
                    and isinstance(node, ast.Attribute)
                    and node.attr == "path"
                )
            )
            if text:
                found.append(f"{name}:{node.lineno}: text built from a destination")
        if fn.name == "_write":
            for node in ast.walk(fn):
                if isinstance(node, ast.Return) and not _allowed_write_return(node):
                    found.append(f"{name}:{node.lineno}: _write returns other than the one text")
    return found


def _allowed_write_return(node: ast.Return) -> bool:
    value = node.value
    if value is None or (isinstance(value, ast.Constant) and value.value is None):
        return True
    return (
        isinstance(value, ast.Call)
        and getattr(value.func, "id", "") == "write_failed_text"
        and len(value.args) == 2
        and ast.unparse(value.args[0]) == "destination.location"
        and ast.unparse(value.args[1]) == "reason"
    )


def report_factory_arguments(source: str, name: str = "<scratch>") -> list[str]:
    """In `report_file`, the only source-owned word is the target table the config declared.

    The config stem is an operand, so `owned(config_path.stem)` there would turn it into a fixed
    part of the lookup; a word is owned only when it is the `table` key read from the targets."""
    found: list[str] = []
    for fn in _functions(ast.parse(source), ("report_file",)):
        for node in ast.walk(fn):
            if (
                isinstance(node, ast.Call)
                and getattr(node.func, "id", getattr(node.func, "attr", "")) == "owned"
                and ast.unparse(node.args[0]) != "table"
            ):
                found.append(f"{name}:{node.lineno}: owned() of something other than the table key")
    return found


def mint_calls(source: str, name: str = "<scratch>") -> list[str]:
    """A reference to a result mint outside the one function that owns it.

    `verified_payload` belongs to `_build` and `verified_result` to `error_members`, both in the
    run-result builder; no module is exempt. Alias-aware, so `import ... as vp` is seen."""
    tree = ast.parse(source)
    where = _function_of(tree)
    found: list[str] = []
    for symbol, node in _references(tree, _MINTS):
        module, function = _MINT_OWNERS[symbol]
        if name == module and where.get(id(node)) == function:
            continue
        found.append(f"{name}:{getattr(node, 'lineno', 0)}: {symbol} used outside its owner")
    return found


def test_only_the_factories_build_a_location() -> None:
    assert _scan(location_constructions) == []
    assert location_constructions("PublicLocation('k', {})", "cli/run/x.py")
    assert location_constructions(
        "from decoy.operands import PublicLocation as P\nx = P('k', {})\n", "cli/run/x.py"
    )


def test_every_location_part_is_a_literal_or_an_owned_word() -> None:
    owner = (SRC / _LOCATION_OWNER).read_text(encoding="utf-8")
    assert factory_parts(owner, _LOCATION_OWNER) == []
    seeded = "def report(stem):\n    return PublicLocation('r', {'stem': stem}, _KEY)\n"
    assert factory_parts(seeded)
    filled = "def report(table, stem):\n    parts = {'table': _owned_part(table)}\n    parts['stem'] = stem\n"
    assert factory_parts(filled)
    # An unchecked parameter named `parts` or `kind` is not the checked construction.
    assert factory_parts("def r(parts):\n    return PublicLocation('r', {'x': parts}, _KEY)\n")
    assert factory_parts("def r(kind):\n    return PublicLocation('r', {'x': kind}, _KEY)\n")
    # `root` is a closed word only after the factory checked it against the target roots.
    assert factory_parts("def r(root):\n    return PublicLocation('r', {'root': root}, _KEY)\n")
    checked = (
        "def r(root):\n    if root not in _TARGET_ROOTS:\n        raise ValueError('x')\n"
        "    return PublicLocation('r', {'root': root}, _KEY)\n"
    )
    assert factory_parts(checked) == []
    assert (
        factory_parts(
            "def r(table):\n    parts = {'t': _owned_part(table)}\n    parts |= _scope_parts(s)\n"
        )
        == []
    )


# -- run output routes: one restricted entry, never the plain projection -----------------------

# The modules that project a published output for a run's terminal document.
_RUN_OUTPUT_MODULES = (
    "cli/run/_render.py",
    "cli/run/_outputs.py",
    "cli/run/_result.py",
    "cli/run/_deliver.py",
)


def run_plain_projection(source: str, name: str = "<scratch>") -> list[str]:
    """A run output route that selects the plain (raw) field of a classified record.

    `plain_record` returns the original table string, so a restricted route that calls it
    shows a name the typed entry withheld. Alias-aware."""
    if name not in _RUN_OUTPUT_MODULES:
        return []
    tree = ast.parse(source)
    return [
        f"{name}:{getattr(node, 'lineno', 0)}: a run output route reads the plain projection"
        for _symbol, node in _references(tree, ("plain_record",))
    ]


def test_no_run_output_route_reads_the_plain_projection() -> None:
    assert _scan(run_plain_projection) == []
    completion = "from decoy.ui.output import plain_record\ndef f(e):\n    return plain_record(e)\n"
    assert run_plain_projection(completion, "cli/run/_render.py")
    aliased = "from decoy.ui.output import plain_record as p\ndef f(e):\n    return p(e)\n"
    assert run_plain_projection(aliased, "cli/run/_outputs.py")
    assert run_plain_projection(completion, "cli/run/_pre_scan.py") == []


def test_the_failed_report_write_names_no_path() -> None:
    real = (SRC / _REPORT_OWNER).read_text(encoding="utf-8")
    assert failed_write_path_helpers(real, _REPORT_OWNER) == []
    seeded = "def _write(path):\n    return template(paths={'path': path_slot(path)})\n"
    assert failed_write_path_helpers(seeded)
    aliased = (
        "from decoy._safe_messages import path_slot as slot\n"
        "def write_failed_text(location, reason):\n    return t(paths={'p': slot(location)})\n"
    )
    assert failed_write_path_helpers(aliased)
    direct = "def _write(destination, report):\n    return f'could not write {destination.path}'\n"
    assert failed_write_path_helpers(direct)
    formatted = (
        "def write_failed_text(location, reason):\n    return 'x {}'.format(location.path)\n"
    )
    assert failed_write_path_helpers(formatted)


def test_the_failed_write_text_is_scanned_too() -> None:
    real = (SRC / _REPORT_OWNER).read_text(encoding="utf-8")
    assert "def write_failed_text" in real
    seeded = "def write_failed_text(path):\n    return template(paths={'path': path_slot(path)})\n"
    assert failed_write_path_helpers(seeded)


def test_the_report_factory_takes_only_the_declared_table_as_an_owned_word() -> None:
    real = (SRC / _REPORT_OWNER).read_text(encoding="utf-8")
    assert report_factory_arguments(real, _REPORT_OWNER) == []
    seeded = "def report_file(given, config_path):\n    return operands.owned(config_path.stem)\n"
    assert report_factory_arguments(seeded)


def test_only_the_run_result_builder_mints_a_result() -> None:
    assert _scan(mint_calls) == []
    assert mint_calls("verified_payload(doc, {})", "cli/run/_errors.py")
    assert mint_calls("output.verified_result(p, s)", "cli/run/_render.py")
    aliased = "from decoy.ui.output import verified_payload as vp\ndef f():\n    return vp(d, {})\n"
    assert mint_calls(aliased, "cli/run/_errors.py")
    # The owner module is not exempt: only the named function is.
    other = "def other():\n    return verified_payload(d, {})\n"
    assert mint_calls(other, "cli/run/_result.py")
    assert (
        mint_calls("def _build():\n    return verified_payload(d, {})\n", "cli/run/_result.py")
        == []
    )
    assert mint_calls("def f():\n    return verified_payload(d, {})\n", "ui/output.py")
