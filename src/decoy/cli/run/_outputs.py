"""The published files of a run, as a `--json` document or a failure envelope names them.

Both read the publication ledger only: an opened folder is not evidence that a file exists. The
ordinary success output names the files by path. A failed or findings run names each file below
its output folder, and the folder itself by lookup (`output_location`) or, when its root and every
component are the run's own, by its exact path.
"""

from __future__ import annotations

import os
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from decoy import operands
from decoy._display import WITHHELD
from decoy._safe_messages import path_text
from decoy._safe_slots import name_refused
from decoy.cli.io import Ledger, PublishedOutput
from decoy.cli.run._context import (
    Disclosure,
    RunContext,
    outputs_shown,
    sample_discarded,
    shown_published,
)
from decoy.ui import records
from decoy.ui.output import (
    Classified,
    ErrorContext,
    error_context,
    rendered_context,
    typed_record,
)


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


def outputs_in_folder(ctx: RunContext, shown: Ledger) -> bool:
    """Whether a listed file was placed under the output folder (not at an absolute target)."""
    folder = ctx.layout.output_dir() if ctx.layout is not None else None
    return folder is not None and any(
        e.location.lookup()["root"] != "declared_target" for e in shown.values()
    )


def restricted_path(ctx: RunContext, path: "os.PathLike[str] | str") -> Classified:
    """The `path` field of one published file in a restricted document: the ledger's relative
    reference when the path rule accepts it, else the withheld word. Never `None` and never the
    spelling of an operand, so a string field stays a string on every route. A leaf that spells
    an invocation operand is withheld here, in the ordinary projection and in the typed one."""
    ref = output_ref(ctx, path)
    shown = path_text(ref)
    if shown is not None:
        return Classified(ref, shown)
    from decoy_engine.safe_output import SafeText

    return Classified(WITHHELD, SafeText.const("<withheld>"))


def restricted_output(ctx: RunContext, table: str, path: "os.PathLike[str] | str") -> ErrorContext:
    """The one entry of `outputs[]` for a restricted run, from the ledger: every route and every
    form builds its output from this record and renders only it (`restricted_entry`,
    `failure_output_members`).

    It carries the table, the path leaf and, when the leaf and the key alone cannot find the file,
    a lookup: always for an absolute target, for a leaf that was withheld and for a table key the
    display rule refuses (the lookup then names the target by its position in `targets`)."""
    leaf = restricted_path(ctx, path)
    member = error_context(table=records.name(table), path=leaf)
    entry = output_entry(ctx, path)
    unfindable = (
        leaf.plain == WITHHELD
        or table_withheld(table)
        or (entry is not None and entry.location.lookup()["root"] == "declared_target")
    )
    if entry is not None and unfindable:
        member["location"] = records.location(entry.location)
    return member


def output_withheld(ctx: RunContext) -> bool:
    """What every renderer says of the output of a run the sink held back: withheld when nothing
    of it is on disk, else written. A sample's scratch folder is removed whole."""
    sink = ctx._sink
    if sink is None or not sink.withheld:
        return False
    return ctx.sample is not None or not ctx._published


def table_withheld(table: str) -> bool:
    """Whether the display rule refuses this table key (a credential URL, a bracketed word, an
    operand): no restricted route shows it."""
    return name_refused(table)


def restricted_entry(ctx: RunContext, table: str, path: "os.PathLike[str] | str") -> dict:
    """`restricted_output` as the completion `--json` document and the human rows show it: the
    typed record rendered by the error sink's rule, so no route reads the original table string."""
    return rendered_context(typed_record(restricted_output(ctx, table, path)))


@dataclass(frozen=True)
class SetAside:
    """One table's quarantine record as a document takes it: `table` joins it to the run's own
    tables, every other member is already through the display rule."""

    table: str
    name: str
    rows: int
    file: str
    path: str | None


def _below(ctx: RunContext, path: Path) -> str:
    """`path` below the output folder, else below the pipeline's, else its file name."""
    folder = ctx.layout.output_dir() if ctx.layout is not None else None
    resolved, base = path.resolve(), (folder or ctx.config.parent).resolve()
    return resolved.relative_to(base).as_posix() if base in resolved.parents else resolved.name


def set_aside(
    ctx: RunContext,
    disclosure: Disclosure,
    written: Callable[[Path], str] = str,
    *,
    delivering: bool = False,
) -> list[SetAside]:
    """The sink's quarantine records, the one place their names and paths are shown. `written`
    spells a path of an ordinary document; a restricted one names it below its folder. The path
    follows the rule of the table paths: none for an unconfirmed strict delivery. A document
    written while `delivering` goes live only with the file, so it says published."""
    records_ = [] if ctx._sink is None else ctx._sink.quarantined()
    gone = sample_discarded(ctx)
    shown = []
    for record in records_:
        path, fate = None, "published" if delivering else record.file
        if not gone and fate != "discarded" and (delivering or outputs_shown(ctx)):
            text = (
                written(record.path)
                if disclosure is Disclosure.ORDINARY
                else _below(ctx, record.path)
            )
            path = text if path_text(text) is not None else WITHHELD
        fate = "discarded" if gone else fate
        name = restricted_table_name(record.table)
        shown.append(SetAside(record.table, name, record.rows, fate, path))
    return shown


def _set_aside_members(ctx: RunContext) -> list[ErrorContext]:
    """The `quarantine` member of a failure envelope."""
    members = []
    for one in set_aside(ctx, Disclosure.RESTRICTED):
        member = error_context(
            table=records.name(one.table), rows=one.rows, file=operands.owned(one.file)
        )
        if one.path is not None:
            text = path_text(one.path)
            member["path"] = Classified(one.path, text) if text else operands.owned(WITHHELD)
        members.append(typed_record(member))
    return members


def restricted_table_name(table: str) -> str:
    """A table name as a restricted document shows it (`<withheld>` when the rule refuses it)."""
    shown = rendered_context(typed_record(error_context(table=records.name(table))))["table"]
    return str(shown)


def failure_output_members(ctx: RunContext) -> ErrorContext:
    """The `outputs` and `output_dir` members of a failure envelope, from the ledger only.

    Each output is named relative to the output root (`output_ref`), the root goes through
    the path rule on its own, and nothing published gives no member."""
    shown = shown_published(ctx)
    members = error_context()
    if aside := _set_aside_members(ctx):
        members["quarantine"] = aside
    if not shown:
        return members
    members["outputs"] = [
        typed_record(restricted_output(ctx, table, path)) for table, path in shown.items()
    ]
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
