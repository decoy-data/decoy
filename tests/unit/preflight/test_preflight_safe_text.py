"""AC1d: preflight check messages are typed text; no exception text or engine prose in them.

The canary rides in the message of each exception and of each capacity estimate. Every case asserts
the exact rendered text, the status and the code, in `--json` and in the human report, so a pass
cannot come from the command failing at another step.
"""

from __future__ import annotations

import ast
import json
from collections.abc import Callable
from pathlib import Path
from typing import IO, TYPE_CHECKING, Any, NoReturn

import pandas as pd
import pytest
import yaml
from tests.csv_sources import csv_source
from typer.testing import CliRunner, Result

from decoy.__main__ import app
from decoy.cli.exit_codes import EXIT_CAPACITY, EXIT_USAGE
from decoy.cli.gate import GateFinding, GateRoute, capacity_codes
from decoy.cli.gate._layers import _run_preflight_layer
from decoy.cli.preflight import _text

if TYPE_CHECKING:
    from decoy_engine import CapacityEstimate, CapacityVerdict

CANARY = "DECOY_CANARY_F31_6K2P"
runner = CliRunner()


def _config(tmp_path: Path, source_path: str | None = None) -> Path:
    src = tmp_path / "in.csv"
    pd.DataFrame({"email": ["a@b.com", "c@d.com"]}).to_csv(src, index=False)
    source = csv_source(src)
    if source_path is not None:
        source["path"] = source_path
    cfg = {
        "version": 2,
        "global_settings": {"seed": 42},
        "sources": {"customers": source},
        "tables": [
            {
                "name": "customers",
                "columns": [
                    {
                        "name": "email",
                        "strategy": "faker",
                        "provider": "person_email",
                        "deterministic": True,
                        "namespace": "cust_ns",
                    }
                ],
            }
        ],
        "targets": {
            "customers": {"type": "file", "format": "csv", "path": str(tmp_path / "out.csv")}
        },
    }
    path = tmp_path / "pipeline.yaml"
    path.write_text(yaml.dump(cfg), encoding="utf-8")
    return path


def _both(config: Path) -> tuple[Result, Result]:
    as_json = runner.invoke(app, ["validate", "preflight", str(config), "--json"])
    human = runner.invoke(app, ["validate", "preflight", str(config)])
    return as_json, human


def _check(result: Result, name: str) -> dict[str, Any]:
    assert CANARY not in result.output
    return next(c for c in json.loads(result.output)["checks"] if c["name"] == name)


def _flat(result: Result) -> str:
    assert CANARY not in result.output
    return " ".join(result.output.split())


def _estimate(**fields: object) -> CapacityEstimate:
    from decoy_engine import CapacityEstimate, CapacityVerdict

    base: dict[str, object] = {
        "verdict": CapacityVerdict.FIT,
        "code": None,
        "needed_bytes": 8 * 1024**3,
        "available_bytes": 4 * 1024**3,
        "route": "out_of_core",
        "message": CANARY,
    }
    return CapacityEstimate(**{**base, **fields})  # type: ignore[arg-type]


def _patch_estimate(
    monkeypatch: pytest.MonkeyPatch, result: CapacityEstimate | BaseException
) -> None:
    import decoy_engine.execution as engine_execution

    def fake(*_a: object, **_k: object) -> CapacityEstimate:
        if isinstance(result, BaseException):
            raise result
        return result

    monkeypatch.setattr(engine_execution, "estimate_job_capacity", fake)


# P1: the schema validation step ---------------------------------------------------------------


def test_p1_a_pipeline_validation_error_shows_its_label(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import decoy_engine

    import decoy.cli.gate as gate

    def boom(*_a: object, **_k: object) -> NoReturn:
        raise decoy_engine.PipelineValidationError(
            CANARY, path="tables.customers", code="some_code"
        )

    monkeypatch.setattr(gate, "validated_dump", boom)
    as_json, human = _both(_config(tmp_path))
    assert as_json.exit_code == human.exit_code == EXIT_USAGE
    row = _check(as_json, "schema.validation_error")
    assert (row["message"], row["location"]) == ("PipelineValidationError", "tables.customers")
    assert "fail: PipelineValidationError" in _flat(human)


# P2, P3: source paths ---------------------------------------------------------------------------


def test_p2_a_missing_source_shows_its_path_in_the_spelling_given(tmp_path: Path) -> None:
    as_json, human = _both(_config(tmp_path, "./data//missing.csv"))
    assert as_json.exit_code == EXIT_USAGE
    row = _check(as_json, "source.customers.exists")
    assert row["message"] == "Source file not found: ./data//missing.csv"
    assert "Source file not found: ./data//missing.csv" in _flat(human)


def test_p2_a_credential_url_is_withheld(tmp_path: Path) -> None:
    as_json, _ = _both(_config(tmp_path, f"https://user:{CANARY}@host/x.csv"))
    row = _check(as_json, "source.customers.exists")
    assert row["message"] == "Source file not found: <withheld>"


def test_p3_an_unreadable_source_shows_the_path_and_the_label(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = _config(tmp_path)
    real_open = Path.open

    def guarded(self: Path, *args: object, **kwargs: object) -> IO[bytes]:
        if self.name == "in.csv":
            raise PermissionError(13, CANARY)
        return real_open(self, *args, **kwargs)  # type: ignore[call-overload, no-any-return]

    monkeypatch.setattr(Path, "open", guarded)
    as_json, human = _both(config)
    assert as_json.exit_code == EXIT_USAGE
    row = _check(as_json, "source.customers.readable")
    assert row["message"] == f"Source file not readable: {tmp_path / 'in.csv'}: PermissionError"
    assert "PermissionError" in _flat(human)


# P4: the capacity errors ---------------------------------------------------------------------


def test_p4_a_capacity_refusal_shows_the_catalog_text(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from decoy_engine import ExecutionError

    code = sorted(capacity_codes())[0]
    _patch_estimate(monkeypatch, ExecutionError(code=code, message=CANARY))
    as_json, human = _both(_config(tmp_path))
    assert as_json.exit_code == human.exit_code == EXIT_CAPACITY
    row = _check(as_json, "capacity.out_of_core_fk")
    assert row["status"] == "fail" and row["code"] == code
    assert row["message"].startswith("INSUFFICIENT -- ")
    assert "INSUFFICIENT -- " in _flat(human)


def test_p4_a_declared_column_error_shows_no_message(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from decoy_engine import PipelineValidationError

    _patch_estimate(
        monkeypatch,
        PipelineValidationError(
            CANARY, path="sources.customers.columns", code="source_file.column_missing"
        ),
    )
    as_json, human = _both(_config(tmp_path))
    assert as_json.exit_code == EXIT_USAGE
    row = _check(as_json, "source.declared_columns")
    assert row["code"] == "source_file.column_missing"
    assert row["message"] == "PipelineValidationError"
    assert row["location"] == "sources.customers.columns"
    assert "(sources.customers.columns)" in _flat(human)


def test_p4_an_unparsed_source_shows_the_cause_label(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from decoy_engine import ExecutionError

    exc = ExecutionError(code="capacity_source_unprofilable", message=CANARY)
    exc.__cause__ = OSError(CANARY)
    _patch_estimate(monkeypatch, exc)
    as_json, _ = _both(_config(tmp_path))
    row = _check(as_json, "capacity.source_unreadable")
    assert row["message"] == "Cannot estimate capacity -- source not parsed (OSError)"


# P6: the estimate's own message never shows ----------------------------------------------------

GIB = 1024**3
ADVICE = "Recommends ~8.0 GB (budget ~4.0 GB); the job is not refused, this is a recommendation."


def _verdict(name: str) -> CapacityVerdict:
    from decoy_engine import CapacityVerdict

    return getattr(CapacityVerdict, name)


@pytest.mark.parametrize(
    ("fields", "status", "message"),
    [
        (
            {"warned": True, "floor_bytes": 3 * GIB, "cap_bytes": 4 * GIB},
            "warn",
            "ADVISORY -- The predicted relation-build floor is ~3.0 GB, near the build cap of "
            f"~4.0 GB. {ADVICE}",
        ),
        (
            {"warned": True, "floor_bytes": 5 * GIB, "cap_bytes": 4 * GIB},
            "warn",
            "ADVISORY -- The predicted relation-build floor is ~5.0 GB, above the build cap of "
            f"~4.0 GB. {ADVICE}",
        ),
        (
            {
                "verdict": _verdict("UNKNOWN"),
                "warned": True,
                "floor_bytes": 5 * GIB,
                "cap_bytes": 4 * GIB,
            },
            "warn",
            "ADVISORY (route unconfirmed) -- The predicted relation-build floor is ~5.0 GB, "
            f"above the build cap of ~4.0 GB. {ADVICE}",
        ),
        (
            {"verdict": _verdict("UNKNOWN")},
            "pass",
            "not checked -- Capacity could not be determined for this job.",
        ),
        (
            {"verdict": _verdict("NOT_APPLICABLE")},
            "pass",
            "not applicable -- The job does not use the out-of-core route.",
        ),
        (
            {
                "verdict": _verdict("INSUFFICIENT"),
                "code": "generation_budget_exceeded",
                "binding_table": "orders",
            },
            "fail",
            "INSUFFICIENT -- Generation budget exceeded. Table orders needs ~8.0 GB, budget "
            "~4.0 GB. Lower the table's row_count or use a host with more memory.",
        ),
    ],
    ids=["near", "above", "unknown-warned", "unknown", "not-applicable", "generation"],
)
def test_p6_each_verdict_shows_cli_text_not_the_estimate_message(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    fields: dict[str, Any],
    status: str,
    message: str,
) -> None:
    _patch_estimate(monkeypatch, _estimate(**fields))
    as_json, human = _both(_config(tmp_path))
    row = _check(as_json, "capacity.out_of_core_fk")
    assert (row["status"], row["message"]) == (status, message)
    assert message in _flat(human)
    assert json.loads(as_json.output)["capacity"]["message"] == message


# P7: the typed size is the size format_gib gave ------------------------------------------------


@pytest.mark.parametrize(
    "byte_count",
    [
        1,
        1024**2,
        GIB // 2,
        GIB - 1,
        GIB,
        GIB + GIB // 20,
        GIB + GIB // 20 - 1,
        10 * GIB - 1,
        123 * GIB,
    ],
)
def test_p7_gib_matches_the_old_formatter(byte_count: int) -> None:
    assert str(_text.gib(byte_count)) == f"~{byte_count / GIB:.1f} GB"


def test_p7_no_size_reads_as_unknown() -> None:
    assert str(_text.gib(None)) == str(_text.gib(0)) == "an unknown amount"


# P5: rewrites after construction are typed ---------------------------------------------------------


def _layer(
    tmp_path: Path,
    route: GateRoute,
    compile_errors: frozenset[tuple[str, str | None]] = frozenset(),
) -> list[GateFinding]:
    config = _config(tmp_path)
    raw = yaml.safe_load(config.read_text(encoding="utf-8"))
    return _run_preflight_layer(raw, config, route, compile_errors)[0]


def test_p5_the_chunked_downgrade_is_typed_text(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from decoy_engine.safe_output import SafeText

    _patch_estimate(
        monkeypatch,
        _estimate(verdict=_verdict("INSUFFICIENT"), code="generation_budget_exceeded"),
    )
    findings = [
        f for f in _layer(tmp_path, GateRoute.CHUNKED) if f.code == "generation_budget_exceeded"
    ]
    assert [type(f.message) for f in findings] == [SafeText]
    assert findings[0].severity == "warning"
    assert findings[0].text.startswith("ADVISORY (--chunked never takes")
    assert CANARY not in findings[0].text


def test_p5_the_duplicate_compile_error_note_is_typed_text(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from decoy_engine import PlanCompileError
    from decoy_engine.safe_output import SafeText

    _patch_estimate(
        monkeypatch, PlanCompileError("orphan_fk_policy_missing", "tables.customers", CANARY)
    )
    findings = _layer(
        tmp_path, GateRoute.PLAIN, frozenset({("orphan_fk_policy_missing", "tables.customers")})
    )
    notes = [f for f in findings if f.text.startswith("Capacity not checked")]
    assert [type(f.message) for f in notes] == [SafeText]


# P8: a layout or config refusal still produces its check -----------------------------------------


def test_p8_an_unreadable_config_still_fails_with_its_text(tmp_path: Path) -> None:
    config = tmp_path / "pipeline.yaml"
    config.write_text("a: [unclosed", encoding="utf-8")
    as_json, _ = _both(config)
    assert as_json.exit_code == EXIT_USAGE
    doc = json.loads(as_json.output)
    assert doc["status"] == "fail"
    [row] = doc["checks"]
    assert row["message"] != "Operation failed."  # a legacy string still passes the check


# P9: no call site builds a message from a string -------------------------------------------------

SRC = Path(__file__).resolve().parents[3] / "src" / "decoy" / "cli"
# The two producers typed later: `config_refusal` text (AC1f2) and the project layout
# failures (AC1f1). `message=str(message)` and `message=message` read their results.
CALLERS = [SRC / "preflight" / n for n in ("__init__.py", "_checks.py", "_capacity.py")] + [
    SRC / "gate" / "_layers.py"
]


def _literal_message(node: ast.expr, strings: set[str]) -> bool:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return True
    if isinstance(node, ast.JoinedStr):
        return True
    return isinstance(node, ast.Name) and node.id in strings


def untyped_message_calls(source: str) -> list[int]:
    """Line of each `add_pass/add_warn/add_fail` whose message is a literal or an f-string."""
    tree = ast.parse(source)
    found: list[int] = []
    for func in ast.walk(tree):
        if not isinstance(func, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        strings = {
            t.id
            for n in ast.walk(func)
            if isinstance(n, ast.Assign) and _literal_message(n.value, set())
            for t in n.targets
            if isinstance(t, ast.Name)
        }
        for node in ast.walk(func):
            if not (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and node.func.attr in {"add_pass", "add_warn", "add_fail"}
            ):
                continue
            arg = next((k.value for k in node.keywords if k.arg == "message"), None)
            if arg is None and len(node.args) > 1:
                arg = node.args[1]
            if arg is not None and _literal_message(arg, strings):
                found.append(node.lineno)
    return sorted(set(found))


def test_p9_every_check_message_comes_from_a_builder() -> None:
    bad = {p.name: untyped_message_calls(p.read_text(encoding="utf-8")) for p in CALLERS}
    assert {k: v for k, v in bad.items() if v} == {}


@pytest.mark.parametrize(
    "line",
    [
        'acc.add_fail(name="n", message="plain")',
        'acc.add_warn(name="n", message=f"x {y}")',
        'acc.add_pass("n", "plain")',
        'msg = f"x"\nacc.add_warn("n", msg)',
    ],
)
def test_p9_the_scan_sees_each_spelling(line: str) -> None:
    assert untyped_message_calls("def f(acc, y):\n    " + line.replace("\n", "\n    "))


def _is_shown_call(node: ast.AST) -> bool:
    return isinstance(node, ast.Call) and (
        (isinstance(node.func, ast.Name) and node.func.id == "shown")
        or (isinstance(node.func, ast.Attribute) and node.func.attr == "shown")
    )


def _fstring_is_shown(node: ast.JoinedStr, safe: set[str]) -> bool:
    for part in node.values:
        if not isinstance(part, ast.FormattedValue):
            continue
        value = part.value
        if _is_shown_call(value) or (isinstance(value, ast.Name) and value.id in safe):
            continue
        return False
    return True


def _is_add_call(node: ast.AST) -> bool:
    return (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr in {"add_pass", "add_warn", "add_fail"}
    )


def _name_and_location_args(call: ast.Call) -> list[ast.expr]:
    """The `name` (first) and `location` (third) arguments of an `add_*` call, as written."""
    args: list[ast.expr] = []
    for index, key in ((0, "name"), (2, "location")):
        arg = next((k.value for k in call.keywords if k.arg == key), None)
        if arg is None and len(call.args) > index:
            arg = call.args[index]
        if arg is not None:
            args.append(arg)
    return args


def _assigned(func: ast.AST, accept: Callable[[ast.expr], bool]) -> dict[str, ast.expr]:
    return {
        t.id: n.value
        for n in ast.walk(func)
        if isinstance(n, ast.Assign) and accept(n.value)
        for t in n.targets
        if isinstance(t, ast.Name)
    }


def unshown_name_calls(source: str) -> list[int]:
    """Line of each `add_*` call whose `name` or `location` interpolates a value that did not
    pass through `shown(...)` (the name slot rule). A source or target key can be a URL."""
    found: set[int] = set()
    for func in ast.walk(ast.parse(source)):
        if not isinstance(func, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        safe = set(_assigned(func, _is_shown_call))
        fstrings = _assigned(func, lambda v: isinstance(v, ast.JoinedStr))
        placed = {
            k: _fstring_is_shown(v, safe)
            for k, v in fstrings.items()
            if isinstance(v, ast.JoinedStr)
        }
        for call in (n for n in ast.walk(func) if isinstance(n, ast.Call) and _is_add_call(n)):
            for arg in _name_and_location_args(call):
                if (isinstance(arg, ast.JoinedStr) and not _fstring_is_shown(arg, safe)) or (
                    isinstance(arg, ast.Name) and placed.get(arg.id) is False
                ):
                    found.add(call.lineno)
    return sorted(found)


def test_p9_every_dynamic_name_and_location_passes_through_shown() -> None:
    bad = {p.name: unshown_name_calls(p.read_text(encoding="utf-8")) for p in CALLERS}
    assert {k: v for k, v in bad.items() if v} == {}


@pytest.mark.parametrize(
    "code",
    [
        'acc.add_fail(name=f"source.{key}.x", message=m)',
        'acc.add_warn("n", m, f"sources.{key}")',
        'loc = f"targets.{key}.path"\nacc.add_warn("n", m, loc)',
    ],
)
def test_p9_the_name_scan_sees_each_spelling(code: str) -> None:
    assert unshown_name_calls("def f(acc, key, m):\n    " + code.replace("\n", "\n    "))


def test_p9_the_name_scan_accepts_a_shown_value() -> None:
    src = (
        "def f(acc, key, m):\n    t = shown(key)\n"
        '    acc.add_fail(name=f"source.{t}.x", message=m, location=f"sources.{shown(key)}")\n'
    )
    assert unshown_name_calls(src) == []
