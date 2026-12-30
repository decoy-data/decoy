"""`decoy library export`: write the library as `decoy-library-export/v1` (plan 4.11, 4.3a; L4b).

The engine owns the codec (`decoy_engine.records.export_lines` and each kind's `export_rule`) so
the platform importer reads exactly what is written: path fields reduced to file names, link
remapping, recomputed ids, the `source_id` wrapper and the header are all the engine's. The CLI
only chooses the records, hands over their raw verified envelopes (`Library.get(...).raw`, never
a typed view) in link order (every link target before the record that links to it), names the
refs, and writes the lines through the atomic writer's user-path form (0600).

Decided 2026-11-12: the codec's behavior is accepted. A default export withholds the
records this version cannot strip (an unknown kind, or a payload with fields this version does
not know) and names them in the header's `withheld_records`; `--keep-paths` exports every record
byte for byte. Scratch is never read. Job logs do not exist until L5b, so `--include-logs`
exports none for now.
"""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING

import typer

from decoy._safe_messages import label_of, message_of, text_of
from decoy.cli.exit_codes import EXIT_INPUT, EXIT_OK
from decoy.cli.library._cli import library_option, start
from decoy.ui.output import OutputMode, OutputState
from decoy.ui.theme import warn

if TYPE_CHECKING:
    from decoy._safe_messages import SafeText

__all__ = ["export_command"]


def _say(state: OutputState, *parts: object) -> None:
    if state.mode is OutputMode.default:
        state.console.print(*parts, soft_wrap=True, markup=False, highlight=False)


def _notice(state: OutputState, *parts: object) -> None:
    state.err_console.print(warn("notice:"), *parts, markup=False, highlight=False)


def _say_withheld(
    state: OutputState,
    cannot_strip: tuple[str, ...],
    links_withheld: tuple[str, ...],
    include_logs: bool,
) -> None:
    if cannot_strip:
        _notice(
            state,
            f"withheld {len(cannot_strip)} record(s) this version cannot strip: "
            f"{', '.join(cannot_strip)};",
            "rerun with --keep-paths to include them byte for byte",
        )
    if links_withheld:
        _notice(
            state,
            f"withheld {len(links_withheld)} record(s) that link to a withheld record "
            f"(an export is always closed): {', '.join(links_withheld)}",
        )
    if include_logs:
        _notice(state, "no job logs exist yet; none exported")


def export_command(
    out: Path = typer.Option(
        ..., "--output", "-o", metavar="FILE", help="Write the export here (0600)."
    ),
    kind: str | None = typer.Option(
        None,
        "--kind",
        metavar="K",
        help="Start from records of this kind; every record they link to is exported too.",
    ),
    since: str | None = typer.Option(
        None,
        "--since",
        metavar="D",
        help=(
            "Start from records made at or after D (YYYY-MM-DD or ISO time); every record "
            "they link to is exported too."
        ),
    ),
    ref: str | None = typer.Option(
        None,
        "--ref",
        metavar="R",
        help="Only R (a ref, id or KIND/latest) and every record it links to.",
    ),
    include_logs: bool = typer.Option(
        False, "--include-logs", help="Add the job logs of the exported runs (none exist yet)."
    ),
    keep_paths: bool = typer.Option(
        False,
        "--keep-paths",
        help="Keep paths as recorded and export every record byte for byte. Without it, paths are "
        "reduced to file names and records this version cannot strip are withheld.",
    ),
    library: Path | None = library_option(),
) -> None:
    """Export records as one self-verifying JSON Lines file the platform can import."""
    from decoy_engine import RecordError

    from decoy.cli.io import export_target_problem
    from decoy.cli.library import (
        LibraryError,
        TargetError,
        export_lines,
        export_select,
        parse_instant,
        refusal_text,
        resolve_target,
        write_export,
    )

    cmd = start("library export")
    state = cmd.state
    cutoff: datetime | None = None
    if since is not None:
        try:
            cutoff = parse_instant(since)
        except ValueError:
            cutoff = None
        if cutoff is None:
            cmd.fail(refusal_text.since_invalid())
    root = cmd.root(library)
    if problem := export_target_problem(out, root.path):
        cmd.fail(text_of(problem), EXIT_INPUT, code=problem.code)
    opened = cmd.library(root.path)
    caught: Exception | None = None
    try:
        present = opened.present
    except LibraryError as exc:
        caught = exc
    if caught is not None:
        cmd.fail_library(caught)
    if not present:
        cmd.fail(refusal_text.nothing_to_export())
    target: str | None = None
    if ref is not None:
        problem: SafeText | None = None
        try:
            target = resolve_target(opened, ref)
        except TargetError as exc:
            problem = message_of(exc) or label_of(exc)
        if problem is not None:
            cmd.fail(problem)
    made = None
    try:
        ids, refs = export_select(opened, kind=kind, since=cutoff, ref=ref, target=target)
        made = export_lines(opened, ids, refs, keep_paths)
        write_export(root.path, out, b"".join(made.lines))
    except (LibraryError, RecordError) as exc:
        caught = exc
    if caught is not None:
        cmd.fail_library(caught)
    header = json.loads(made.lines[0])
    _say_withheld(state, made.cannot_strip, made.links_withheld, include_logs)
    _say(state, f"exported {header['record_count']} records to {out}")
    raise typer.Exit(code=EXIT_OK)
