"""Output-mode plumbing for the decoy CLI.

Every command takes `--json`, `--quiet`, `--verbose`, calls `setup_output()`,
and writes through the returned `OutputState`. See CLI_UX_GUIDE.md section 4.
"""

from __future__ import annotations

import json as _json
import logging
import re
import sys
import warnings
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from enum import Enum
from typing import TYPE_CHECKING, Any, Protocol, TypeAlias

from rich.cells import cell_len
from rich.console import Console, ConsoleOptions, RenderableType, RenderResult
from rich.text import Text
from rich.traceback import Trace, Traceback

from decoy import operands
from decoy._display import Loc, is_plain
from decoy._env_flags import no_color
from decoy._private_file import note_written_by_name, stdout_written_by_name
from decoy._safe_messages import FallbackText, checked_for_sink, reject_untyped, render
from decoy.safe_url import ENTRY_WITHHELD, LEAF_UNHANDLED, display_copy, display_text
from decoy.ui import stop_signals
from decoy.ui.theme import DECOY_THEME, error, hint

if TYPE_CHECKING:
    from decoy_engine.safe_output import SafeText


class OutputMode(str, Enum):
    default = "default"
    json = "json"
    quiet = "quiet"


@dataclass(frozen=True)
class OutputState:
    mode: OutputMode
    verbose: bool
    console: Console
    err_console: Console


def _keep_lines_whole(console: Console) -> Console:
    """Off a terminal, make a console's text-only prints soft-wrap so a path is never folded.

    Rich folds a long line at 80 columns when output is not a terminal, which puts a newline
    inside a filesystem path (`root: <path>`, `OK <path>`) and breaks greps and copy-paste. A
    print whose arguments are all plain text or `Text` is a line, so off a terminal it
    soft-wraps. On a terminal the console keeps its own default, so Rich still word-wraps
    long prose at spaces. A print that passes a `Panel`, `Table` or other renderable keeps
    Rich's layout, because soft wrap would crop its cells. An explicit `soft_wrap=` is
    honoured. Wrapping the instance keeps `_make_console` the one place that constructs a
    `Console`.
    """
    plain_print = console.print

    def print_line(*objects: Any, soft_wrap: bool | None = None, **kwargs: Any) -> None:
        if (
            soft_wrap is None
            and not console.is_terminal
            and all(isinstance(o, (str, Text)) for o in objects)
        ):
            soft_wrap = True
        plain_print(*objects, soft_wrap=soft_wrap, **kwargs)

    console.print = print_line  # type: ignore[method-assign]
    return console


def _make_console(*, stderr: bool) -> Console:
    """Build a Rich console. This is the only place the CLI constructs one.

    The stderr console soft-wraps: each print is one line and the terminal does the
    wrapping. Off a TTY Rich otherwise folds at 80 columns and puts a newline inside a long
    path, which breaks log greps. It is for lines only: no `Panel` or `Table` goes to it,
    because soft wrap would crop their cell text. The stdout console keeps Rich's layout for
    renderables and, off a TTY, soft-wraps text-only lines (see `_keep_lines_whole`).
    """
    return _keep_lines_whole(
        Console(
            stderr=stderr,
            soft_wrap=stderr,
            theme=DECOY_THEME,
            no_color=no_color(),
            highlight=False,
        )
    )


# A traceback panel's border and padding around each frame header, with some slack.
_PANEL_FRAME = 8


def print_traceback(state: OutputState) -> None:
    """Print the active exception's traceback to stderr, wrapped by Rich.

    The stderr console soft-wraps, and a soft-wrapped traceback crops each frame header
    (`<path>:<line> in <func>`) at the panel edge. This is the one place a stderr print
    turns soft wrap off. Without soft wrap Rich folds a frame header that is wider than the
    panel, which splits `file.py:N in fn` under a long directory, so the panel is made wide
    enough for the widest header and the terminal wraps the line, as it does for the other
    stderr lines. Call it from an `except` block.
    """
    traceback = Traceback()
    if state.err_console.is_terminal:
        # A panel wider than the terminal makes it wrap every box row, borders included, so
        # on a TTY keep Rich's in-panel layout. Only logs and pipes need greppable headers.
        state.err_console.print(traceback, soft_wrap=False)
        return
    widest = _widest_frame_header(traceback.trace) + _PANEL_FRAME
    # Keep Rich's own cap (default 100) on wide consoles; only grow it for a long header.
    traceback.width = max(traceback.width or 0, widest)
    width = max(state.err_console.width, widest)
    state.err_console.print(_AtWidth(traceback, width), soft_wrap=False, crop=False)


class _AtWidth:
    """Render at a fixed width, even wider than the console (`print(width=...)` only narrows)."""

    def __init__(self, renderable: RenderableType, width: int) -> None:
        self.renderable = renderable
        self.width = width

    def __rich_console__(self, console: Console, options: ConsoleOptions) -> RenderResult:
        yield from console.render(self.renderable, options.update(width=self.width))


def _widest_frame_header(trace: Trace) -> int:
    """The longest `<path>:<line> in <func>` in `trace`, sub-exceptions of a group included."""
    widest = 0
    for stack in trace.stacks:
        for frame in stack.frames:
            widest = max(widest, cell_len(f"{frame.filename}:{frame.lineno} in {frame.name}"))
        syntax_error = stack.syntax_error
        if syntax_error is not None:  # printed as ` <filename>:<line>`
            widest = max(widest, cell_len(f" {syntax_error.filename}:{syntax_error.lineno}"))
        for group in getattr(stack, "exceptions", ()):  # exception groups (Rich 13.4+)
            widest = max(widest, _widest_frame_header(group) + _PANEL_FRAME)
    return widest


def setup_output(json_: bool, quiet: bool, verbose: bool) -> OutputState:
    """Build the OutputState for the flags a command parsed, at the top of every command.
    `--quiet` with `--verbose` or `--json` never gets here: the flag-rule table refuses them.
    """
    err_console = _make_console(stderr=True)

    if json_:
        mode = OutputMode.json
    elif quiet:
        mode = OutputMode.quiet
    else:
        mode = OutputMode.default

    # Quiet pandas/dateutil chatter unless the user opted into --verbose.
    # Engine warnings are useful for debugging but pollute the default card UX.
    if not verbose:
        warnings.filterwarnings("ignore", category=UserWarning)

    return OutputState(
        mode=mode,
        verbose=verbose,
        console=_make_console(stderr=False),
        err_console=err_console,
    )


def json_cell(value: object) -> str:
    """The text a typed cell (date, timestamp, decimal) takes in any JSON the CLI writes.

    The one `default=` for every JSON writer that can hold engine cell values, so one value
    has one spelling everywhere: `str()` form, so a timestamp keeps its space and offset and a
    decimal keeps every digit, trailing zeros included.
    """
    return str(value)


# Whether this invocation has handed a `--json` document to stdout: set before its first byte,
# so the crash guard adds no failure document once bytes may be out.
_stdout_claimed = False


def reset_json_stdout() -> None:
    global _stdout_claimed
    _stdout_claimed = False
    note_written_by_name(None)


def json_stdout_claimed() -> bool:
    return _stdout_claimed or stdout_written_by_name()


class _HasMode(Protocol):
    @property
    def mode(self) -> OutputMode: ...


@dataclass(frozen=True)
class _JsonOnly:
    """The only part of an `OutputState` the JSON writer reads. Builds no console."""

    mode: OutputMode = OutputMode.json


def emit_json(state: _HasMode, payload: dict | Callable[[], dict]) -> None:
    """Write the one JSON object of a `--json` run, unless stdout is taken. A callable is built
    again when a stop came before the first byte."""
    if state.mode is OutputMode.json and not stdout_written_by_name():
        global _stdout_claimed
        with stop_signals.writing_document():
            while True:  # at most twice: a first stop arrives once
                seen = stop_signals.received()
                built = payload() if callable(payload) else payload
                text = _json.dumps(built, default=json_cell) + "\n"  # raises before any byte
                if stop_signals.received() == seen:
                    break
            _stdout_claimed = True
            sys.stdout.write(text)
            sys.stdout.flush()


JsonValue: TypeAlias = "None | bool | int | float | str | list[JsonValue] | dict[str, JsonValue]"

# The members every error object owns. `context` carries the per-command rest.
_FIXED_MEMBERS = frozenset({"command", "status", "error", "code", "hint"})
# Same rule as `docs/schemas/decoy-error-v1.schema.json`. `fullmatch`, not `$`, so a trailing
# newline cannot slip through.
_CODE_RULE = re.compile(r"[a-z][a-z0-9_.]*")


def is_reason_code(code: object) -> bool:
    """Whether `code` is a spelling `emit_error` accepts. The one reason-code predicate."""
    return isinstance(code, str) and _CODE_RULE.fullmatch(code) is not None


_HINT_STYLE = hint


def emit_crash_document(command: str, message: SafeText | FallbackText, *, code: str) -> None:
    """Write the `--json` failure document for a crash, with no Rich console.

    A console can fail to build (a bad `COLUMNS`), and the crash path must not depend on one.
    It is `emit_error` in JSON mode, which reads only the mode, so the one envelope builder, the
    stdout claim and the one write rule all still apply.
    """
    shown = checked_for_sink(message, site="ui.emit_crash_document")
    emit_error(_JsonOnly(), command, shown, code=code)


def emit_crash_text(
    message: SafeText | FallbackText,
    *,
    hint: SafeText | FallbackText,
    traceback_note: SafeText | FallbackText | None = None,
) -> None:
    """Write a crash's human lines to stderr as plain text, with no Rich: Rich turns a closed
    stderr into `SystemExit(1)`, which would replace the crash exit code. A write that fails
    raises `OSError`; the caller drops it. `traceback_note` is for `--verbose` only: the note,
    then the active exception's traceback (call from an `except` block).
    """
    site = "ui.emit_crash_text"
    shown = render(checked_for_sink(message, site=site))
    advice = render(checked_for_sink(hint, site=site))
    note = None if traceback_note is None else render(checked_for_sink(traceback_note, site=site))
    sys.stderr.write(f"error: {shown}\n  hint: {advice}\n")
    if note is not None:
        sys.stderr.write(f"{note}\n")
        sys.excepthook(*sys.exc_info())
    sys.stderr.flush()


_CONTEXT_KEY = object()
_CONTEXT_SITE = "ui.emit_error.context"
_WITHHELD_FIELD = "<withheld>"
# A key of an error object is a bare identifier. The grammar is only the second condition: the
# first is that the key came from a literal (`error_context`).
_KEY_RULE = re.compile(r"[a-z][a-z0-9_]*")


class ErrorContext(dict[str, Any]):
    """The per-command members of an error object, with literal keys.

    Built only by `error_context`, whose keyword names are source literals; a sentry rejects a
    spread of anything but another `ErrorContext`. A plain `dict` carries no key provenance, so
    every key of it is a sink miss. A copy (`copy`, `deepcopy`, `pickle`) is a plain `dict`.
    """

    __slots__ = ()

    def __init__(self, members: Mapping[str, Any], key: object = None) -> None:
        if key is not _CONTEXT_KEY:
            raise TypeError("build an ErrorContext with error_context")
        super().__init__(members)

    def __reduce__(self) -> tuple[Any, tuple[dict[str, Any]]]:
        return (dict, (dict(self),))


class VerifiedResult(dict[str, Any]):
    """The `result` and `result_status` members of a run failure.

    Built only by `verified_result`, whose sole caller is the run-result builder
    (`decoy.cli.run._result.error_members`). That builder makes one failure document before
    anything is published and hands the same document to the library, the `--result` file and
    this envelope member, so the three agree. Its producer types every field that can come from
    an operand (the config name is left out of a failure document); the schema's status words
    are written by the builder itself. The type is the whole contract: a mapping that was not
    built there is not accepted for `emit_error(result=...)`.
    """

    __slots__ = ()

    def __init__(self, members: Mapping[str, Any], key: object = None) -> None:
        if key is not _CONTEXT_KEY:
            raise TypeError("build a VerifiedResult with verified_result")
        super().__init__(members)

    def __reduce__(self) -> tuple[Any, tuple[dict[str, Any]]]:
        return (dict, (dict(self),))


class VerifiedPayload(Mapping[str, Any]):
    """The inner `result` document of one run: built once, never edited.

    Minted only by `verified_payload` from the engine's own validated run result, so a plain
    mapping is never a result document. It keeps the canonical JSON text and hands out a fresh
    copy on every read, so a caller that mutates what it got changes nothing the library, the
    `--result` file and the `--json` member share.
    """

    __slots__ = ("_text",)

    def __init__(self, text: str, key: object = None) -> None:
        if key is not _CONTEXT_KEY:
            raise TypeError("build a VerifiedPayload with verified_payload")
        self._text = text

    def to_json(self) -> dict[str, Any]:
        """A fresh plain copy, for the library record, the file and the envelope member."""
        loaded: dict[str, Any] = _json.loads(self._text)
        return loaded

    def __getitem__(self, name: str) -> object:
        return self.to_json()[name]

    def __iter__(self) -> Iterator[str]:
        return iter(self.to_json())

    def __len__(self) -> int:
        return len(self.to_json())

    def __reduce__(self) -> tuple[Any, tuple[dict[str, Any]]]:
        return (dict, (self.to_json(),))


def _is_engine_run_result(document: object) -> bool:
    """Whether `document` is a model of the engine's run-result package, by the class's home."""
    return type(document).__module__.split(".")[:2] == ["decoy_engine", "run_result"]


def verified_payload(document: object, payload: Mapping[str, Any]) -> VerifiedPayload:
    """Mint the inner payload of a run from the engine's run result and its guarded projection.
    `document` must be the engine model (a plain mapping is refused); `payload` is its
    projection after the CLI's own value-free guard. Only the run-result builder calls this."""
    if not _is_engine_run_result(document):
        raise TypeError("a result payload is minted from the engine run result")
    return VerifiedPayload(_json.dumps(dict(payload), sort_keys=False), _CONTEXT_KEY)


@dataclass(frozen=True)
class ResultStatus:
    """The `result_status` member: whether the document was built, whether its file was written
    and why not. It is publication state, kept outside the verified payload."""

    document: str
    file: str
    code: str | None

    def to_json(self) -> dict[str, Any]:
        return {"document": self.document, "file": self.file, "code": self.code}


def verified_result(payload: VerifiedPayload | None, status: ResultStatus) -> VerifiedResult:
    """The members of a run failure document. Only the run-result builder calls this."""
    if payload is not None and not isinstance(payload, VerifiedPayload):
        raise TypeError("result takes a payload minted by verified_payload")
    if not isinstance(status, ResultStatus):
        raise TypeError("result takes a ResultStatus")
    members: dict[str, Any] = {} if payload is None else {"result": payload.to_json()}
    members["result_status"] = status.to_json()
    return VerifiedResult(members, _CONTEXT_KEY)


def owned_context(members: Mapping[operands.Owned, Any]) -> ErrorContext:
    """An `ErrorContext` whose keys a registry returned (`operands.owned`), such as count names.

    For a schema mapping whose keys are not source literals but a closed vocabulary. A key that
    is not an owned word is a programming error, raised before anything is written.
    """
    if not all(isinstance(k, operands.Owned) for k in members):
        raise TypeError("owned_context takes keys built with operands.owned")
    # `Mapping` is invariant in its key, so the owned keys are copied as plain `str` keys.
    return ErrorContext({str(k): v for k, v in members.items()}, _CONTEXT_KEY)


def error_context(**members: object) -> ErrorContext:
    """Members for `emit_error(context=...)`. Each keyword is a literal field name.

    Values are typed: numbers, booleans and `None`, typed text, closed enum members, source-owned
    words (`operands.owned`), and lists or `error_context` mappings of those. Plain text is a sink
    miss. Spread only another `error_context` result (`**other`).
    """
    return ErrorContext(members, _CONTEXT_KEY)


@dataclass(frozen=True)
class Classified:
    """One field a producer classified once.

    `plain` is what a document that shows its values carries; `typed` is the leaf an error
    document takes in its place (typed text, an owned word, a number). The producer says which
    by building the leaf (`decoy.ui.records`), so no later step guesses a field's kind again.
    """

    plain: object
    typed: object


def _projected(node: object, *, typed: bool) -> object:
    if isinstance(node, Classified):
        return node.typed if typed else node.plain
    if isinstance(node, ErrorContext):
        members = {key: _projected(value, typed=typed) for key, value in node.items()}
        return ErrorContext(members, _CONTEXT_KEY) if typed else members
    if isinstance(node, (list, tuple)):
        return [_projected(item, typed=typed) for item in node]
    return node


def typed_record(record: ErrorContext) -> ErrorContext:
    """A producer's record as an error document takes it: every classified field as its typed
    leaf. A plain mapping is refused: its fields carry no classification."""
    if not isinstance(record, ErrorContext):
        raise TypeError("a record is built with error_context")
    shown = _projected(record, typed=True)
    if not isinstance(shown, ErrorContext):
        raise TypeError("a record is built with error_context")
    return shown


def plain_record(record: ErrorContext) -> dict[str, Any]:
    """The same record as an ordinary document shows it: every classified field as its value."""
    if not isinstance(record, ErrorContext):
        raise TypeError("a record is built with error_context")
    shown = _projected(record, typed=False)
    if not isinstance(shown, dict):
        raise TypeError("a record is built with error_context")
    return shown


def _context_key(mapping: Mapping[Any, Any], raw: object) -> object:
    """The final check of one key: it must come from `error_context` and be a bare identifier."""
    if (
        isinstance(mapping, ErrorContext)
        and isinstance(raw, str)
        and _KEY_RULE.fullmatch(raw) is not None
    ):
        return raw
    reject_untyped(_CONTEXT_SITE)  # strict checks raise; production leaves the entry out
    return ENTRY_WITHHELD


def _typed_leaf(value: object) -> object:
    """The error sink's rule for a context value that `display_copy` does not decide itself.

    Typed text (`SafeText`, `FallbackText`) is rendered. An enum is its value. Numbers, booleans,
    `None`, lists and mappings fall through to `display_copy`. A source-owned word shows by the
    display rule. Any other string, a `Loc` and a display copy are untyped: a rejected operand
    can look like any of them, so each is a sink miss (`SinkMissError` under strict checks, a
    fixed placeholder in production). The origin of flattened text is never inferred.
    """
    if isinstance(value, Enum):
        # Members are literals in the source, so the value is a closed word (never an operand).
        return value.value if not isinstance(value.value, str) else display_text(value.value)
    if value is None or isinstance(value, (bool, int, float, Mapping, list, tuple)):
        return LEAF_UNHANDLED
    if isinstance(value, operands.Owned):
        return display_text(str(value)) if is_plain(str(value)) else _WITHHELD_FIELD
    if isinstance(value, (str, Loc)):
        reject_untyped(_CONTEXT_SITE)
        return _WITHHELD_FIELD
    return render(checked_for_sink(value, site="ui.emit_error"))


def rendered_context(context: ErrorContext) -> dict[str, JsonValue]:
    """`context` as it will be written: the one check every error member takes (`emit_error`).

    For a document that shows the same typed members outside an error object (`decoy validate`
    `messages[]`), so both spell them by one rule.
    """
    return display_copy(context, leaf=_typed_leaf, key=_context_key)


def emit_error(
    state: OutputState | _JsonOnly,
    command: str,
    message: SafeText | FallbackText,
    *,
    code: str | None = None,
    hint: SafeText | FallbackText | None = None,
    context: ErrorContext | None = None,
    result: VerifiedResult | None = None,
    status: str = "error",
) -> None:
    """Report a failure in the active mode. The one place a command's error is built.

    `--json` writes one `decoy-error-v1` object to stdout, unless stdout is already taken. Every
    other case writes `error: <message>` and an optional `  hint: <hint>` to stderr.
    `code` is a JSON member and a `[code]` prefix in the human line. Texts hold no data value.
    """
    if code is not None and not is_reason_code(code):
        raise ValueError("error code must match [a-z][a-z0-9_.]*")
    # The message, the hint and every context member pass the one check before anything is
    # written, in every mode.
    shown = render(checked_for_sink(message, site="ui.emit_error"))
    advice = None if hint is None else render(checked_for_sink(hint, site="ui.emit_error"))
    # The whole context, top-level keys included, takes the one display traversal; two keys that
    # display alike stay apart. The fixed-member check runs on the keys as they will be written.
    members = rendered_context(context if context is not None else ErrorContext({}, _CONTEXT_KEY))
    if result is not None:
        if not isinstance(result, VerifiedResult):
            raise TypeError("result takes the members built by verified_result")
        members.update(display_copy(dict(result)))
    shadowed = _FIXED_MEMBERS.intersection(members)
    if shadowed:
        raise ValueError(f"context may not reuse the fixed members {sorted(shadowed)}")
    if state.mode is OutputMode.json and not stdout_written_by_name():
        payload: dict[str, JsonValue] = {"command": command, "status": status, "error": shown}
        if code is not None:
            payload["code"] = code
        if advice is not None:
            payload["hint"] = advice
        payload.update(members)
        emit_json(state, payload)
        return
    if isinstance(state, _JsonOnly):
        raise ValueError("a JSON-only state cannot write human output")
    # markup=False: the message is engine text, a user path or a bracketed code. Rich would
    # read `[vault]` as a style tag and drop it.
    prefix = f"[{code}] " if code is not None else ""
    state.err_console.print(error("error:"), f"{prefix}{shown}", markup=False)
    if advice is not None:
        state.err_console.print(" ", _HINT_STYLE("hint:"), advice, markup=False)


def emit_json_document(state: OutputState, doc: object, *, indent: int | None) -> None:
    """Write one raw JSON document to stdout in default mode.

    This is the document a user pipes to a file (`decoy schema`, `decoy scan --output -`), not
    the `--json` envelope. A call in `--json` or `--quiet` mode is a bug in the caller, not a
    case to ignore. The message names no part of the document.
    """
    if state.mode is not OutputMode.default:
        raise ValueError("emit_json_document writes only in default output mode.")
    with stop_signals.writing_document():
        sys.stdout.write(_json.dumps(doc, indent=indent) + "\n")
        sys.stdout.flush()


# The engine logger whose records name the detectors that ran (SCAN-ML plan 4.8).
DETECTOR_LOGGER = "decoy_engine.detectors"


class _ErrConsoleHandler(logging.Handler):
    def __init__(self, state: OutputState) -> None:
        # Lazy: output.py loads on every command, the engine import is costly.
        from decoy_engine.safe_output import SafeRecordFilter

        super().__init__(logging.INFO)
        self._state = state
        # The engine attaches this filter to its own handlers; this one is ours, so it needs it too.
        self.addFilter(SafeRecordFilter())

    def emit(self, record: logging.LogRecord) -> None:
        self._state.err_console.print(record.getMessage(), markup=False, highlight=False)


@contextmanager
def detector_log(state: OutputState, on: bool) -> Iterator[None]:
    """Under `-v`, print the engine's detector records on stderr for the command's duration.

    The engine logger has no console handler, so `-v` alone would not show them. The records
    hold ids, versions and counts only (`log_detector_run`). Off, this does nothing.
    """
    if not on:
        yield
        return
    logger = logging.getLogger(DETECTOR_LOGGER)
    handler, level = _ErrConsoleHandler(state), logger.level
    logger.addHandler(handler)
    logger.setLevel(logging.INFO)
    try:
        yield
    finally:
        logger.removeHandler(handler)
        logger.setLevel(level)
