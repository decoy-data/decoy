"""Every CLI route that validates a pipeline config goes through the engine's value-free parse.

Pydantic's ``ValidationError`` renders the submitted values (``input_value=``, the union tag
echo, validator text built from the input). The engine's ``parse_pipeline_config`` turns it into
``PipelineConfigError.problems``: names and locations only. A CLI site that validates an engine
model itself, or reads ``ValidationError.errors()`` / ``str()``, puts those values into stdout,
stderr or the ``--json`` envelope.

Two layers:

* An AST walk of ``src/decoy`` flags the ways a raw ``ValidationError`` can reach output:
  ``.model_validate*`` / ``.validate_python`` on a model that comes from ``decoy_engine``, an
  import of Pydantic's ``ValidationError``, and a ``.errors()`` call. The one allowlisted site
  validates a CLI-owned model.
* A route cell per config-taking command feeds a config whose values are markers and asserts
  that no marker reaches any output while the structural names do. A Click-tree walk makes the
  cell table complete: a command added later with a config parameter must get a cell or a
  reasoned exemption.

Named limits: the AST layer sees the spellings it resolves (``from`` imports, module aliases,
an inline ``TypeAdapter(Model)``, ``Model(**raw)``, ``exc.json()`` on an except-bound name). It does
not follow a name bound by assignment (``a = TypeAdapter(Model)``; ``a.validate_python(x)``). The
route cells are what catches a spelling it does not.
"""

from __future__ import annotations

import ast
import json
import re
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from tests.command_tree import options
from tests.sentry._ratchet import load_allowlist
from typer.testing import CliRunner

from decoy.__main__ import app
from decoy.cli.exit_codes import EXIT_RUNTIME, EXIT_USAGE

ROOT = Path(__file__).resolve().parents[3]
SRC = ROOT / "src" / "decoy"

# ---------------------------------------------------------------------------------------------
# Layer 1: the AST walk.
# ---------------------------------------------------------------------------------------------

_VALIDATE_METHODS = frozenset(
    {"model_validate", "model_validate_json", "model_validate_strings", "validate_python"}
)
_ADAPTER_METHODS = frozenset({"validate_python", "validate_json", "validate_strings"})
_PYDANTIC_MODULES = frozenset({"pydantic", "pydantic_core"})


# (path relative to src/decoy, enclosing function, violation kind, occurrence, reason). Shrink-only
# baseline: tests/sentry/baselines/config-route-allow.json, keyed "path::function::kind#n" where n
# numbers the same violation in the same function by line (1, 2, ...). Each entry must still hold
# exactly that violation (checked below), so a second one in the same function is not covered.
def _route_entry(key: str, entry: dict[str, Any]) -> tuple[str, str, str, int, str]:
    file, function, rest = key.split("::")
    kind, n = rest.split("#")
    return (file, function, kind, int(n), entry["reason"])


ALLOWLIST: tuple[tuple[str, str, str, int, str], ...] = tuple(
    _route_entry(key, e) for key, e in load_allowlist("config-route-allow").items()
)


def _is_engine(module: str | None) -> bool:
    return bool(module) and (module == "decoy_engine" or module.startswith("decoy_engine."))


def _is_model(module: str | None, name: str) -> bool:
    """Whether ``module.name`` is a Pydantic model (``Model(**raw)`` validates; a plain class
    called with ``**kwargs`` does not)."""
    import importlib

    from pydantic import BaseModel

    try:
        obj = getattr(importlib.import_module(module or ""), name)
    except (ImportError, AttributeError):
        return False
    return isinstance(obj, type) and issubclass(obj, BaseModel)


class _Walk(ast.NodeVisitor):
    """Collects ``(line, enclosing function, kind)`` for each raw-ValidationError route.

    Named limit: a name bound by assignment is not followed, so ``a = TypeAdapter(Model)`` then
    ``a.validate_python(x)``, or ``m = Model`` then ``m.model_validate(x)``, is not seen here. The
    route cells below, which run each command, are what catch that spelling.
    """

    def __init__(self) -> None:
        self.engine_names: set[str] = set()
        self.engine_models: set[str] = set()  # the engine names that are Pydantic models
        self.engine_modules: set[str] = set()
        self.pydantic_modules: set[str] = set()
        self.adapter_names: set[str] = set()
        self.handler_names: set[str] = set()
        self.found: list[tuple[int, str, str]] = []
        self._stack: list[str] = []

    def _where(self) -> str:
        return self._stack[-1] if self._stack else "<module>"

    def _hit(self, node: ast.AST, kind: str) -> None:
        self.found.append((getattr(node, "lineno", 0), self._where(), kind))

    def _function(self, node: ast.AST, name: str) -> None:
        self._stack.append(name)
        self.generic_visit(node)
        self._stack.pop()

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        self._function(node, node.name)

    visit_AsyncFunctionDef = visit_FunctionDef  # type: ignore[assignment]

    def visit_ImportFrom(self, node: ast.ImportFrom) -> None:
        if node.level == 0:
            for alias in node.names:
                bound = alias.asname or alias.name
                if _is_engine(node.module):
                    self.engine_names.add(bound)
                    if _is_model(node.module, alias.name):
                        self.engine_models.add(bound)
                if node.module in _PYDANTIC_MODULES and alias.name == "ValidationError":
                    self._hit(node, "pydantic-import")
                if node.module in _PYDANTIC_MODULES and alias.name == "TypeAdapter":
                    self.adapter_names.add(bound)

    def visit_Import(self, node: ast.Import) -> None:
        for alias in node.names:
            if _is_engine(alias.name):
                self.engine_modules.add(alias.asname or alias.name.split(".")[0])
            if alias.name in _PYDANTIC_MODULES:
                self.pydantic_modules.add(alias.asname or alias.name)

    def visit_ExceptHandler(self, node: ast.ExceptHandler) -> None:
        if node.name:
            self.handler_names.add(node.name)
        self.generic_visit(node)

    @staticmethod
    def _root(expr: ast.expr) -> str | None:
        while isinstance(expr, (ast.Attribute, ast.Call, ast.Subscript)):
            expr = expr.func if isinstance(expr, ast.Call) else expr.value
        return expr.id if isinstance(expr, ast.Name) else None

    def _engine_root(self, expr: ast.expr) -> bool:
        base = self._root(expr)
        return base in self.engine_names or base in self.engine_modules

    def visit_Attribute(self, node: ast.Attribute) -> None:
        if node.attr == "ValidationError" and self._root(node) in self.pydantic_modules:
            self._hit(node, "pydantic-attr")
        self.generic_visit(node)

    def visit_Call(self, node: ast.Call) -> None:
        func = node.func
        if isinstance(func, ast.Attribute):
            if func.attr == "errors":
                self._hit(node, "errors-call")
            elif func.attr == "json" and self._root(func.value) in self.handler_names:
                self._hit(node, "json-call")
            elif func.attr in _VALIDATE_METHODS and self._engine_root(func.value):
                self._hit(node, "validate-engine")
            elif func.attr in _ADAPTER_METHODS and self._adapter_of_engine(func.value):
                self._hit(node, "adapter-validate")
        elif (
            isinstance(func, ast.Name)
            and func.id in self.engine_models
            and any(kw.arg is None for kw in node.keywords)
        ):
            self._hit(node, "engine-instantiate")
        self.generic_visit(node)

    def _adapter_of_engine(self, expr: ast.expr) -> bool:
        """``TypeAdapter(<something from decoy_engine>)`` used inline."""
        if not (isinstance(expr, ast.Call) and self._root(expr.func) in self.adapter_names):
            return False
        return any(
            self._engine_root(inner)
            for arg in expr.args
            for inner in ast.walk(arg)
            if isinstance(inner, (ast.Name, ast.Attribute))
        )


def violations(source: str) -> list[tuple[int, str, str]]:
    """The raw-ValidationError routes in one module's source, as ``(line, function, kind)``."""
    walker = _Walk()
    walker.visit(ast.parse(source))
    return sorted(walker.found)


def _walk_src() -> dict[str, list[tuple[int, str, str]]]:
    out: dict[str, list[tuple[int, str, str]]] = {}
    for path in sorted(SRC.rglob("*.py")):
        found = violations(path.read_text(encoding="utf-8"))
        if found:
            out[path.relative_to(SRC).as_posix()] = found
    return out


def _allowed() -> set[tuple[str, str, str, int]]:
    return {(path, function, kind, n) for path, function, kind, n, _ in ALLOWLIST}


def numbered(found: list[tuple[int, str, str]]) -> list[tuple[int, str, str, int]]:
    """Each violation with its occurrence number among the same (function, kind), by line."""
    seen: dict[tuple[str, str], int] = {}
    out: list[tuple[int, str, str, int]] = []
    for line, function, kind in sorted(found):
        seen[(function, kind)] = seen.get((function, kind), 0) + 1
        out.append((line, function, kind, seen[(function, kind)]))
    return out


def test_no_raw_validation_error_route_in_src() -> None:
    allowed = _allowed()
    offenders = [
        f"  {path}:{line} in {function}: {kind} (#{n})"
        for path, found in _walk_src().items()
        for line, function, kind, n in numbered(found)
        if (path, function, kind, n) not in allowed
    ]
    assert not offenders, (
        "These sites validate an engine model or read a Pydantic ValidationError themselves; "
        "call decoy_engine.parse_pipeline_config and render PipelineConfigError.problems:\n"
        + "\n".join(offenders)
    )


def test_allowlist_entries_still_hold_a_violation() -> None:
    held = {
        (path, function, kind, n)
        for path, found in _walk_src().items()
        for _, function, kind, n in numbered(found)
    }
    stale = sorted(_allowed() - held)
    assert not stale, f"allowlist entries with no violation left, remove them: {stale}"


_ENGINE = "from decoy_engine import PipelineConfig\n"
_ADAPTER = "from pydantic import TypeAdapter\n" + _ENGINE


@pytest.mark.parametrize(
    ("label", "source", "kind"),
    [
        ("from-import", _ENGINE + "PipelineConfig.model_validate(x)", "validate-engine"),
        (
            "engine submodule import",
            "from decoy_engine.config import TableConfig as T\nT.model_validate(x)",
            "validate-engine",
        ),
        (
            "module alias",
            "import decoy_engine as de\nde.PipelineConfig.model_validate(x)",
            "validate-engine",
        ),
        (
            "model_validate_json",
            _ENGINE + "PipelineConfig.model_validate_json(x)",
            "validate-engine",
        ),
        (
            "adapter validate_python",
            _ADAPTER + "TypeAdapter(PipelineConfig).validate_python(x)",
            "adapter-validate",
        ),
        (
            "adapter validate_json",
            _ADAPTER + "TypeAdapter(PipelineConfig).validate_json(x)",
            "adapter-validate",
        ),
        ("instantiate with **raw", _ENGINE + "PipelineConfig(**raw)", "engine-instantiate"),
        (
            "exception json()",
            "try:\n    pass\nexcept Exception as exc:\n    out = exc.json()",
            "json-call",
        ),
        ("pydantic import", "from pydantic import ValidationError as V", "pydantic-import"),
        (
            "pydantic_core import",
            "from pydantic_core import ValidationError",
            "pydantic-import",
        ),
        (
            "pydantic attribute",
            "import pydantic\nexcept_ = pydantic.ValidationError",
            "pydantic-attr",
        ),
        ("errors loop", "for e in exc.errors():\n    pass", "errors-call"),
    ],
)
def test_walk_sees_each_planted_bypass(label: str, source: str, kind: str) -> None:
    kinds = {k for _, _, k in violations(source)}
    assert kinds == {kind}, f"the walk saw {sorted(kinds)} for the planted {label} bypass"


def test_a_second_violation_in_one_function_gets_its_own_number() -> None:
    source = (
        "def load(x, y):\n"
        "    try:\n"
        "        pass\n"
        "    except Exception as exc:\n"
        "        a = exc.errors()\n"
        "        b = exc.errors()\n"
    )
    numbers = [(fn, kind, n) for _, fn, kind, n in numbered(violations(source))]
    assert numbers == [("load", "errors-call", 1), ("load", "errors-call", 2)]
    # The allowlist holds only #1 for ci/manifest.py::load_manifest, so a second is an offender.
    assert ("ci/manifest.py", "load_manifest", "errors-call", 2) not in _allowed()


def test_walk_names_the_enclosing_function() -> None:
    source = _ENGINE + "def f(x):\n    return PipelineConfig.model_validate(x)\n"
    assert [(fn, kind) for _, fn, kind in violations(source)] == [("f", "validate-engine")]


@pytest.mark.parametrize(
    "source",
    [
        "from decoy_engine import parse_pipeline_config\nparse_pipeline_config(x)",
        "from decoy.ci.manifest import CiManifest\nCiManifest.model_validate(x)",
        "from decoy_engine import PipelineConfigError\ntry:\n    pass\nexcept PipelineConfigError:\n    pass",
    ],
)
def test_walk_leaves_the_choke_point_alone(source: str) -> None:
    assert violations(source) == []


# ---------------------------------------------------------------------------------------------
# Layer 2: the route cells.
# ---------------------------------------------------------------------------------------------

_MARKER = "VFE_MARKER"
_FIRST_YAML = "sources.customers"  # the first problem's location, a name: it must stay visible
_EXTRA_YAML = "zz_extra_key"  # the extra key's location: shown by every renderer of the full list
_BAD_CONFIG = f"""\
version: 2
global_settings:
  seed: 1
{_EXTRA_YAML}: {_MARKER}_EXTRA
sources:
  customers:
    type: {_MARKER}_TAG
tables:
  - name: customers
    columns:
      - name: id
        strategy: {_MARKER}_STRATEGY
targets:
  customers:
    type: file
    format: csv
    path: out.csv
"""
# The `.decoy` kind. The program parses and lowers cleanly; the engine schema then refuses the two
# unknown top-level keys that `options { }` carries through. Its names and markers differ from the
# YAML run's, so a marker in the output proves which kind leaked.
_FIRST_DECOY = "zz_first_decoy"
_EXTRA_DECOY = "zz_extra_decoy"
_DECOY_PROGRAM = f"""\
decoy 1

pipeline {{
  seed 42

  mask people from csv("./input.csv", header: true) to csv("./output.csv") {{
    ssn : redact
  }}

  options {{
    {_FIRST_DECOY}: "{_MARKER}_FIRST_DECOY"
    {_EXTRA_DECOY}: "{_MARKER}_EXTRA_DECOY"
  }}
}}
"""
# A lowering error (not a schema error): `tables` has block syntax of its own, so naming it in
# `options { }` fails inside the compiler. The value carries the marker; the diagnostic may name only the key.
_LOWERING_PROGRAM = f"""\
decoy 1

pipeline {{
  seed 42

  mask people from csv("./input.csv", header: true) to csv("./output.csv") {{
    ssn : redact
  }}

  options {{
    tables: "{_MARKER}_LOWERING"
  }}
}}
"""
_WIDE_ENV = {"COLUMNS": "10000"}  # keep Rich from cutting a marker mid-string

runner = CliRunner()

# label -> argv builder over (config, source file, masked/output file).
CELLS: dict[str, Callable[[str, str, str], list[str]]] = {
    # `validate CONFIG` dispatches to the hidden default command `_gate`.
    "validate _gate": lambda c, s, o: ["validate", c],
    "validate _gate --json": lambda c, s, o: ["validate", c, "--json"],
    "validate config": lambda c, s, o: ["validate", "config", c],
    "validate config --json": lambda c, s, o: ["validate", "config", c, "--json"],
    "validate compile": lambda c, s, o: ["validate", "compile", c],
    "validate compile --json": lambda c, s, o: ["validate", "compile", c, "--json"],
    "validate preflight": lambda c, s, o: ["validate", "preflight", c],
    "validate preflight --json": lambda c, s, o: ["validate", "preflight", c, "--json"],
    "subset": lambda c, s, o: ["subset", c, "--dry-run"],
    "subset --json": lambda c, s, o: ["subset", c, "--dry-run", "--json"],
    "run": lambda c, s, o: ["run", c],
    "run --json": lambda c, s, o: ["run", c, "--json"],
    "tokenize": lambda c, s, o: ["tokenize", c, "--vault", o + ".vault"],
    "detokenize": lambda c, s, o: ["detokenize", c, o, "--vault", o + ".vault"],
    "unmask": lambda c, s, o: ["unmask", c, o],
    "report fidelity --config": lambda c, s, o: [
        "report",
        "fidelity",
        s,
        o,
        "--config",
        c,
        "--json",
    ],
    "report integrity --config": lambda c, s, o: [
        "report",
        "integrity",
        o,
        "--source",
        s,
        "--config",
        c,
        "--json",
    ],
    "report vault --config": lambda c, s, o: ["report", "vault", o, "--config", c, "--json"],
}

# Cells whose command never validates the config schema (it stops on an earlier refusal or runs
# another layer), so only "no marker in the output" holds. The reason is the value.
MARKER_ONLY: dict[str, str] = {
    "validate compile": "runs the compile layer only; schema errors come from `validate config`",
    "validate compile --json": "same",
    "unmask": "smoke only: reads strategies from the raw YAML and never runs the schema",
    "report vault --config": "smoke only: reads the seed from the raw YAML and never runs the schema",
}
# What a MARKER_ONLY cell must show for both kinds: the exit code and a text that only appears
# after the config was read and parsed. A reader that cannot open the `.decoy` file stops earlier
# with a different exit code or text.
AFTER_READ: dict[str, tuple[int, str]] = {
    "validate compile": (0, "Compile OK"),
    "validate compile --json": (0, '"status": "ok"'),
    "unmask": (1, "unmask_columns_missing"),
    "report vault --config": (1, "keyed_strategy_requires_secret"),
}
# The finding every other `--json` cell must carry in both kinds before the two lists are compared.
JSON_FINDING = "extra_forbidden"
JSON_FINDING_OVERRIDE = {"validate preflight --json": "schema.field"}
# Commands that print only the first problem rather than the full list.
FIRST_ONLY = frozenset({"subset", "subset --json", "run", "run --json", "validate config"})
# Exit codes that differ from EXIT_USAGE and did before this change (A3 changes text, not codes).
EXIT_OVERRIDE = {"report integrity --config": EXIT_RUNTIME}

_CONFIG_PARAMS = frozenset({"config", "pipeline_config"})


def _config_taking_commands() -> set[str]:
    """Space-joined paths of every command below the root with a config argument or option."""
    return {
        " ".join(o.cmd.path) for o in options() if o.cmd.path and o.param.name in _CONFIG_PARAMS
    }


def _covered(label: str) -> str:
    """The command path a cell label exercises (the label minus its flags)."""
    return " ".join(w for w in label.split() if not w.startswith("--"))


def test_every_config_taking_command_has_a_cell_or_an_exemption() -> None:
    covered = {_covered(label) for label in CELLS}
    missing = sorted(_config_taking_commands() - covered)
    assert not missing, (
        f"commands with a config parameter and no route cell: {missing}. Add a cell to CELLS."
    )


def test_marker_only_cells_exist() -> None:
    assert set(MARKER_ONLY) <= set(CELLS)


def test_cells_name_real_commands() -> None:
    real = _config_taking_commands()
    stale = sorted({_covered(label) for label in CELLS} - real)
    assert not stale, f"cells for commands that no longer take a config: {stale}"


def _files(tmp_path: Path) -> tuple[str, str]:
    src = tmp_path / "src.csv"
    src.write_text("id\n1\n", encoding="utf-8")
    out = tmp_path / "out.csv"
    out.write_text("id\n1\n", encoding="utf-8")
    return str(src), str(out)


def _invoke(label: str, cfg: Path, tmp_path: Path) -> tuple[list[str], Any, str]:
    src, out = _files(tmp_path)
    argv = CELLS[label](str(cfg), src, out)
    result = runner.invoke(app, argv, env=_WIDE_ENV, catch_exceptions=True)
    return argv, result, (result.stdout or "") + (result.stderr or "")


_CODE_SHAPE = re.compile(r"[a-z][a-z_]*(\.(?!decoy$|yaml$|yml$|csv$)[a-z_]+)+|[a-z]+_[a-z_]+")


def _finding_codes(argv: list[str], stdout: str) -> list[str] | None:
    """Every finding code in a `--json` document, in order, or `None` when `argv` has no `--json`.

    Most documents carry a `code` key per finding. The report commands put the engine's codes in
    the error text as `[code]`, and `validate preflight` names each check, so those are read too. Human output has no stable code document,
    so a run without `--json` compares exit codes only. The choice comes from the real argv, not
    from the cell label."""
    if "--json" not in argv:
        return None
    found: list[str] = []

    def walk(node: object) -> None:
        if isinstance(node, dict):
            for key, value in node.items():
                if key == "code" and isinstance(value, str) and _CODE_SHAPE.fullmatch(value):
                    found.append(value)  # `run --json` also has a `code` that holds a file name
                elif key == "name" and isinstance(value, str) and _CODE_SHAPE.fullmatch(value):
                    found.append(value)  # a preflight check name, such as `schema.field`
                else:
                    walk(value)
        elif isinstance(node, str):
            found.extend(re.findall(r"\[([a-z][a-z_.]*)\]", node))
        elif isinstance(node, list):
            for item in node:
                walk(item)

    walk(json.loads(stdout))
    return found


@pytest.mark.parametrize("label", list(CELLS))
def test_config_error_output_is_value_free(label: str, tmp_path: Path) -> None:
    cfg = tmp_path / "bad.yaml"
    cfg.write_text(_BAD_CONFIG, encoding="utf-8")
    argv, result, combined = _invoke(label, cfg, tmp_path)
    assert _MARKER not in combined, f"`decoy {' '.join(argv)}` printed a config value:\n{combined}"
    if label in MARKER_ONLY:
        return
    assert _FIRST_YAML in combined, (
        f"`decoy {' '.join(argv)}` did not name the offending key, so it may not have reached "
        f"config validation:\n{combined}"
    )
    if label not in FIRST_ONLY:
        assert _EXTRA_YAML in combined, (
            f"`decoy {' '.join(argv)}` dropped a structural name:\n{combined}"
        )
    expected = EXIT_OVERRIDE.get(label, EXIT_USAGE)
    assert result.exit_code == expected, (
        f"`decoy {' '.join(argv)}` exited {result.exit_code}, expected {expected}:\n{combined}"
    )
    assert result.exception is None or isinstance(result.exception, SystemExit)


def _decoy_and_twin(tmp_path: Path) -> tuple[Path, Path]:
    """The handwritten `.decoy` program and its YAML twin, dumped from what the loader lowered."""
    import yaml

    from decoy._config_file import load_pipeline

    program = tmp_path / "bad.decoy"
    program.write_text(_DECOY_PROGRAM, encoding="utf-8")
    twin = tmp_path / "twin.yaml"
    twin.write_text(
        yaml.safe_dump(load_pipeline(program).config, sort_keys=False), encoding="utf-8"
    )
    return program, twin


def test_decoy_program_lowers_and_fails_only_the_schema(tmp_path: Path) -> None:
    """The cell fixture is what the plan says it is: clean to lower, refused by the schema."""
    from decoy._config_file import load_pipeline

    program, _ = _decoy_and_twin(tmp_path)
    config = load_pipeline(program).config
    assert {_FIRST_DECOY, _EXTRA_DECOY} <= set(config)
    assert _MARKER in config[_FIRST_DECOY]


@pytest.mark.parametrize("label", list(CELLS))
def test_decoy_route_is_value_free_and_matches_its_yaml_twin(label: str, tmp_path: Path) -> None:
    program, twin = _decoy_and_twin(tmp_path)
    (tmp_path / "d").mkdir()
    (tmp_path / "y").mkdir()
    d_argv, d_result, d_out = _invoke(label, program, tmp_path / "d")
    y_argv, y_result, y_out = _invoke(label, twin, tmp_path / "y")
    for argv, out in ((d_argv, d_out), (y_argv, y_out)):
        assert _MARKER not in out, f"`decoy {' '.join(argv)}` printed a config value:\n{out}"
    if label in MARKER_ONLY:
        code, text = AFTER_READ[label]
        for argv, out, result in ((d_argv, d_out, d_result), (y_argv, y_out, y_result)):
            assert result.exit_code == code, (
                f"`decoy {' '.join(argv)}` exited {result.exit_code}, expected {code}:\n{out}"
            )
            assert text in out, f"`decoy {' '.join(argv)}` never showed {text!r}:\n{out}"
            if "--json" in argv:
                # The promise is in the JSON document, not only on stderr.
                document = json.dumps(json.loads(result.stdout))
                assert text in document, (
                    f"`decoy {' '.join(argv)}` stdout JSON lacks {text!r}:\n{result.stdout}"
                )
    else:
        for argv, out in ((d_argv, d_out), (y_argv, y_out)):
            assert _FIRST_DECOY in out, (
                f"`decoy {' '.join(argv)}` did not name the offending key:\n{out}"
            )
            if label not in FIRST_ONLY:
                assert _EXTRA_DECOY in out, (
                    f"`decoy {' '.join(argv)}` dropped a structural name:\n{out}"
                )
        expected = EXIT_OVERRIDE.get(label, EXIT_USAGE)
        assert d_result.exit_code == expected, (
            f"`decoy {' '.join(d_argv)}` exited {d_result.exit_code}, expected {expected}:\n{d_out}"
        )
    assert d_result.exit_code == y_result.exit_code, (
        f"{label}: .decoy exited {d_result.exit_code}, its YAML twin {y_result.exit_code}"
    )
    for result in (d_result, y_result):
        assert result.exception is None or isinstance(result.exception, SystemExit)
    d_codes = _finding_codes(d_argv, d_result.stdout)
    y_codes = _finding_codes(y_argv, y_result.stdout)
    if d_codes is not None and label not in MARKER_ONLY:
        want = JSON_FINDING_OVERRIDE.get(label, JSON_FINDING)
        assert want in d_codes, f"{label}: .decoy run lists {d_codes}"
        assert want in (y_codes or []), f"{label}: twin run lists {y_codes}"
    assert d_codes == y_codes
    if label == "validate compile --json":
        # The hash covers the parsed config, so equal hashes mean both kinds were read alike.
        assert _json_field(d_result.stdout, "pipeline_config_hash") == _json_field(
            y_result.stdout, "pipeline_config_hash"
        )


def _json_field(stdout: str, key: str) -> object:
    value = json.loads(stdout)[key]
    assert value
    return value


_LOWERING_LABELS = ["validate _gate", "validate _gate --json", "validate config", "run"]


@pytest.mark.parametrize("label", _LOWERING_LABELS)
def test_decoy_lowering_error_names_no_value_and_exits_one(label: str, tmp_path: Path) -> None:
    cfg = tmp_path / "lowering.decoy"
    cfg.write_text(_LOWERING_PROGRAM, encoding="utf-8")
    argv, result, combined = _invoke(label, cfg, tmp_path)
    assert result.exit_code == EXIT_USAGE == 1, (
        f"`decoy {' '.join(argv)}` exited {result.exit_code}:\n{combined}"
    )
    assert _MARKER not in combined, f"`decoy {' '.join(argv)}` printed a value:\n{combined}"
    assert "not written in `options`" in combined, (
        f"`decoy {' '.join(argv)}` did not report the lowering error:\n{combined}"
    )
    assert result.exception is None or isinstance(result.exception, SystemExit)


def test_api_mask_config_error_is_value_free_and_chainless(tmp_path: Path) -> None:
    """``decoy.api.mask`` (AT-A5 and AT-A8): no marker in the message or the traceback chain."""
    import traceback

    from decoy.api import ConfigValidationError, mask

    cfg = tmp_path / "bad.yaml"
    cfg.write_text(_BAD_CONFIG, encoding="utf-8")
    with pytest.raises(ConfigValidationError) as caught:
        mask(config=cfg)
    exc = caught.value
    rendered = "".join(traceback.format_exception(exc))
    assert _MARKER not in str(exc)
    assert _MARKER not in rendered
    assert _FIRST_YAML in str(exc)
    assert exc.__cause__ is None
    assert exc.__context__ is None


def test_api_mask_malformed_yaml_is_value_free_and_chainless(tmp_path: Path) -> None:
    """A YAML syntax error quotes the broken line; ``mask`` reports only line and column."""
    import traceback

    from decoy.api import ConfigValidationError, mask

    cfg = tmp_path / "bad.yaml"
    cfg.write_text(f"version: 2\napi_password: [{_MARKER}_YAML\n", encoding="utf-8")
    with pytest.raises(ConfigValidationError) as caught:
        mask(config=cfg)
    exc = caught.value
    assert "could not parse YAML" in str(exc)
    assert _MARKER not in str(exc)
    assert _MARKER not in "".join(traceback.format_exception(exc))
    assert exc.__cause__ is None
    assert exc.__context__ is None
