"""The one choke point for every file `decoy init` writes.

`publish_init_files` is the only call in the init modules that puts bytes on disk. It runs
`guard_init_outputs` on every file of the batch first, so an output that resolves onto an input,
or that is a symbolic link, is refused before any byte is written, with or without `--yes`, and
also when there are no inputs at all. A sentry (`tests/sentry/test_init_write_choke_point.py`)
fails when an init module writes outside this module.

Inputs are the paths init reads: the source files and the layout spec. A pipeline name is never
one. Remote names never get here: they are refused on the raw strings first.
"""

from __future__ import annotations

import dataclasses
from collections.abc import Callable, Collection, Sequence
from pathlib import Path

import typer

from decoy import _atomic_batch
from decoy._atomic import WriteMode
from decoy._atomic_batch import LocalTarget
from decoy.cli.exit_codes import EXIT_USAGE
from decoy.cli.io import OutputKind, RunOutput, claim_dir, resolved_output_collisions
from decoy.ui.output import OutputState, emit_error

_OUTPUT_IS_INPUT = "The output file is one of the input files; init will not overwrite an input."
_OUTPUT_SYMLINK = "The output file is a symbolic link; give the real path of the file to write."


def _refuse(state: OutputState, message: str, code: str) -> None:
    emit_error(state, "init", message, code=code)
    raise typer.Exit(code=EXIT_USAGE)


def guard_init_outputs(state: OutputState, outputs: Sequence[Path], inputs: Sequence[Path]) -> None:
    """Refuse any output that resolves onto an input or is a symlink. Nothing is written.

    The collision check is the one `run` uses, with each file registered as a side output, so
    links, hard links and case folding are covered. A symlinked output is refused because source
    paths are written relative to the link's folder while the write lands in the target's folder.
    A dangling link counts.
    """
    declared = tuple(
        RunOutput("-o" if i == 0 else f"-o {i + 1}", OutputKind.SCAFFOLD, p, replaces_final=False)
        for i, p in enumerate(outputs)
    )
    protected = tuple((f"input {i}", p) for i, p in enumerate(inputs, start=1))
    if resolved_output_collisions(declared, protected=protected) is not None:
        _refuse(state, _OUTPUT_IS_INPUT, "init.output_is_input")
    if any(p.is_symlink() for p in outputs):
        _refuse(state, _OUTPUT_SYMLINK, "init.output_symlink")


def confirmed_replacements(paths: Sequence[Path]) -> frozenset[Path]:
    """The outputs that exist now: call it where the overwrite is confirmed (or `--yes` given).

    Only these may be replaced at write time. An output absent at confirmation is created only
    if still absent, so a file someone else made meanwhile is never taken for confirmed.
    """
    return frozenset(p for p in paths if p.exists())


def publish_init_files(
    state: OutputState,
    files: Sequence[LocalTarget],
    inputs: Sequence[Path],
    *,
    replace: Collection[Path],
    check: Callable[[list[Path]], None] | None = None,
) -> None:
    """Guard every file, then publish them as one unit.

    `replace` holds the outputs whose overwrite was confirmed (`confirmed_replacements`); any
    other file is created only if it is still absent, so a file made by someone else meanwhile
    is never clobbered (the batch raises
    `AtomicWriteError` with `ATOMIC_TARGET_EXISTS`). Other `AtomicWriteError`s propagate with
    their code for the caller to word.
    """
    guard_init_outputs(state, [f.path for f in files], inputs)
    targets = [
        dataclasses.replace(
            f, mode=WriteMode.REPLACE if f.path in replace else WriteMode.CREATE_ONCE
        )
        for f in files
    ]
    _atomic_batch.publish_local_targets(targets, check=check, claim_dir=claim_dir())
