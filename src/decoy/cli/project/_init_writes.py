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
from collections.abc import Callable, Collection, Iterable, Sequence
from pathlib import Path
from typing import NoReturn

import typer

from decoy import _atomic_batch
from decoy._atomic import WriteMode
from decoy._atomic_batch import LocalTarget
from decoy.cli.exit_codes import EXIT_USAGE
from decoy.cli.io import OutputKind, RunOutput, claim_dir, resolved_output_collisions
from decoy.cli.project._init_errors import OUTPUT_IS_INPUT, OUTPUT_SYMLINK
from decoy.ui.output import OutputMode, OutputState, emit_error
from decoy.ui.theme import hint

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
        _refuse(state, _OUTPUT_IS_INPUT, OUTPUT_IS_INPUT)
    if any(p.is_symlink() for p in outputs):
        _refuse(state, _OUTPUT_SYMLINK, OUTPUT_SYMLINK)


def protected_inputs(
    out: Path,
    sources: Iterable[Path],
    layout: Path | None = None,
    yaml_sources: Iterable[str] = (),
) -> list[Path]:
    """The one list of files init must not overwrite, for every branch.

    `sources` are the real files init reads, `layout` is the layout spec, and `yaml_sources` are
    the source paths the written YAML names. The YAML reads a relative one from its own folder,
    so it is joined to `out.parent` (an absolute one stays as it is).
    """
    return [
        *sources,
        *([layout] if layout is not None else []),
        *(out.parent / s for s in yaml_sources),
    ]


def confirm_overwrites(
    state: OutputState,
    outputs: Sequence[Path],
    *,
    yes: bool,
    refuse_existing: Callable[[Path], NoReturn],
    prompt: bool = True,
    shown: Callable[[Path], str] = str,
) -> frozenset[Path]:
    """The one place existence is read for the overwrite decision.

    It reads which outputs exist once, then asks about exactly those: `--yes` accepts them,
    the wizard (`prompt`, default mode) asks per file, and any other mode calls
    `refuse_existing`. The returned set goes unchanged to every publish attempt. An output
    that appears later is not in it, so it is created only if absent and is refused otherwise.
    """
    existing = [p for p in outputs if p.exists()]
    if not yes:
        for path in existing:
            if not prompt or state.mode is not OutputMode.default:
                refuse_existing(path)
            state.console.print(
                f"This will overwrite {shown(path)} ({path.stat().st_size} bytes). Continue?"
            )
            if not typer.confirm("Overwrite?", default=False):
                state.console.print(hint("aborted."))
                raise typer.Exit(code=EXIT_USAGE)
    return frozenset(existing)


def publish_init_files(
    state: OutputState,
    files: Sequence[LocalTarget],
    inputs: Sequence[Path],
    *,
    replace: Collection[Path],
    check: Callable[[list[Path]], None] | None = None,
) -> None:
    """Guard every file, then publish them as one unit.

    `replace` holds the outputs whose overwrite was confirmed (`confirm_overwrites`); any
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
