"""The published files of a run, as a `--json` document or a failure envelope names them.

Both read the publication ledger only: an opened folder is not evidence that a file exists. The
ordinary success output names the files by path. A failed or findings run names each file below
its output folder, and the folder itself by lookup (`output_location`) or, when its root and every
component are the run's own, by its exact path.
"""

from __future__ import annotations

import os
from pathlib import Path

from decoy import operands
from decoy._safe_messages import name_text, path_text
from decoy.cli.io import Ledger, PublishedOutput
from decoy.cli.run._context import RunContext, shown_published
from decoy.ui import records
from decoy.ui.output import ErrorContext, error_context


def published_members(ctx: RunContext) -> dict:
    """The `--json` `outputs` and `output_dir` members (plan 3.6.1 C), from the publication
    ledger only: an opened folder is not evidence that a file exists.

    Nothing published gives no member. `output_dir` appears only when a listed file is
    below the run folder or `--out-dir`; absolute paths are listed without it.
    """
    shown = shown_published(ctx)
    if not shown:
        return {}
    files = [Path(path).resolve() for path in shown.values()]
    members: dict = {"outputs": [{"table": t, "path": str(f)} for t, f in zip(shown, files)]}
    folder = ctx.layout.output_dir() if ctx.layout is not None else None
    if folder is not None and any(folder in f.parents for f in files):
        members["output_dir"] = str(folder)
    return members


def output_entry(ctx: RunContext, path: "os.PathLike[str] | str") -> "PublishedOutput | None":
    """The ledger entry for the file at `path`, or None when this run published no such file."""
    resolved = Path(path).resolve()
    return next((e for e in ctx._published.values() if Path(e.path).resolve() == resolved), None)


def output_ref(ctx: RunContext, path: "os.PathLike[str] | str") -> str:
    """A published file as the run folder (or `--out-dir`) names it, else its file name.

    The one projection a failure document and a failure envelope use for an output: the
    folder itself is never part of it, so a `--out-dir` the user typed cannot ride along in a
    child path. The ledger entry says which: a file placed under the run folder or `--out-dir`
    is named below it; an absolute target, or a file no entry covers, shows its file name."""
    resolved = Path(path).resolve()
    entry = output_entry(ctx, resolved)
    folder = ctx.layout.output_dir() if ctx.layout is not None else None
    if (
        entry is not None
        and entry.location.lookup()["root"] != "declared_target"
        and folder is not None
        and folder in resolved.parents
    ):
        return resolved.relative_to(folder).as_posix()
    return resolved.name


def output_lookup(
    ctx: RunContext, path: "os.PathLike[str] | str"
) -> operands.PublicLocation | None:
    """The lookup of an absolute target (its leaf cannot find it), else None: a file under
    the output folder is found by `output_location` and its relative path."""
    entry = output_entry(ctx, path)
    if entry is None or entry.location.lookup()["root"] != "declared_target":
        return None
    return entry.location


def outputs_in_folder(ctx: RunContext, shown: Ledger) -> bool:
    """Whether a listed file was placed under the output folder (not at an absolute target)."""
    folder = ctx.layout.output_dir() if ctx.layout is not None else None
    return folder is not None and any(
        e.location.lookup()["root"] != "declared_target" for e in shown.values()
    )


def _output_member(ctx: RunContext, table: str, path: "os.PathLike[str] | str") -> ErrorContext:
    member = error_context(table=name_text(table), path=path_text(output_ref(ctx, path)))
    lookup = output_lookup(ctx, path)
    if lookup is not None:
        member["location"] = records.location_record(lookup)
    return member


def failure_output_members(ctx: RunContext) -> ErrorContext:
    """The `outputs` and `output_dir` members of a failure envelope, from the ledger only.

    Each output is named relative to the output root (`output_ref`), the root goes through
    the path rule on its own, and nothing published gives no member."""
    shown = shown_published(ctx)
    members = error_context()
    if not shown:
        return members
    members["outputs"] = [_output_member(ctx, table, path) for table, path in shown.items()]
    if outputs_in_folder(ctx, shown):
        members.update(folder_members(ctx))
    return members


def folder_members(ctx: RunContext) -> ErrorContext:
    """How a failed or findings run names the folder its relative outputs sit under.

    `output_dir` is the exact absolute folder only when every part of it is the run's own (a root
    found from the working folder, a declared pipeline name, the allocated id): the lookup says so
    (`PublicLocation.exact`). Any other folder is named by `output_location` alone, because its
    path carries a flag, an environment value or the config path."""
    members = error_context()
    where = output_location(ctx)
    if where is None:
        return members
    exact = records.exact_path(where)
    if exact is not None:
        members["output_dir"] = exact.typed
    else:
        members["output_location"] = records.location_record(where)
    return members


def output_location(ctx: RunContext) -> operands.PublicLocation | None:
    """The lookup of the folder the relative `outputs` are named under, or None when no folder
    holds a published file (an absolute target stands alone)."""
    folder = ctx.layout.output_dir() if ctx.layout is not None else None
    if folder is None:
        return None
    if ctx.out_dir is not None:
        return operands.out_dir()
    scope = ctx.layout.scope() if ctx.layout is not None else None
    if scope is not None:
        return operands.run_folder(scope)
    return operands.config_dir()
