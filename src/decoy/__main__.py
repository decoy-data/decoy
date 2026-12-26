"""Entry point for the decoy CLI.

The Typer app is exported as `app` so the project script in pyproject.toml
(`decoy = "decoy.__main__:app"`) can call it directly without going
through `if __name__ == "__main__":`.
"""

import contextlib
import copy
import errno
import sys
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

import typer
from typer.core import TyperCommand, TyperGroup

from decoy import __version__, operands
from decoy._env_flags import safe_env_flag
from decoy._safe_messages import FallbackText, engine_text_or, fallback_text, message_of
from decoy._safe_slots import token_slot
from decoy.cli.ci import ci_app
from decoy.cli.cockpit import DOCTOR_EPILOG, doctor
from decoy.cli.demo import DEMO_EPILOG
from decoy.cli.demo import _demo as demo_command
from decoy.cli.exit_codes import (
    _EXIT_CRASH,
    _EXIT_INTERRUPTED,
    EXIT_INPUT,
    EXIT_RUNTIME,
    EXIT_USAGE,
    exit_code_for,
)
from decoy.cli.explain import EXPLAIN_EPILOG
from decoy.cli.explain import explain as explain_command
from decoy.cli.fit import FIT_EPILOG
from decoy.cli.fit import fit as fit_command
from decoy.cli.info import INFO_EPILOG
from decoy.cli.info import info as info_command
from decoy.cli.init import INIT_EPILOG, init_command
from decoy.cli.io import INPUT_PATHS_META, InputPathRefusal, path_problem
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
from decoy.cli.usage import OPERAND_COLUMNS, check_flag_rules
from decoy.cli.validate import validate_app
from decoy.ui import stdout_guard
from decoy.ui.output import (
    emit_crash_document,
    emit_crash_text,
    emit_error,
    json_stdout_claimed,
    reset_json_stdout,
    setup_output,
)
from decoy.ui.usage_text import USAGE_CODE, as_unknown_command, usage_text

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
  decoy fit source.csv             Fit a snapshot for generation, with a type flag for each column.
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
_USAGE_ERROR: Any = typer.BadParameter.__base__

# Exceptions Click and Typer already turn into a clean exit. The guard must not touch them.
# A usage error is not here: `_usage_refusal` writes it, so Click's text (which holds what the
# user typed) never prints. Ctrl-C and end of input at a prompt are not here either: `_prompt_exit`
# handles them first, and a bare EOFError is a crash (a truncated gzip raises one).
_PASS_THROUGH = (typer.Exit, typer.Abort)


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

    A pipeline token was noted by its callback and is checked here; the declared `Path` types are
    checked here against the intent `_defer_path_check` saved.
    """
    for raw in sub.meta.get(INPUT_PATHS_META, []):
        problem = path_problem(raw, dir_okay=False)
        if problem is not None:
            raise problem
    for param in path_params:
        value = sub.params.get(param.name)
        if value is None:
            continue
        for item in value if isinstance(value, (list, tuple)) else (value,):
            problem = path_problem(item, **getattr(param.type, _PATH_INTENT))
            if problem is not None:
                raise problem


_SOURCES = {
    "COMMANDLINE": operands.Source.COMMAND_LINE,
    "ENVIRONMENT": operands.Source.ENVIRONMENT,
    "PROMPT": operands.Source.PROMPT,
}


def _record_operands(ctx: typer.Context) -> None:
    """Record what the user typed for this command, before any flag or path check runs.

    Only values whose parser source is the command line, the environment or a prompt count.
    Defaults, flags, registered choices and sub-command words are not operands. Words left
    unconsumed (`ctx.args`) are recorded too. A resilient (probe) parse records nothing.
    """
    if ctx.resilient_parsing:
        return
    command = _command_path(ctx.parent, ctx.command)
    columns: list[tuple[list[str], operands.Source]] = []
    for param in getattr(ctx.command, "params", ()):
        name = param.name
        if name not in ctx.params:
            continue
        source = ctx.get_parameter_source(name)
        kind = _SOURCES.get(getattr(source, "name", ""))
        if kind is None or getattr(param, "is_flag", False) or hasattr(param.type, "choices"):
            continue
        operands.record(ctx.params[name], kind)
        column_of = OPERAND_COLUMNS.get((command, max(param.opts, key=len)))
        if column_of is not None:
            columns.append(([c for v in ctx.params[name] for c in column_of(v)], kind))
    # After every whole operand, so the bounded record never drops one for a column part.
    for parts, kind in columns:
        operands.record(parts, kind)
    if not isinstance(ctx.command, TyperGroup):  # a group's rest is the sub-command words
        operands.record(ctx.args, operands.Source.COMMAND_LINE)


def _is_help_request(exc: BaseException) -> bool:
    """Whether a usage error is Click asking for help (`no_args_is_help`), not a mistake."""
    return "NoArgsIsHelpError" in {c.__name__ for c in type(exc).__mro__}


_Command = TyperCommand | TyperGroup
_Resolved = tuple[str | None, _Command | None, list[str]]


def _public_path(names: Iterable[object]) -> str:
    """The user-facing command path for `names`, outermost first: `report show`, `fit`.

    The one formatter for both phases. The root is the caller's to leave out (under
    `python -m decoy` its program name is several words); hidden default commands (`scan _scan`,
    `validate _gate`) are left out here. No words: `decoy`.
    """
    words = [n for n in names if isinstance(n, str) and n and not n.startswith("_")]
    return " ".join(words) or "decoy"


def _command_path(parent: typer.Context | None, command: _Command) -> str:
    """The public path of a command being built (parsing has not finished, so no context yet).

    Words come from names the command tree declared, never from the typed arguments.
    """
    names: list[object] = []
    ctx = parent
    while ctx is not None and ctx.parent is not None:
        names.append(ctx.info_name)
        ctx = ctx.parent
    names.reverse()
    if parent is not None:
        names.append(command.name)
    return _public_path(names)


def _json_requested(command: _Command, args: list[str], parent: typer.Context | None) -> bool:
    """Whether `--json` came before the token that broke parsing.

    Click raises before any `handle_parse_result`, so `ctx.params` is empty by then. The command's
    own parser is run again in resilient mode on the saved tokens: it keeps what it read before
    the bad token, and `--` and the values other options take are handled as in a real run. No
    callback or type conversion runs. `--json` typed after the bad token reads as not given.
    """
    if not any(getattr(p, "name", None) == "json_" for p in getattr(command, "params", ())):
        return False
    try:
        scratch = command.context_class(command, parent=parent, resilient_parsing=True)
        opts, _rest, _order = command.make_parser(scratch).parse_args(list(args))
    except _USAGE_ERROR:
        return False
    return bool(opts.get("json_"))


def _usage_refusal(exc: BaseException, command: object, name: str, json_: bool) -> int:
    """Write a usage error through `emit_error` and return its exit (2).

    The text comes from `usage_text`, which never reads what Click built from the typed tokens.
    A flag-rule refusal carries its own reason code (`reason_code`); every other usage error is
    `cli.usage`.
    """
    state = setup_output(json_=json_, quiet=False, verbose=False)
    message, how_to_fix = usage_text(exc, command)
    emit_error(state, name, message, code=getattr(exc, "reason_code", USAGE_CODE), hint=how_to_fix)
    return EXIT_USAGE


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
        # The parser pops from the list it is given, so the tokens are saved first for the
        # `--json` probe after a failure.
        saved = list(args)
        try:
            sub = original(info_name, args, parent=parent, **extra)
            _record_operands(sub)
            if not isinstance(wrapped, TyperGroup):
                # Before the pipeline or its inputs are read; a rule sees the command line only.
                check_flag_rules(sub, _command_path(parent, wrapped))
        except _USAGE_ERROR as exc:
            if _is_help_request(exc) or extra.get("resilient_parsing"):
                raise
            exit_code = _usage_refusal(
                exc,
                wrapped,
                _command_path(parent, wrapped),
                _json_requested(wrapped, saved, parent),
            )
        else:
            sub.meta.setdefault(_SEEN_CTXS, []).append(sub)
            if not sub.resilient_parsing:
                _check_inputs(sub, path_params)
            return sub
        # Outside the `except` block, so the exit carries no `__context__` holding Click's text.
        raise typer.Exit(exit_code)

    wrapped.make_context = make_context
    if isinstance(cmd, TyperGroup):
        inner = type(cmd).resolve_command.__get__(wrapped)

        def resolve_command(ctx: Any, args: list[str]) -> Any:
            name, found, rest = _resolved(inner, ctx, args)
            return name, _record_contexts(found) if found is not None else found, rest

        wrapped.resolve_command = resolve_command
    return wrapped


def _resolved(
    resolve: Callable[[typer.Context, list[str]], _Resolved], ctx: typer.Context, args: list[str]
) -> _Resolved:
    """`resolve(ctx, args)`, with a plain usage error turned into `NoSuchCommand`.

    A group calls this only with a word to look up, so a plain usage error here means no command
    has that name (Click's own text for it holds the word).
    """
    try:
        return resolve(ctx, args)
    except _USAGE_ERROR as exc:
        converted = as_unknown_command(exc)
        if converted is exc:
            raise
    raise converted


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
    the root's program name is several words. The root is left out; `_public_path` is the one
    formatter, shared with the parse-time path.
    """
    seen = ctx.meta.get(_SEEN_CTXS, [])
    return _public_path(c.info_name for c in seen if c.parent is not None)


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


_VERBOSE_HINT = fallback_text("rerun with --verbose for the full traceback.")
_VERBOSE_NOTE = fallback_text(
    "(--verbose: traceback below; diagnostic output may contain row data)"
)


_CRASH_FIXED = fallback_text("internal error.")


def _crash_text(name: str) -> "SafeText | FallbackText":
    """`internal error (<ClassName>)` as typed text, or one fixed sentence when the engine is down.

    A crash must still write without the engine, so the build is guarded and never raises."""

    def build() -> "SafeText":
        from decoy_engine.safe_output import SafeText

        return SafeText.literal_template(
            "internal error ({name})", names={"name": token_slot(name)}
        )

    return engine_text_or(build, _CRASH_FIXED)


def _debug_on() -> bool:
    # A traceback can hold row data, so an unknown spelling leaves debug off. Cannot raise.
    return safe_env_flag("DECOY_DEBUG", default=False, unknown=False)


def _settle(name: str) -> None:
    """Flush `sys.stdout` or `sys.stderr` now, so Python's flush at exit cannot fail.

    A flush that failed (a full disk, a closed pipe) drops the stream (`drop_stream`). The
    process is about to exit with the crash code, and the dropped bytes are the output that
    could not be written anyway.
    """
    stream = getattr(sys, name)
    try:
        stream.flush()
    except OSError:
        stdout_guard.drop_stream(name, stream)


def _report_crash(name: str, *, command: str, json_: bool, verbose: bool, debug: bool) -> None:
    """Every byte a crash writes. Never raises: a failed step is dropped, not chained.

    Call it inside the `except` block (the `--verbose` traceback reads the active exception).
    """
    message: SafeText | FallbackText = _CRASH_FIXED
    with contextlib.suppress(Exception):
        message = _crash_text(name)
    if json_ and not json_stdout_claimed():
        with contextlib.suppress(Exception):
            emit_crash_document(command, message, code="internal_error")
    with contextlib.suppress(Exception):
        _settle("stdout")
    if debug:
        return  # the caller re-raises; the process boundary prints the traceback
    with contextlib.suppress(Exception):
        emit_crash_text(
            message,
            hint=_VERBOSE_HINT,
            traceback_note=_VERBOSE_NOTE if verbose else None,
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


def _prompt_refusal(exc: BaseException, ctx: typer.Context) -> int | None:
    """Write the line for end of input at a prompt and return the exit, or None if not a prompt exit."""
    exit_code = _prompt_exit(exc)
    if exit_code == EXIT_INPUT:
        state = setup_output(json_=False, quiet=False, verbose=False)
        emit_error(state, ctx.invoked_subcommand or "decoy", _no_input_text())
    return exit_code


class _GuardedGroup(TyperGroup):
    """Root group that keeps a Python traceback from reaching the user.

    An unexpected `Exception` from any command prints `error: internal error (<ClassName>)`
    and exits 3. `--verbose` adds the traceback; `DECOY_DEBUG=1` re-raises untouched (the
    test suite sets it). Ctrl-C exits 130; end of input at a prompt exits 1 with a one-line
    message. `SystemExit` goes to Click as before. A closed pipe (EPIPE) also goes to Click;
    every other `OSError` is a crash. A usage error (bad flag, unknown command) is written by
    `_usage_refusal` without the typed values and exits 2.
    """

    def make_context(
        self,
        info_name: str | None,
        args: list[str],
        parent: typer.Context | None = None,
        **extra: object,
    ) -> typer.Context:
        """Build the root context. A usage error here (a bad root option) is written as one."""
        saved = list(args)
        try:
            root = super().make_context(info_name, args, parent=parent, **extra)
            _record_operands(root)
            return root
        except _USAGE_ERROR as exc:
            if _is_help_request(exc) or extra.get("resilient_parsing"):
                raise
            exit_code = _usage_refusal(exc, self, "decoy", _json_requested(self, saved, parent))
        raise typer.Exit(exit_code)

    def resolve_command(self, ctx: Any, args: list[str]) -> Any:
        name, cmd, rest = _resolved(super().resolve_command, ctx, args)
        return name, _record_contexts(cmd) if cmd is not None else cmd, rest

    def main(self, *args: object, **kwargs: object) -> object:
        """Run the whole invocation inside one operand scope, restored when it returns.

        The scope opens before root parsing so a usage error, help, a debug re-raise and a lazy
        crash line all see the same record; a failing call leaves nothing for the next one.
        """
        with operands.operand_scope():
            return super().main(*args, **kwargs)

    def invoke(self, ctx: Any) -> Any:
        reset_json_stdout()
        try:
            return super().invoke(ctx)
        except (KeyboardInterrupt, typer.Abort) as exc:
            prompt_exit = _prompt_refusal(exc, ctx)
            if prompt_exit is None:
                raise
            exit_code = prompt_exit
        except _PASS_THROUGH:
            raise
        except _USAGE_ERROR as exc:
            # A usage error raised after parsing (an unknown command, a refusal in a command
            # body). Parsing has finished, so `--json` is known here.
            if _is_help_request(exc):
                raise
            owner = getattr(getattr(exc, "ctx", None), "command", None) or self
            exit_code = _usage_refusal(exc, owner, _command_name(ctx), _parsed_json(ctx))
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
    "Generate synthetic data: decoy fit source.csv with a type flag for each column, then "
    "decoy run pipeline.yaml, then "
    "decoy report fidelity <source.csv> <synthetic.csv> --generate. "
    "Details: decoy explain generation."
)


class _ProcessApp(typer.Typer):
    """The app both process entry points call (`decoy` and `python -m decoy`).

    Under `DECOY_DEBUG=1` the guard re-raises so the traceback survives. Left alone, Python
    would exit 1 for it; this boundary keeps the traceback and exits with the crash code, so
    a debug run reports the same status as a normal one. Tests that drive the command through
    `CliRunner` do not pass here and still see the original exception.

    It is also where a lost standard output is reported (`decoy.ui.stdout_guard`).
    """

    def __call__(self, *args: object, **kwargs: object) -> object:
        with stdout_guard.reported(lost_exit=EXIT_RUNTIME, keep_exit=_EXIT_INTERRUPTED):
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
