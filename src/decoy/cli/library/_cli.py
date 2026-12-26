"""The one root, error and exit path of the `decoy library` commands.

Every command (`path`, `fsck`, `list`, `show`, `diff`, `ref`) starts a `LibraryCommand`, which
finds the root (`--library`, `DECOY_LIBRARY`, the project), opens the library and reports a
failure through `decoy.ui.output.emit_error`, the CLI's one error emitter: `error: [code] ...`
on stderr, or one `decoy-error-v1` object on stdout under `--json`. A code in
`USAGE_CODES` describes what the user typed and exits `EXIT_INPUT` (1); any other library code
is the library's own state and exits `EXIT_RUNTIME` (3).

Imports nothing from the record engine at import time (see `_commands`); library operations come
from the package facade.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any, NoReturn

import typer

from decoy._safe_messages import failure_text, label_of, message_of
from decoy.cli.exit_codes import EXIT_INPUT, EXIT_RUNTIME
from decoy.ui.output import OutputState, emit_error, setup_output

if TYPE_CHECKING:
    from decoy._safe_messages import SafeText
    from decoy.cli.io import PipelineRef
    from decoy.cli.library import Library, LibraryRoot

__all__ = ["LIBRARY_HELP", "SOURCE", "LibraryCommand", "library_option", "start"]

LIBRARY_HELP = "Use DIR as the library (else DECOY_LIBRARY, else the project's .decoy/ folder)."
SOURCE = {"flag": "--library", "env": "DECOY_LIBRARY", "project": "project"}


def library_option() -> Any:
    return typer.Option(None, "--library", metavar="DIR", help=LIBRARY_HELP)


@dataclass(frozen=True)
class LibraryCommand:
    """One running `decoy library` command: its output state and its name for errors."""

    state: OutputState
    name: str

    def fail(
        self, message: SafeText, exit_code: int = EXIT_INPUT, *, code: str | None = None
    ) -> NoReturn:
        """Report a refusal through the one emitter and exit. `message` names the problem,
        never a path, a value or the typed text."""
        emit_error(self.state, self.name, message, code=code)
        raise typer.Exit(code=exit_code)

    def fail_library(self, exc: Exception | None) -> NoReturn:
        """A `LibraryError` (or a layout refusal): its code and error class, never a path."""
        from decoy.cli.library import USAGE_CODES, refusal_text

        code = getattr(exc, "code", None)
        exit_code = EXIT_INPUT if code in USAGE_CODES else EXIT_RUNTIME
        text = (
            refusal_text.command_failed() if exc is None else message_of(exc) or failure_text(exc)
        )
        self.fail(text, exit_code, code=code)

    def root(
        self,
        library: Path | None,
        pipeline: PipelineRef | None = None,
        *,
        must_exist: bool = True,
    ) -> LibraryRoot:
        """The library root: `--library`, else the environment, else the project of the pipeline
        when one is given (its YAML's folder, or `--project`), else of the current folder. A
        root that cannot be found is a usage error. A `--library` that is a file, or
        sits under one, is refused. So is a folder that does not exist, unless `must_exist` is off:
        the readers would call it an empty, clean library."""
        from decoy.cli.io import LayoutError, folder_blocked, path_problem
        from decoy.cli.library import LibraryError, resolve_root

        failure: LayoutError | None = None
        fault: LibraryError | None = None
        found: LibraryRoot | None = None
        try:
            if pipeline is None:
                found = resolve_root(flag=library)
            else:
                project = pipeline.project.root if pipeline.project is not None else None
                found = resolve_root(flag=library, pipeline=pipeline.yaml, project=project)
        except LayoutError as exc:
            failure = exc
        except LibraryError as exc:
            fault = exc
        if found is not None:
            # Checked after the root resolved, so a URL was refused before any `Path` of it.
            if found.source == "flag":
                failure = folder_blocked(found.given)
                if failure is None and must_exist:
                    failure = path_problem(found.given, file_okay=False)
            if failure is None:
                return found
        if fault is not None:
            self.fail_library(fault)
        assert failure is not None  # the try either returned or caught one of the two
        self.fail(
            message_of(failure) or label_of(failure),
            EXIT_INPUT,
            code=getattr(failure, "code", None),
        )

    def library(self, root: Path) -> Library:
        from decoy.cli.library import LibraryError, open_library

        caught: LibraryError | None = None
        try:
            return open_library(root)
        except LibraryError as exc:
            caught = exc
        self.fail_library(caught)


def start(name: str, json_: bool = False) -> LibraryCommand:
    """Set up output for the command `name` (`"library list"`, ...)."""
    return LibraryCommand(setup_output(json_, False, False), name)
