"""What `decoy fmt` and `decoy convert` share: the refusal output and the one file write.

A refusal lists every problem it holds, each led by its line and column when it has them. No
message here holds text from the file: the compiler's diagnostics and the loader's problems are
value-free by their own rules, and an `OSError` is shown as its type name only.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, NoReturn

import typer

from decoy._atomic import (
    AtomicWriteError,
    WriteMode,
    describe,
    staged_local_target,
    write_local_target,
)
from decoy._config_file import ConfigFileError, config_refusal
from decoy._safe_messages import LegacyText, checked_or_legacy_str, legacy_text, render
from decoy.cli.exit_codes import EXIT_INPUT, EXIT_RUNTIME, exit_code_for
from decoy.ui.output import JsonValue, OutputMode, OutputState, emit_error

if TYPE_CHECKING:
    from decoy_engine.safe_output import SafeText

    from decoy.lang import LangError


@dataclass(frozen=True)
class Problem:
    """One reason a command refuses: a registry code, a value-free message, and an optional fix."""

    code: str
    message: "SafeText | LegacyText | str"
    hint: "SafeText | LegacyText | str | None" = None

    # The adapters below mint the plain text they produce. Text already checked passes through,
    # so a new plain `Problem(...)` is a sink miss under the strict switch.


def _placed(message: str, line: int | None, column: int | None) -> str:
    if line is None:
        return message
    return f"line {line}, column {column}: {message}"


def lang_problems(failure: "LangError") -> list[Problem]:
    """A compile or format failure as problems, in source order."""
    return [
        Problem(
            d.code,
            legacy_text(_placed(d.message, d.span and d.span.line, d.span and d.span.column)),
            None if d.hint is None else legacy_text(d.hint),
        )
        for d in failure.diagnostics
    ]


def config_problems(failure: ConfigFileError) -> list[Problem]:
    """A loader refusal as problems; `ConfigProblem.text` leads with the place when it has one."""
    return [
        Problem(p.code, legacy_text(p.text), None if p.hint is None else legacy_text(p.hint))
        for p in failure.problems
    ]


def refuse(
    state: OutputState, command: str, problems: Sequence[Problem], code: int = EXIT_INPUT
) -> NoReturn:
    """Print every problem in the active mode and exit.

    `--json` writes one error object for the first problem with all of them under `problems`;
    the other modes print one `error:` line each."""
    entries: list[dict[str, JsonValue]] = []
    for p in problems:  # every problem reaches a sink, the later ones through `context`
        entry: dict[str, JsonValue] = {
            "code": p.code,
            "message": render(checked_or_legacy_str(p.message, site="refuse_problem")),
        }
        if p.hint is not None:
            hint = render(checked_or_legacy_str(p.hint, site="refuse_problem"))
            if hint:
                entry["hint"] = hint
        entries.append(entry)
    first = problems[0]
    if state.mode is OutputMode.json:
        emit_error(
            state,
            command,
            first.message,
            code=first.code,
            hint=first.hint,
            context={"problems": entries},
        )
    else:
        for p in problems:
            emit_error(state, command, p.message, code=p.code, hint=p.hint)
    raise typer.Exit(code=code)


def refuse_read(state: OutputState, command: str, failure: ConfigFileError | OSError) -> NoReturn:
    """Exit for a file that cannot be read: a bad file is 1, a failed read is 3."""
    if isinstance(failure, ConfigFileError):
        refuse(state, command, config_problems(failure), exit_code_for(failure))
    refusal = config_refusal(failure)
    emit_error(state, command, refusal["message"], code=refusal["code"])
    raise typer.Exit(code=exit_code_for(failure))


def publish_text(state: OutputState, command: str, path: Path, text: str) -> None:
    """Replace `path` with `text` atomically.

    An existing file keeps its mode. A new file is owner-only (0600): a converted pipeline can
    hold a credential literal, and the umask would make it readable by others. A failure leaves the old file as it was and exits 3 with fixed text: an `OSError` text names
    the path."""
    failure: str | None = None
    existed = path.exists()
    try:
        if existed:
            with staged_local_target(path) as staged:
                staged.write_bytes(text.encode("utf-8"))
        else:
            write_local_target(path, text.encode("utf-8"), WriteMode.REPLACE)
    except AtomicWriteError as exc:
        failure = describe(exc)
    except OSError as exc:
        failure = f"could not write the file: {type(exc).__name__}"
    if failure is not None:
        hint = legacy_text("the old file is kept." if existed else "no file was written.")
        emit_error(state, command, legacy_text(f"file not written: {failure}"), hint=hint)
        raise typer.Exit(code=EXIT_RUNTIME)
