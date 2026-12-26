"""What `decoy fmt` and `decoy convert` share: the refusal output and the one file write.

A refusal lists every problem it holds, each led by its line and column when it has them. No
message here holds text from the file: the compiler's diagnostics and the loader's problems are
value-free by their own rules, and an `OSError` is shown as its type name only.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, NoReturn, cast

import typer

from decoy._atomic import (
    ATOMIC_SYNC_FAILED,
    AtomicWriteError,
    WriteMode,
    staged_local_target,
    write_local_target,
)
from decoy._config_file import ConfigFileError, config_refusal, place_text, placed_problem_text
from decoy._safe_messages import (
    FallbackText,
    atomic_write_text,
    checked,
    checked_for_sink,
    engine_text_or,
    fallback_text,
    label_of,
    render,
    token_text,
)
from decoy._source_positions import Position
from decoy.cli.exit_codes import EXIT_INPUT, EXIT_RUNTIME, exit_code_for
from decoy.ui.output import ErrorContext, OutputMode, OutputState, emit_error, error_context

if TYPE_CHECKING:
    from decoy_engine.safe_output import SafeText

    from decoy.lang import LangError

_NOT_WRITTEN_FALLBACK = fallback_text("file not written.")


@dataclass(frozen=True)
class Problem:
    """One reason a command refuses: a registry code, value-free text, and an optional fix.

    The text is typed. `FallbackText` is the fixed sentence that stands in when the engine cannot
    load. A plain `str` is a sink miss: the test switch raises, production shows a fixed label."""

    code: str
    text: "SafeText | FallbackText"
    hint: "SafeText | None" = None

    def __post_init__(self) -> None:
        # The one check of a problem: every sink below reads text that passed it.
        text = checked_for_sink(self.text, site="cli.lang.Problem")
        object.__setattr__(self, "text", text)
        if self.hint is not None:
            hint = checked(self.hint, site="cli.lang.Problem.hint")
            object.__setattr__(self, "hint", hint)


def lang_problems(failure: "LangError") -> list[Problem]:
    """A compile or format failure as problems, in source order."""
    problems: list[Problem] = []
    for d in failure.diagnostics:
        text = cast("SafeText", d.text)
        if d.span is not None:
            text = place_text(text, Position(d.span.line, d.span.column))
        problems.append(Problem(d.code, text, d.hint))
    return problems


def config_problems(failure: ConfigFileError) -> list[Problem]:
    """A loader refusal as problems; each text leads with the place when the file knows one."""
    return [Problem(p.code, placed_problem_text(p), p.hint) for p in failure.problems]


def refuse(
    state: OutputState, command: str, problems: Sequence[Problem], code: int = EXIT_INPUT
) -> NoReturn:
    """Print every problem in the active mode and exit.

    `--json` writes one error object for the first problem with all of them under `problems`;
    the other modes print one `error:` line each."""
    entries: list[ErrorContext] = []
    for p in problems:  # every problem reaches a sink, the later ones through `context`
        reason = token_text(p.code)
        if p.hint is not None and render(p.hint):
            entries.append(error_context(code=reason, message=p.text, hint=p.hint))
        else:
            entries.append(error_context(code=reason, message=p.text))
    first = problems[0]
    if state.mode is OutputMode.json:
        emit_error(
            state,
            command,
            first.text,
            code=first.code,
            hint=first.hint,
            context=error_context(problems=entries),
        )
    else:
        for p in problems:
            emit_error(state, command, p.text, code=p.code, hint=p.hint)
    raise typer.Exit(code=code)


def refuse_read(state: OutputState, command: str, failure: ConfigFileError | OSError) -> NoReturn:
    """Exit for a file that cannot be read: a bad file is 1, a failed read is 3."""
    if isinstance(failure, ConfigFileError):
        refuse(state, command, config_problems(failure), exit_code_for(failure))
    refusal = config_refusal(failure)
    emit_error(state, command, refusal["message"], code=refusal["code"])
    raise typer.Exit(code=exit_code_for(failure))


def _write_failure(exc: AtomicWriteError | OSError) -> SafeText:
    """Fixed text for a failed write: the code and OS reason, or the exception's label."""
    from decoy_engine.safe_output import SafeText

    if isinstance(exc, AtomicWriteError):
        return atomic_write_text(exc.code, exc.errno)
    return cast(
        "SafeText",
        SafeText.literal_template(
            "could not write the file: {label}", texts={"label": label_of(exc)}
        ),
    )


def _not_synced(failure: AtomicWriteError) -> SafeText:
    """The new file is in place; only its durability is unconfirmed."""
    from decoy_engine.safe_output import SafeText

    return cast(
        "SafeText",
        SafeText.literal_template(
            "file written, but it may not survive a power loss: {failure}",
            texts={"failure": atomic_write_text(failure.code, failure.errno)},
        ),
    )


def _not_written(
    failure: SafeText, existed: bool
) -> tuple[SafeText | FallbackText, SafeText | None]:
    from decoy_engine.safe_output import SafeText

    message = cast(
        "SafeText",
        SafeText.literal_template("file not written: {failure}", texts={"failure": failure}),
    )
    if existed:
        return message, cast("SafeText", SafeText.const("the old file is kept."))
    return message, cast("SafeText", SafeText.const("no file was written."))


def publish_text(
    state: OutputState, command: str, path: Path, text: str, *, owner_only: bool = True
) -> None:
    """Replace `path` with `text` atomically.

    An existing file keeps its mode. A new file is owner-only (0600): a converted pipeline can
    hold a credential literal, and the umask would make it readable by others. With
    `owner_only` off (content with nothing secret, the JSON schema) a new file takes the umask
    default. A failed write
    leaves the old file as it was; a failed folder sync comes after the replace and says so. Both
    exit 3 with fixed text: an `OSError` text names the path."""
    failure: AtomicWriteError | OSError | None = None
    existed = path.exists()
    try:
        if existed or not owner_only:
            with staged_local_target(path) as staged:
                staged.write_bytes(text.encode("utf-8"))
        else:
            write_local_target(path, text.encode("utf-8"), WriteMode.REPLACE)
    except (AtomicWriteError, OSError) as exc:
        failure = exc
    if isinstance(failure, AtomicWriteError) and failure.code == ATOMIC_SYNC_FAILED:
        emit_error(state, command, _not_synced(failure))
        raise typer.Exit(code=EXIT_RUNTIME)
    if failure is not None:
        shown = engine_text_or(
            lambda: _not_written(_write_failure(failure), existed),
            (_NOT_WRITTEN_FALLBACK, None),
        )
        emit_error(state, command, shown[0], hint=shown[1])
        raise typer.Exit(code=EXIT_RUNTIME)
