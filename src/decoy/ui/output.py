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
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from enum import Enum
from typing import TYPE_CHECKING, Any, Protocol, TypeAlias

from rich.cells import cell_len
from rich.console import Console, ConsoleOptions, RenderableType, RenderResult
from rich.text import Text
from rich.traceback import Trace, Traceback

from decoy._display import Loc
from decoy._env_flags import no_color
from decoy._safe_messages import FallbackText, checked_for_sink, render
from decoy.safe_url import display_text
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
    """Render a renderable at a fixed width, wider than the console if need be.

    `Console.print(width=...)` only narrows (it clamps to the console width).
    """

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
    """Build the OutputState for the flags a command parsed.

    Call at the top of every command. `--quiet` with `--verbose` or `--json` never gets here: the
    flag-rule table (`decoy.cli.usage`) refuses them at parse time with exit 2.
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


# Whether this invocation has handed a `--json` document to stdout. Set after the payload
# serialized and before the first byte is written. From then on bytes may be out, so the crash
# guard writes its failure document only while this is False.
_stdout_claimed = False


def reset_json_stdout() -> None:
    global _stdout_claimed
    _stdout_claimed = False


def json_stdout_claimed() -> bool:
    return _stdout_claimed


class _HasMode(Protocol):
    @property
    def mode(self) -> OutputMode: ...


@dataclass(frozen=True)
class _JsonOnly:
    """The only part of an `OutputState` the JSON writer reads. Builds no console."""

    mode: OutputMode = OutputMode.json


def emit_json(state: _HasMode, payload: dict) -> None:
    """Write a single JSON object to stdout when in --json mode.

    No-op in quiet mode. In default mode this is also a no-op - callers that
    want human output write through `state.console.print(...)` themselves.
    """
    if state.mode is OutputMode.json:
        global _stdout_claimed
        text = _json.dumps(payload, default=json_cell) + "\n"  # raises before stdout is touched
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
    """Write a crash's human lines to stderr as plain text, with no Rich.

    Rich turns a closed stderr into `SystemExit(1)`, which would replace the crash exit code.
    A write that fails raises `OSError`; the caller drops it. `traceback_note` is given only for
    `--verbose`: the note, then the active exception's traceback (call from an `except` block).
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


def _checked_member(value: JsonValue) -> JsonValue:
    """One context member as it may reach `--json`.

    Typed text (`SafeText`, `FallbackText`) is rendered. A plain `str` is untyped: it is shown
    through the display rule, so a URL or path span with a credential never survives, and the
    text of a rejected operand is never promoted to a trusted name. A caller must not pass a
    rejected operand as a member at all; this check is the net for the one that does.
    Numbers, booleans and `None` carry no text and pass; lists and objects are checked leaf by
    leaf, keys included.
    """
    if value is None or isinstance(value, (bool, int, float)):
        return value
    if isinstance(value, Mapping):
        return {display_text(str(k)): _checked_member(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_checked_member(item) for item in value]
    if isinstance(value, Loc):
        return str(value)  # already display text, built segment by segment
    if isinstance(value, Enum):
        return _checked_member(value.value)
    if isinstance(value, str):
        return display_text(str.__str__(value))
    return render(checked_for_sink(value, site="ui.emit_error"))


def emit_error(
    state: OutputState | _JsonOnly,
    command: str,
    message: SafeText | FallbackText,
    *,
    code: str | None = None,
    hint: SafeText | FallbackText | None = None,
    context: Mapping[str, JsonValue] | None = None,
) -> None:
    """Report a failure in the active mode. The one place a command's error is built.

    `--json` writes one `decoy-error-v1` object to stdout. Every other mode, `--quiet`
    included, writes `error: <message>` and an optional `  hint: <hint>` to stderr:
    `--quiet` silences stdout, never a failure. `code` is the engine reason code or CLI
    warning code, kept out of `message` in JSON and shown as a `[code]` prefix in the human
    line. The caller builds `message` and `hint` without data values; this function only
    refuses a malformed call (a `ValueError` before anything is written).
    """
    if code is not None and not is_reason_code(code):
        raise ValueError("error code must match [a-z][a-z0-9_.]*")
    shadowed = _FIXED_MEMBERS.intersection(context or ())
    if shadowed:
        raise ValueError(f"context may not reuse the fixed members {sorted(shadowed)}")
    # The message, the hint and every context member pass the one check before anything is
    # written, in every mode.
    shown = render(checked_for_sink(message, site="ui.emit_error"))
    advice = None if hint is None else render(checked_for_sink(hint, site="ui.emit_error"))
    members = {key: _checked_member(value) for key, value in (context or {}).items()}
    if state.mode is OutputMode.json:
        payload: dict[str, JsonValue] = {"command": command, "status": "error", "error": shown}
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
    the `--json` envelope. In `--json` mode stdout belongs to the envelope and in `--quiet`
    mode to nothing, so a call there is a bug in the caller, not a case to ignore. The message
    names no part of the document.
    """
    if state.mode is not OutputMode.default:
        raise ValueError("emit_json_document writes only in default output mode.")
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
