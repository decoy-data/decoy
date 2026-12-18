"""AT-S1: no Python traceback reaches a user, whatever a command raises.

`decoy.__main__._GuardedGroup.invoke` is the one choke point. It turns an unexpected
`Exception` into `error: internal error (<ClassName>)` with exit 3, re-raises under
`DECOY_DEBUG=1`, and lets the control-flow exceptions Click and Typer already handle
(`typer.Exit`, a bare `typer.Abort`, usage errors, EPIPE) through untouched. Ctrl-C exits 130
and end of input at a prompt exits 1, whether Click wrapped them in `Abort` or not.

The cells build a fresh `Typer(cls=_GuardedGroup)` with a callback and two commands (a
one-command app ignores `cls`), then run the real root app for the usage-error exits.
"""

from __future__ import annotations

import ast
import errno
import json
import os
import subprocess
import sys
from pathlib import Path
from unittest import mock

import pytest
import typer
from typer.testing import CliRunner

from decoy.__main__ import _PASS_THROUGH, _USAGE_ERROR, _GuardedGroup, app

CANARY = "CANARY-123"
runner = CliRunner()
# Read at import, after tests/conftest.py ran and before any cell clears it.
_DEBUG_AT_COLLECTION = os.environ.get("DECOY_DEBUG")


@pytest.fixture(autouse=True)
def _debug_cleared(monkeypatch: pytest.MonkeyPatch) -> None:
    # tests/conftest.py sets DECOY_DEBUG=1 for the whole suite; the guard's own cells need the
    # production default.
    monkeypatch.delenv("DECOY_DEBUG", raising=False)


def _guarded(exc: BaseException) -> typer.Typer:
    guarded = typer.Typer(cls=_GuardedGroup, pretty_exceptions_enable=False)

    @guarded.callback()
    def _root() -> None:
        """Root."""

    @guarded.command()
    def boom(
        values: list[str] = typer.Argument(None),
        verbose: bool = typer.Option(False, "--verbose", "-v"),
    ) -> None:
        raise exc

    @guarded.command()
    def fine() -> None:
        typer.echo("fine")

    return guarded


def _run(exc: BaseException, *args: str):
    return runner.invoke(_guarded(exc), ["boom", *args])


def test_crash_is_one_line_with_class_name_and_exit_3() -> None:
    result = _run(RuntimeError(CANARY))
    assert result.exit_code == 3
    assert "Traceback" not in result.output
    assert CANARY not in result.output
    assert "RuntimeError" in result.output
    assert "internal error" in result.output
    assert "--verbose" in result.output


def test_verbose_shows_traceback_and_row_data_note() -> None:
    result = _run(RuntimeError(CANARY), "--verbose")
    assert result.exit_code == 3
    assert "Traceback" in result.output
    assert "may contain row data" in result.output


@pytest.mark.parametrize("args", [("--", "--verbose"), ("--", "-v")])
def test_verbose_text_after_double_dash_is_not_the_flag(args: tuple[str, ...]) -> None:
    # After `--` the token is a positional value; it must not turn on traceback output.
    result = _run(RuntimeError(CANARY), *args)
    assert result.exit_code == 3
    assert "Traceback" not in result.output
    assert CANARY not in result.output
    assert "internal error" in result.output


def test_short_verbose_flag_still_shows_traceback() -> None:
    result = _run(RuntimeError(CANARY), "-v")
    assert "Traceback" in result.output


def test_decoy_debug_reraises(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DECOY_DEBUG", "1")
    result = _run(RuntimeError(CANARY))
    assert isinstance(result.exception, RuntimeError)
    assert str(result.exception) == CANARY


def test_safe_exit_carries_no_original_exception() -> None:
    group = typer.main.get_command(_guarded(RuntimeError(CANARY)))
    with pytest.raises(typer.Exit) as caught:
        with group.make_context("decoy", ["boom"]) as ctx:
            group.invoke(ctx)
    assert caught.value.exit_code == 3
    assert caught.value.__cause__ is None
    assert caught.value.__context__ is None


@pytest.mark.parametrize(
    ("exc", "code"),
    [
        (typer.Exit(4), 4),
        (typer.Abort(), 1),
        (typer.BadParameter("x"), 2),
        (SystemExit(7), 7),
    ],
    ids=["exit-4", "abort", "bad-parameter", "system-exit-7"],
)
def test_control_flow_exits_pass_through(exc: BaseException, code: int) -> None:
    result = _run(exc)
    assert result.exit_code == code
    assert "internal error" not in result.output


@pytest.mark.parametrize(
    "exc",
    [OSError(errno.ENOSPC, "x"), FileNotFoundError("gone")],
    ids=["enospc", "file-not-found"],
)
def test_non_epipe_oserror_is_a_crash_exit_3(exc: OSError) -> None:
    result = _run(exc)
    assert result.exit_code == 3
    assert "internal error" in result.output
    assert "Traceback" not in result.output


def test_broken_pipe_is_not_reported_as_internal_error() -> None:
    result = _run(BrokenPipeError(errno.EPIPE, "pipe"))
    assert result.exit_code == 1
    assert "internal error" not in result.output


def _abort_from(cause: BaseException) -> typer.Abort:
    """The `Abort` Click's prompt raises: `raise Abort() from None` inside `except cause`."""
    try:
        try:
            raise cause
        except (KeyboardInterrupt, EOFError):
            raise typer.Abort() from None
    except typer.Abort as abort:
        return abort
    raise AssertionError("unreachable")


_NO_INPUT = "no input at the prompt"


@pytest.mark.parametrize(
    "exc",
    [_abort_from(EOFError())],
    ids=["abort-from-eof"],
)
def test_eof_at_a_prompt_is_an_input_error(exc: BaseException) -> None:
    result = _run(exc)
    assert result.exit_code == 1
    assert _NO_INPUT in result.output
    assert "Aborted" not in result.output
    assert "internal error" not in result.output


def test_a_bare_eof_error_is_a_crash_not_a_prompt() -> None:
    # No prompt ran (a truncated .csv.gz can raise this): it is an internal error, exit 3.
    result = _run(EOFError())
    assert result.exit_code == 3
    assert _NO_INPUT not in result.output
    assert "internal error (EOFError)" in result.output


@pytest.mark.parametrize(
    "exc",
    [KeyboardInterrupt(), _abort_from(KeyboardInterrupt())],
    ids=["bare-ctrl-c", "abort-from-ctrl-c"],
)
def test_ctrl_c_exits_130(exc: BaseException) -> None:
    result = _run(exc)
    assert result.exit_code == 130
    assert _NO_INPUT not in result.output
    assert "internal error" not in result.output


def test_a_declined_prompt_keeps_its_abort_exit() -> None:
    # A "no" answer raises a bare Abort (no cause); it is not Ctrl-C and not end of input.
    result = _run(typer.Abort())
    assert result.exit_code == 1
    assert _NO_INPUT not in result.output


def test_prompt_exits_carry_no_original_exception() -> None:
    group = typer.main.get_command(_guarded(_abort_from(EOFError())))
    with pytest.raises(typer.Exit) as caught:
        with group.make_context("decoy", ["boom"]) as ctx:
            group.invoke(ctx)
    assert caught.value.exit_code == 1
    assert caught.value.__cause__ is None
    assert caught.value.__context__ is None


def test_real_app_usage_errors_exit_2() -> None:
    bad_flag = runner.invoke(app, ["--no-update-check", "run", "--no-such-flag"])
    assert bad_flag.exit_code == 2
    bad_cmd = runner.invoke(app, ["--no-update-check", "no-such-command"])
    assert bad_cmd.exit_code == 2
    assert "No such command" in bad_cmd.output


def test_real_app_is_guarded() -> None:
    assert isinstance(typer.main.get_command(app), _GuardedGroup)
    assert app.pretty_exceptions_enable is False
    assert typer.BadParameter.__base__ is _USAGE_ERROR


_CRASH_SCRIPT = """
import decoy.cli.info as mod

class InfoCrash(RuntimeError):
    pass

def crash():
    raise InfoCrash("boom")

mod.info = crash
from decoy.__main__ import app
app(["--no-update-check", "info"])
"""


def test_console_script_crash_is_guarded_in_a_subprocess() -> None:
    env = {k: v for k, v in os.environ.items() if k != "DECOY_DEBUG"}
    done = subprocess.run(
        [sys.executable, "-c", _CRASH_SCRIPT], capture_output=True, text=True, env=env, check=False
    )
    assert "InfoCrash" in done.stderr
    assert "Traceback" not in done.stderr
    assert done.returncode == 3


def test_conftest_enables_decoy_debug() -> None:
    assert _DEBUG_AT_COLLECTION == "1"


# Real-app cells. A command's own `setup_output` call is the injected crash: it runs after
# Click parsed the command's options, so the guard sees what the real parse produced. The
# nested cells (`scan` default, `validate` default, `report show`) sit under a sub-group, so
# the guard must record the innermost context, not just the root's.
_REAL_CELLS = {
    "direct-run": ("decoy.cli.run", ["run", "{cfg}"]),
    "scan-default": ("decoy.cli.scan", ["scan", "{src}"]),
    "validate-default": ("decoy.cli.validate", ["validate", "{cfg}"]),
    "report-show": ("decoy.cli.report._show", ["report", "show", "{ev}"]),
}


def _real_argv(template: list[str], tmp_path) -> list[str]:
    paths = {"cfg": tmp_path / "p.yaml", "src": tmp_path / "s.csv", "ev": tmp_path / "e.json"}
    for p in paths.values():
        p.write_text("a: 1\n")
    return [
        "--no-update-check",
        *(t.format(**{k: str(v) for k, v in paths.items()}) for t in template),
    ]


def _crash_in(monkeypatch: pytest.MonkeyPatch, module: str) -> None:
    import importlib

    def boom(*_a, **_k):
        raise RuntimeError(CANARY)

    monkeypatch.setattr(importlib.import_module(module), "setup_output", boom)


@pytest.mark.parametrize("cell", sorted(_REAL_CELLS))
def test_real_app_verbose_shows_traceback(cell: str, monkeypatch, tmp_path) -> None:
    module, template = _REAL_CELLS[cell]
    _crash_in(monkeypatch, module)
    result = runner.invoke(app, [*_real_argv(template, tmp_path), "--verbose"])
    assert result.exit_code == 3
    assert "Traceback" in result.output
    assert "may contain row data" in result.output


# `--verbose` text that is an option VALUE (not the flag) at each depth. `validate` has no
# value-taking option, and a group consumes a bare `--` before dispatching to its default
# command, so that cell has no honest "text, not flag" spelling and is left out.
_VERBOSE_AS_VALUE = {
    "direct-run": ["--otel-endpoint", "--verbose"],
    "scan-default": ["--output", "--verbose"],
    "report-show": ["--format", "--verbose"],
}


@pytest.mark.parametrize("cell", sorted(_VERBOSE_AS_VALUE))
def test_real_app_verbose_text_as_option_value_is_not_the_flag(
    cell: str, monkeypatch, tmp_path
) -> None:
    module, template = _REAL_CELLS[cell]
    _crash_in(monkeypatch, module)
    result = runner.invoke(app, [*_real_argv(template, tmp_path), *_VERBOSE_AS_VALUE[cell]])
    assert result.exit_code == 3
    assert "Traceback" not in result.output
    assert CANARY not in result.output
    assert "internal error (RuntimeError)" in result.output


@pytest.mark.parametrize("cell", sorted(_REAL_CELLS))
def test_real_app_crash_without_flag_is_one_line(cell: str, monkeypatch, tmp_path) -> None:
    module, template = _REAL_CELLS[cell]
    _crash_in(monkeypatch, module)
    result = runner.invoke(app, _real_argv(template, tmp_path))
    assert result.exit_code == 3
    assert "Traceback" not in result.output
    assert "internal error (RuntimeError)" in result.output


def test_real_app_verbose_state_does_not_leak_between_invocations(monkeypatch, tmp_path) -> None:
    _crash_in(monkeypatch, "decoy.cli.report._show")
    argv = _real_argv(["report", "show", "{ev}"], tmp_path)
    loud = runner.invoke(app, [*argv, "--verbose"])
    quiet = runner.invoke(app, argv)
    loud_again = runner.invoke(app, [*argv, "-v"])
    assert "Traceback" in loud.output
    assert "Traceback" not in quiet.output
    assert "Traceback" in loud_again.output


# DECOY_DEBUG: one predicate, an unknown spelling is off -------------------------------------


def test_an_unknown_debug_spelling_is_the_one_line_crash(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DECOY_DEBUG", "maybe")
    result = _run(RuntimeError(CANARY))
    assert result.exit_code == 3
    assert "Traceback" not in result.output
    assert CANARY not in result.output
    assert "internal error (RuntimeError)" in result.output


# Crash output: one owner, one stdout claim --------------------------------------------------

_SCHEMA_JSON = ["--no-update-check", "schema", "--json"]


def test_debug_crash_with_json_still_writes_one_failure_document(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("DECOY_DEBUG", "1")
    with mock.patch("decoy.cli.schema.emit_json", side_effect=ValueError(CANARY)):
        result = runner.invoke(app, _SCHEMA_JSON)
    assert isinstance(result.exception, ValueError)
    assert str(result.exception) == CANARY
    document = json.loads(result.stdout)
    assert document["status"] == "error"
    assert document["code"] == "internal_error"
    assert CANARY not in result.stdout


@pytest.mark.parametrize(
    "write_error",
    [OSError(errno.ENOSPC, "x"), BrokenPipeError(errno.EPIPE, "x")],
    ids=["enospc", "epipe"],
)
def test_a_failed_fallback_write_cannot_leak_the_original_error(write_error: OSError) -> None:
    group = typer.main.get_command(app)
    with (
        mock.patch("decoy.cli.schema.emit_json", side_effect=ValueError(CANARY)),
        mock.patch("decoy.ui.output.emit_json", side_effect=write_error),
        pytest.raises(typer.Exit) as caught,
        group.make_context("decoy", _SCHEMA_JSON) as ctx,
    ):
        group.invoke(ctx)
    assert caught.value.exit_code == 3
    assert caught.value.__cause__ is None
    assert caught.value.__context__ is None


@pytest.mark.parametrize(
    "write_error",
    [OSError(errno.ENOSPC, "x"), BrokenPipeError(errno.EPIPE, "x")],
    ids=["enospc", "epipe"],
)
def test_a_failed_fallback_write_still_prints_the_one_line(write_error: OSError) -> None:
    with (
        mock.patch("decoy.cli.schema.emit_json", side_effect=ValueError(CANARY)),
        mock.patch("decoy.ui.output.emit_json", side_effect=write_error),
    ):
        result = runner.invoke(app, _SCHEMA_JSON)
    assert result.exit_code == 3
    assert "internal error (ValueError)" in result.stderr
    assert "Traceback" not in result.stderr
    assert CANARY not in result.output


def test_a_claimed_stdout_gets_no_second_document(capsys: pytest.CaptureFixture[str]) -> None:
    from decoy.__main__ import _report_crash
    from decoy.ui.output import emit_json, reset_json_stdout, setup_output

    reset_json_stdout()
    emit_json(setup_output(json_=True, quiet=False, verbose=False), {"status": "ok"})
    try:
        raise RuntimeError(CANARY)
    except RuntimeError:
        _report_crash("RuntimeError", command="x", json_=True, verbose=False, debug=False)
    captured = capsys.readouterr()
    assert captured.out == '{"status": "ok"}\n'
    assert "internal error (RuntimeError)" in captured.err
    assert CANARY not in captured.err


# Allowlist: the only places `__main__` may print a traceback or write crash output ----------

_MAIN = Path(__file__).resolve().parents[3] / "src" / "decoy" / "__main__.py"


def _functions(tree: ast.Module) -> dict[str, ast.FunctionDef]:
    """Module functions by name and class methods as `Class.method`."""
    found: dict[str, ast.FunctionDef] = {}
    for node in tree.body:
        if isinstance(node, ast.FunctionDef):
            found[node.name] = node
        elif isinstance(node, ast.ClassDef):
            for item in node.body:
                if isinstance(item, ast.FunctionDef):
                    found[f"{node.name}.{item.name}"] = item
    return found


def _callee(call: ast.Call) -> str:
    return ast.unparse(call.func)


def _is_suppress(node: ast.With) -> bool:
    return all(
        isinstance(item.context_expr, ast.Call)
        and _callee(item.context_expr) == "contextlib.suppress"
        for item in node.items
    )


def _unsuppressed_calls(node: ast.AST) -> list[str]:
    """Callee names under `node`, skipping the body of every `contextlib.suppress` block."""
    names: list[str] = []
    for child in ast.iter_child_nodes(node):
        if isinstance(child, ast.With) and _is_suppress(child):
            continue
        if isinstance(child, ast.Call):
            names.append(_callee(child))
        names.extend(_unsuppressed_calls(child))
    return names


def test_only_the_debug_boundary_prints_a_traceback_through_the_hook() -> None:
    tree = ast.parse(_MAIN.read_text(encoding="utf-8"))
    printers = {"print_traceback", "sys.excepthook", "traceback.print_exc", "print_exception"}
    owners: dict[str, set[str]] = {}
    for name, func in _functions(tree).items():
        for node in ast.walk(func):
            if isinstance(node, ast.Call) and _callee(node) in printers:
                owners.setdefault(name, set()).add(_callee(node))
    assert owners == {"_ProcessApp.__call__": {"sys.excepthook"}}


def test_the_boundary_prints_a_traceback_only_behind_the_debug_predicate() -> None:
    func = _functions(ast.parse(_MAIN.read_text(encoding="utf-8")))["_ProcessApp.__call__"]
    guarded = [
        node
        for node in ast.walk(func)
        if isinstance(node, ast.If) and ast.unparse(node.test) == "_debug_on()"
    ]
    assert len(guarded) == 1
    inside = [
        _callee(n) for stmt in guarded[0].body for n in ast.walk(stmt) if isinstance(n, ast.Call)
    ]
    assert "sys.excepthook" in inside
    outside = [
        _callee(n) for stmt in guarded[0].orelse for n in ast.walk(stmt) if isinstance(n, ast.Call)
    ]
    assert "sys.excepthook" not in outside


def test_the_crash_owner_cannot_raise() -> None:
    func = _functions(ast.parse(_MAIN.read_text(encoding="utf-8")))["_report_crash"]
    assert not any(isinstance(n, ast.Raise) for n in ast.walk(func))
    assert set(_unsuppressed_calls(func)) <= {"json_stdout_claimed", "_crash_text"}


# Rich can raise SystemExit (a closed stderr) or fail to build a console (a bad COLUMNS), so the
# crash owner reaches stdout and stderr only through these plain writers.
_PLAIN_CRASH_CALLS = {
    "json_stdout_claimed",
    "contextlib.suppress",
    "emit_crash_document",
    "_settle",
    "emit_crash_text",
    "_crash_text",
}


def test_the_crash_owner_uses_no_rich() -> None:
    func = _functions(ast.parse(_MAIN.read_text(encoding="utf-8")))["_report_crash"]
    called = {_callee(n) for n in ast.walk(func) if isinstance(n, ast.Call)}
    assert called <= _PLAIN_CRASH_CALLS
    assert {"emit_crash_document", "emit_crash_text"} <= called
    named = {n.id for n in ast.walk(func) if isinstance(n, ast.Name)}
    assert not named & {"setup_output", "emit_error", "print_traceback", "hint", "Console"}


# --- usage errors: written by the guard, never by Click ------------------------------------------

_SRC = Path(__file__).resolve().parents[3] / "src" / "decoy"
# What Click builds from the typed tokens. A usage error's text is read through none of these.
_CLICK_TEXT = {"message", "format_message", "option_name"}


def test_usage_errors_are_not_passed_through_to_click() -> None:
    assert _USAGE_ERROR not in _PASS_THROUGH


@pytest.mark.parametrize("module", ["__main__.py", "ui/usage_text.py"])
def test_usage_text_never_reads_what_click_built_from_the_typed_tokens(module: str) -> None:
    tree = ast.parse((_SRC / module).read_text(encoding="utf-8"))
    reads = [
        n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute) and n.attr in _CLICK_TEXT
    ]
    # `str(exc)` or `str(error)` of a caught error is the same text by another name.
    printed = [
        n.args[0].id
        for n in ast.walk(tree)
        if isinstance(n, ast.Call)
        and isinstance(n.func, ast.Name)
        and n.func.id == "str"
        and n.args
        and isinstance(n.args[0], ast.Name)
        and n.args[0].id in {"exc", "exception", "error"}
    ]
    assert reads == [] and printed == []


def _functions_named(tree: ast.AST, name: str) -> list[ast.FunctionDef]:
    return [n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == name]


def test_both_make_context_hooks_and_invoke_let_the_help_request_through() -> None:
    tree = ast.parse((_SRC / "__main__.py").read_text(encoding="utf-8"))
    sites = _functions_named(tree, "make_context") + _functions_named(tree, "invoke")
    assert len(sites) == 3  # the per-command hook, the root override and the guard's invoke
    for site in sites:
        calls = {
            n.func.id
            for n in ast.walk(site)
            if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)
        }
        assert "_is_help_request" in calls, site.name


def test_a_bare_group_prints_help_not_a_usage_refusal() -> None:
    result = runner.invoke(app, ["report"])
    assert "Usage:" in result.output
    assert "cli.usage" not in result.output
