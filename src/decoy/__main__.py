"""Entry point for the decoy CLI.

The Typer app is exported as `app` so the project script in pyproject.toml
(`decoy = "decoy.__main__:app"`) can call it directly without going
through `if __name__ == "__main__":`.
"""

import contextlib
import copy
import errno
import io
import sys
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

import typer
from typer.core import TyperGroup

from decoy import __version__
from decoy._env_flags import safe_env_flag
from decoy._safe_messages import message_of
from decoy.cli.ci import ci_app
from decoy.cli.cockpit import DOCTOR_EPILOG, doctor
from decoy.cli.demo import DEMO_EPILOG
from decoy.cli.demo import _demo as demo_command
from decoy.cli.exit_codes import _EXIT_CRASH, _EXIT_INTERRUPTED, EXIT_INPUT, exit_code_for
from decoy.cli.explain import EXPLAIN_EPILOG
from decoy.cli.explain import explain as explain_command
from decoy.cli.fit import FIT_EPILOG
from decoy.cli.fit import fit as fit_command
from decoy.cli.info import INFO_EPILOG
from decoy.cli.info import info as info_command
from decoy.cli.init import INIT_EPILOG, init_command
from decoy.cli.io import INPUT_REFUSALS_META, InputPathRefusal, path_problem
from decoy.cli.lang import CONVERT_EPILOG, FMT_EPILOG, convert_command, fmt_command
from decoy.cli.library import library_app
from decoy.cli.models import models_app
from decoy.cli.project import project_app
from decoy.cli.reference import LIST_EPILOG, SHOW_EPILOG, list_, show
from decoy.cli.report import report_app
from decoy.cli.run import RUN_EPILOG
from decoy.cli.run import run as run_command
from decoy.cli.scan import scan_app
from decoy.cli.schema import SCHEMA_EPILOG
from decoy.cli.schema import schema as schema_command
from decoy.cli.setup import SETUP_EPILOG, setup_command
from decoy.cli.subset import SUBSET_EPILOG
from decoy.cli.subset import subset as subset_command
from decoy.cli.tokenize import DETOKENIZE_EPILOG, TOKENIZE_EPILOG
from decoy.cli.tokenize import detokenize as detokenize_command
from decoy.cli.tokenize import tokenize as tokenize_command
from decoy.cli.unmask import UNMASK_EPILOG
from decoy.cli.unmask import unmask as unmask_command
from decoy.cli.upgrade import UPGRADE_EPILOG
from decoy.cli.upgrade import upgrade as upgrade_command
from decoy.cli.validate import validate_app
from decoy.ui.output import (
    emit_crash_document,
    emit_crash_text,
    emit_error,
    json_stdout_claimed,
    reset_json_stdout,
    setup_output,
)

if TYPE_CHECKING:
    from decoy._safe_messages import SafeText

# Quick-start hints embedded in the root help. Picked up by Typer's
# default formatter; the `decoy info` command renders the same idea
# as a Rich Panel for first-run flair.
_ROOT_HELP = """\
Decoy -- data masking and synthetic generation CLI.

Try one of:
  decoy demo                       30-second end-to-end walkthrough.
  decoy scan data.csv --has-header Profile a dataset for PII and re-id risk (candidates as suggestions).
  decoy validate pipeline.yaml     Run the whole pre-run gate (config + compile + preflight).
  decoy validate compile pipeline.yaml --explain  Explain per-column strategy and compile decisions.
  decoy run pipeline.yaml          Run a masking or generation pipeline.
  decoy subset pipeline.yaml --dry-run   Preview a FK-aware referential subset.
  decoy unmask pipeline.yaml masked.csv   Recover fpe columns from a masked file.
  decoy tokenize pipeline.yaml --vault tokens.db   Reversible tokenization: mask tokenize columns + write a local vault.
  decoy detokenize pipeline.yaml tokenized.csv --vault tokens.db   Reverse a tokenized file from the local vault.
  decoy fit source.csv             Fit a distribution snapshot for statistical generation.
  decoy init <name>                Scaffold a pipeline in the current project.
  decoy setup                      Set this box's max memory and threads for `decoy run`.
  decoy models list                Show which detector models can run here; `models install ner`.
  decoy fmt pipeline.decoy         Put a .decoy file in the canonical layout (`--check`, `--write`).
  decoy convert pipeline.yaml      Convert a pipeline between YAML and .decoy (`-o FILE` writes it).
  decoy project new acme           Make a project folder for one client's pipelines and outputs.
  decoy list templates             Browse bundled pipeline templates.
  decoy show template hipaa        Dump one bundled template to stdout.
  decoy explain modes              Plain-English topic help. `explain` lists topics.
  decoy info                       Branded splash + quick-start hints.
  decoy report show evidence.json  Show the evidence manifest (the post-run surface: show/verify/fidelity/integrity/diff/vault).
  decoy report verify evidence.json  Re-hash the recorded files and report fingerprint drift.
  decoy report diff a.json b.json  Compare two manifests: fingerprints always, data when the output files exist.
  decoy ci check                   Run CI checks from .decoy-ci.yaml; JSON, SARIF, or Markdown report (see docs/ci-contracts.md).
  decoy library fsck               Check the project's record library (.decoy/library); `library path` shows where it is.

Run `decoy --install-completion` to enable shell tab completion.
"""

# Typer's usage-error base (bad flag, unknown command, BadParameter), taken from a public
# export so the guard never imports Typer's bundled Click package.
_USAGE_ERROR = typer.BadParameter.__base__

# Exceptions Click and Typer already turn into a clean exit. The guard must not touch them.
# Ctrl-C and end of input are not here: `_prompt_exit` handles them first.
_PASS_THROUGH = (typer.Exit, typer.Abort, _USAGE_ERROR)


def _no_input_text() -> "SafeText":
    """The one fixed line for end of input at a prompt (no data, no names)."""
    from decoy_engine.safe_output import SafeText

    return cast(
        "SafeText",
        SafeText.literal_template(
            "no input at the prompt; pass the value as a flag or run in a terminal", names={}
        ),
    )


def _prompt_exit(exc: BaseException) -> int | None:
    """The exit code for Ctrl-C or end of input at a prompt, else None.

    Click's prompt raises `Abort` for both and keeps the real cause in `__context__`. A bare
    `Abort` is a "no" answer and keeps Click's own exit. Never raises.
    """
    if isinstance(exc, KeyboardInterrupt):
        return _EXIT_INTERRUPTED
    if not isinstance(exc, typer.Abort):
        return None
    # A bare EOFError is not a prompt (a truncated gzip raises one), so only Click's Abort counts.
    if isinstance(exc.__context__, KeyboardInterrupt):
        return _EXIT_INTERRUPTED
    if isinstance(exc.__context__, EOFError):
        return EXIT_INPUT
    return None


_SEEN_CTXS = "decoy.guard.contexts"


_PATH_INTENT = "_decoy_path_intent"


def _defer_path_check(path_type) -> None:
    """Keep what a Click `Path` type declared, then make it check nothing.

    Click's own check would exit 2 (the usage code) during parsing, before `--json` is known.
    The declared intent is checked once, after parsing, by `_check_inputs`. Saved once, so a
    command wrapped twice keeps its first declaration. Typer bundles its own Click, so the type is
    found by its attributes, never by class.
    """
    if hasattr(path_type, _PATH_INTENT):
        return
    setattr(
        path_type,
        _PATH_INTENT,
        {
            "exists": path_type.exists,
            "file_okay": path_type.file_okay,
            "dir_okay": path_type.dir_okay,
            "readable": path_type.readable,
        },
    )
    path_type.exists = False
    path_type.file_okay = True
    path_type.dir_okay = True
    path_type.readable = False


def _check_inputs(sub, path_params) -> None:
    """Raise the first file or folder problem of a parsed command line (exit 1, see `path_problem`).

    A pipeline token that was missing was noted by its callback; the declared `Path` types are
    checked here against the intent `_defer_path_check` saved.
    """
    noted = sub.meta.get(INPUT_REFUSALS_META, [])
    if noted:
        raise noted[0]
    for param in path_params:
        value = sub.params.get(param.name)
        if value is None:
            continue
        for item in value if isinstance(value, (list, tuple)) else (value,):
            problem = path_problem(item, **getattr(param.type, _PATH_INTENT))
            if problem is not None:
                raise problem


def _record_contexts(cmd: Any) -> Any:
    """Return a shallow copy of `cmd` that records every context Click builds for it.

    The crash guard reads `--verbose` from what Click parsed, never from raw tokens: after
    `--` the same text is a positional value, and an option value can equal `-v`. `ctx.meta`
    is shared down the context chain, so one list collects the root and every sub-command.
    """
    wrapped = copy.copy(cmd)
    # Bound to the copy, not to `cmd`: the context Click builds must point at the copy so
    # its `resolve_command` (below) runs for nested groups too. Binding to the original
    # would make Click invoke the original group and skip every deeper recording.
    original = type(cmd).make_context.__get__(wrapped)

    path_params = [p for p in getattr(cmd, "params", ()) if hasattr(p.type, "dir_okay")]
    for param in path_params:
        _defer_path_check(param.type)

    def make_context(info_name: Any, args: Any, parent: Any = None, **extra: Any) -> Any:
        sub = original(info_name, args, parent=parent, **extra)
        sub.meta.setdefault(_SEEN_CTXS, []).append(sub)
        if not sub.resilient_parsing:
            _check_inputs(sub, path_params)
        return sub

    wrapped.make_context = make_context
    if isinstance(cmd, TyperGroup):
        inner = type(cmd).resolve_command.__get__(wrapped)

        def resolve_command(ctx: Any, args: list[str]) -> Any:
            name, found, rest = inner(ctx, args)
            return name, _record_contexts(found) if found is not None else found, rest

        wrapped.resolve_command = resolve_command
    return wrapped


def _parsed_verbose(ctx: Any) -> bool:
    # A crash before parsing finished leaves no parsed value, which counts as not verbose.
    seen = ctx.meta.get(_SEEN_CTXS, [])
    return any(bool(c.params.get("verbose")) for c in seen)


def _parsed_json(ctx) -> bool:
    """Whether `--json` was parsed on any recorded command (every `--json` option is `json_`)."""
    seen = ctx.meta.get(_SEEN_CTXS, [])
    return any(bool(c.params.get("json_")) for c in seen)


def _command_name(ctx) -> str:
    """The user-facing command path of the leaf that failed: `report vault`, `scan`, `fit`.

    Built from the parsed descendant contexts, never from `command_path`: under `python -m decoy`
    the root's program name is several words. The root and the hidden default commands
    (`scan _scan`, `validate _gate`) are left out.
    """
    seen = ctx.meta.get(_SEEN_CTXS, [])
    words = [
        c.info_name
        for c in seen
        if c.parent is not None and c.info_name and not c.info_name.startswith("_")
    ]
    return " ".join(words) or "decoy"


def _env_flag_text(variable: str) -> "SafeText":
    """The engine's wording for a bad flag spelling: the variable name and the accepted set."""
    from decoy_engine.safe_output import SafeText

    from decoy._safe_slots import token_slot

    return cast(
        "SafeText",
        SafeText.literal_template(
            "{variable} must be 1, true, yes, on, 0, false, no, off or empty (any case)",
            names={"variable": token_slot(variable)},
        ),
    )


def _env_flag_report(exc: Exception) -> "tuple[SafeText, str, int] | None":
    """`(message, code, exit)` for an engine `EnvFlagError`, else None. Never raises.

    The engine text names the variable, never its value. The import is lazy so a normal run
    never pays for it; a failed import or classification must not replace the original failure.
    """
    with contextlib.suppress(Exception):
        from decoy_engine.errors import EnvFlagError

        if isinstance(exc, EnvFlagError):
            return _env_flag_text(exc.variable), exc.code, exit_code_for(exc)
    return None


def _is_closed_pipe(exc: Exception) -> bool:
    return isinstance(exc, OSError) and exc.errno == errno.EPIPE


_VERBOSE_HINT = "rerun with --verbose for the full traceback."
_VERBOSE_NOTE = "(--verbose: traceback below; diagnostic output may contain row data)"


def _debug_on() -> bool:
    # A traceback can hold row data, so an unknown spelling leaves debug off. Cannot raise.
    return safe_env_flag("DECOY_DEBUG", default=False, unknown=False)


def _settle(name: str) -> None:
    """Flush `sys.stdout` or `sys.stderr` now, so Python's flush at exit cannot fail.

    A flush that failed (a full disk, a closed pipe) leaves the bytes in the buffer. Python
    retries at exit, prints the OSError and exits 120. So the failed stream is closed (its
    buffered bytes are dropped) and a memory buffer takes its place. The process is about to
    exit with the crash code, and the dropped bytes are the output that could not be written
    anyway.
    """
    stream = getattr(sys, name)
    try:
        stream.flush()
    except OSError:
        setattr(sys, name, io.StringIO())
        with contextlib.suppress(Exception):
            stream.close()


def _report_crash(name: str, *, command: str, json_: bool, verbose: bool, debug: bool) -> None:
    """Every byte a crash writes. Never raises: a failed step is dropped, not chained.

    Call it inside the `except` block (the `--verbose` traceback reads the active exception).
    """
    message = f"internal error ({name})"
    if json_ and not json_stdout_claimed():
        with contextlib.suppress(Exception):
            emit_crash_document(command, message, code="internal_error")
    with contextlib.suppress(Exception):
        _settle("stdout")
    if debug:
        return  # the caller re-raises; the process boundary prints the traceback
    with contextlib.suppress(Exception):
        emit_crash_text(
            message, hint=_VERBOSE_HINT, traceback_note=_VERBOSE_NOTE if verbose else None
        )
    with contextlib.suppress(Exception):
        _settle("stderr")


def _handle_unexpected(exc: Exception, ctx) -> int | None:
    """Report an exception no command caught. The exit code, or None to re-raise (debug)."""
    debug = _debug_on()
    flag = None if debug else _env_flag_report(exc)
    if flag is not None:
        message, code, exit_code = flag
        state = setup_output(json_=_parsed_json(ctx), quiet=False, verbose=_parsed_verbose(ctx))
        emit_error(state, _command_name(ctx), message, code=code)
        return exit_code
    _report_crash(
        type(exc).__name__,
        command=_command_name(ctx),
        json_=_parsed_json(ctx),
        verbose=_parsed_verbose(ctx),
        debug=debug,
    )
    return None if debug else _EXIT_CRASH


class _GuardedGroup(TyperGroup):
    """Root group that keeps a Python traceback from reaching the user.

    An unexpected `Exception` from any command prints `error: internal error (<ClassName>)`
    and exits 3. `--verbose` adds the traceback; `DECOY_DEBUG=1` re-raises untouched (the
    test suite sets it). Ctrl-C exits 130; end of input at a prompt exits 1 with a one-line
    message. `SystemExit` goes to Click as before. A closed pipe (EPIPE) also goes to Click;
    every other `OSError` is a crash.
    """

    def resolve_command(self, ctx: Any, args: list[str]) -> Any:
        name, cmd, rest = super().resolve_command(ctx, args)
        return name, _record_contexts(cmd) if cmd is not None else cmd, rest

    def invoke(self, ctx: Any) -> Any:
        reset_json_stdout()
        try:
            return super().invoke(ctx)
        except (KeyboardInterrupt, typer.Abort) as exc:
            prompt_exit = _prompt_exit(exc)
            if prompt_exit is None:
                raise
            exit_code = prompt_exit
            state = setup_output(json_=False, quiet=False, verbose=False)
            if exit_code == EXIT_INPUT:
                emit_error(state, ctx.invoked_subcommand or "decoy", _no_input_text())
        except _PASS_THROUGH:
            raise
        except InputPathRefusal as refusal:
            # A file or folder the command line names that is not usable: not a crash, and shown
            # even under DECOY_DEBUG. Parsing has finished, so `--json` is known here.
            state = setup_output(json_=_parsed_json(ctx), quiet=False, verbose=False)
            emit_error(state, _command_name(ctx), message_of(refusal), code=refusal.code)
            exit_code = exit_code_for(refusal)
        except Exception as exc:
            if _is_closed_pipe(exc):
                raise
            crash_exit = _handle_unexpected(exc, ctx)
            if crash_exit is None:
                raise  # DECOY_DEBUG: the document is out, the traceback is the boundary's
            exit_code = crash_exit
        # Raised outside the `except` block so the safe exit carries neither the original
        # exception as __cause__ nor as __context__.
        raise typer.Exit(exit_code)


# The generation path in one place: `fit` is in the Generate panel, but `run` and the fidelity
# report sit in other panels, so a user scanning the panels would not see the three together.
_ROOT_EPILOG = (
    "Generate synthetic data: decoy fit source.csv, then decoy run pipeline.yaml, then "
    "decoy report fidelity <source.csv> <synthetic.csv> --generate. "
    "Details: decoy explain generation."
)


class _ProcessApp(typer.Typer):
    """The app both process entry points call (`decoy` and `python -m decoy`).

    Under `DECOY_DEBUG=1` the guard re-raises so the traceback survives. Left alone, Python
    would exit 1 for it; this boundary keeps the traceback and exits with the crash code, so
    a debug run reports the same status as a normal one. Tests that drive the command through
    `CliRunner` do not pass here and still see the original exception.
    """

    def __call__(self, *args: object, **kwargs: object) -> object:
        try:
            return super().__call__(*args, **kwargs)
        except Exception as exc:
            if _debug_on():
                with contextlib.suppress(Exception):
                    sys.excepthook(*sys.exc_info())
                with contextlib.suppress(Exception):
                    _settle("stderr")
            else:
                _report_crash(
                    type(exc).__name__, command="decoy", json_=False, verbose=False, debug=False
                )
            sys.exit(_EXIT_CRASH)


app = _ProcessApp(
    name="decoy",
    cls=_GuardedGroup,
    help=_ROOT_HELP,
    epilog=_ROOT_EPILOG,
    no_args_is_help=True,
    add_completion=True,
    pretty_exceptions_enable=False,
)


_NO_NOTICE_COMMANDS = frozenset({"upgrade"})


def _key_unresolved() -> bool:
    from decoy.distribution import key_rotation, release_key

    try:
        key_rotation.require_pinned_key()
    except release_key.NoPinnedKeyError:
        return True
    except OSError:
        return False
    return False


def _version_callback(value: bool) -> None:
    if value:
        typer.echo(f"decoy {__version__}")
        raise typer.Exit()


@app.callback()
def _root(
    ctx: typer.Context,
    version: bool = typer.Option(
        False,
        "--version",
        callback=_version_callback,
        is_eager=True,
        help="Show the decoy CLI version and exit.",
    ),
    no_update_check: bool = typer.Option(
        False,
        "--no-update-check",
        help="Suppress the 'new version available' startup notice.",
    ),
    project: Path | None = typer.Option(
        None,
        "--project",
        readable=False,  # parsed before the check that runs after parsing; find_project checks it
        help=(
            "Project folder for pipeline names (default: DECOY_PROJECT, else the nearest "
            "decoy.yaml above the current folder)."
        ),
    ),
) -> None:
    """Decoy CLI."""
    # Forces Typer to treat the app as multi-command even with one subcommand,
    # so users invoke `decoy run ...` not `decoy ...`.
    #
    # Startup update notice (readiness 4.3): interactive only, once per cadence
    # window, non-blocking, fail-silent, opt-out. It writes at most one line to
    # stderr and never affects a command's result. Imported lazily so a bare
    # `import decoy` / `--version` pays nothing for it.
    from decoy import _update_check
    from decoy.cli.exit_codes import EXIT_RUNTIME
    from decoy.distribution import runtime_guard

    # Managed runtime only: a companion removed or ABI-mismatched after install is a loud
    # refusal at run time too, not just at install (`upgrade` stays runnable to repair it).
    refusal = runtime_guard.enforce(ctx.invoked_subcommand)
    if refusal is not None:
        typer.echo(f"decoy: {refusal}", err=True)
        raise typer.Exit(code=EXIT_RUNTIME)

    # `upgrade` owns its own key and network ordering (placeholder-key refusal and local
    # rollback precede any network), and an unresolved placeholder key means this build
    # cannot act on a notice, so the startup probe never runs ahead of either.
    _update_check.maybe_print_notice(
        suppress=no_update_check
        or ctx.invoked_subcommand in _NO_NOTICE_COMMANDS
        or _key_unresolved()
    )


app.command(name="run", rich_help_panel="Run", epilog=RUN_EPILOG)(run_command)
app.add_typer(validate_app, name="validate", rich_help_panel="Check and report")
app.command(name="unmask", rich_help_panel="Mask", epilog=UNMASK_EPILOG)(unmask_command)
app.command(name="tokenize", rich_help_panel="Mask", epilog=TOKENIZE_EPILOG)(tokenize_command)
app.command(name="detokenize", rich_help_panel="Mask", epilog=DETOKENIZE_EPILOG)(detokenize_command)
app.command(name="fit", rich_help_panel="Generate", epilog=FIT_EPILOG)(fit_command)
app.command(name="init", rich_help_panel="Start", epilog=INIT_EPILOG)(init_command())
app.command(name="demo", rich_help_panel="Start", epilog=DEMO_EPILOG)(demo_command)
app.command(name="explain", rich_help_panel="Reference", epilog=EXPLAIN_EPILOG)(explain_command)
app.command(name="info", rich_help_panel="Start", epilog=INFO_EPILOG)(info_command)
app.command(name="schema", rich_help_panel="Reference", epilog=SCHEMA_EPILOG)(schema_command)
app.add_typer(project_app, name="project", rich_help_panel="Start")
app.add_typer(scan_app, name="scan", rich_help_panel="Mask")
app.add_typer(report_app, name="report", rich_help_panel="Check and report")
app.add_typer(ci_app, name="ci", rich_help_panel="Check and report")
app.add_typer(library_app, name="library", rich_help_panel="Check and report")
app.command(name="list", rich_help_panel="Reference", epilog=LIST_EPILOG)(list_)
app.command(name="show", rich_help_panel="Reference", epilog=SHOW_EPILOG)(show)
app.command(name="doctor", rich_help_panel="Start", epilog=DOCTOR_EPILOG)(doctor)
app.command(name="setup", rich_help_panel="Start", epilog=SETUP_EPILOG)(setup_command)
app.add_typer(models_app, name="models", rich_help_panel="Start")
app.command(name="subset", rich_help_panel="Run", epilog=SUBSET_EPILOG)(subset_command)
app.command(name="upgrade", rich_help_panel="Start", epilog=UPGRADE_EPILOG)(upgrade_command)
app.command(name="fmt", rich_help_panel="Start", epilog=FMT_EPILOG)(fmt_command)
app.command(name="convert", rich_help_panel="Start", epilog=CONVERT_EPILOG)(convert_command)


if __name__ == "__main__":
    app()
