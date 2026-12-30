"""The evidence manifest of `decoy run`: the `--evidence-out` file and the library record."""

from __future__ import annotations

import contextlib
import json as _json
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING

from rich.text import Text

from decoy import operands
from decoy._atomic import AtomicWriteError, WriteMode, write_local_target
from decoy._safe_messages import atomic_write_text
from decoy._version import __version__ as _cli_version
from decoy.cli.io import (
    INTEGRITY_WRITE_FAILED,
    LayoutError,
    ReportDestination,
    find_project,
    write_run_report,
)
from decoy.cli.manifest import quarantine_warning
from decoy.cli.run._context import (
    Disclosure,
    EvidenceWriteRefusal,
    IntegrityWriteRefusal,
    RunContext,
    RunRefusal,
    library_choice,
    library_label,
)
from decoy.cli.run._outputs import quarantine_place
from decoy.ui.output import OutputMode
from decoy.ui.theme import warn

if TYPE_CHECKING:
    from decoy._safe_messages import SafeText


def _marked_project_root(config: Path) -> Path | None:
    """The root of the project holding the YAML when it has a marker; None otherwise.

    Paths are recorded project-relative only under a marker, which a verifier can find again
    from the manifest's folder. Without one they are recorded absolute.
    """
    try:
        found = find_project(config.resolve().parent, None)
    except LayoutError:
        return None
    return None if found.implicit else found.root


def _attempt_name(ctx: RunContext, final: Path, role: str) -> Path:
    """The sibling an attempt is written to: same folder, so the later replace is one rename.

    The name is cut to fit one 255-byte component, so a destination name the old writer accepted
    still has an attempt name. `role` keeps the evidence and report attempts apart.
    """
    suffix = f".{role}{ctx.invocation_id[:12]}.attempt"
    room = 255 - 1 - len(suffix.encode("utf-8"))
    stem = final.name.encode("utf-8")[:room].decode("utf-8", "ignore")
    return final.with_name(f".{stem}{suffix}")


def _quarantine_warnings(ctx: RunContext, *, staged: bool) -> list[dict]:
    """The manifest's `rows_quarantined` entries. A manifest written `staged` is written before
    the delivery is known, so it holds the counts and no file."""
    tables = ctx._ev_row_counts or {}
    root = _marked_project_root(ctx.config)

    def written(path: Path) -> str:
        inside = root is not None and root.resolve() in path.resolve().parents
        return path.resolve().relative_to(root.resolve()).as_posix() if inside else str(path)

    counted = {t: n for t, n in ctx._set_aside.items() if t in tables}
    place = None
    if counted and not staged:
        place = quarantine_place(ctx, Disclosure.ORDINARY, written)
    return [quarantine_warning(list(tables), t, n, place) for t, n in counted.items()]


def _manifest(ctx: RunContext, staged_file: Callable[[str], Path] | None) -> dict | None:
    """The manifest, or None when this run keeps no evidence. Fingerprints read the staged
    bytes, which the bind publishes unchanged; the recorded paths stay the final ones."""
    # Chunked runs have no row_counts/timings/warnings (see the --evidence-out help).
    # A --duckdb-source input is a transient snapshot with no defined fingerprint, so such a run
    # stores no evidence record (and refuses --evidence-out before it starts).
    store = not ctx.no_library and not ctx.duckdb_source
    if ctx._ev_config_dict is None or (ctx.evidence_out is None and not store):
        return None
    from decoy.cli.evidence import build_manifest

    return build_manifest(
        pipeline_path=ctx.config,
        config_dict=ctx._ev_config_dict,
        run_result={"row_counts": ctx._ev_row_counts or {}},
        cli_version=_cli_version,
        engine_version=ctx._ev_engine_version or "unknown",
        key_label=ctx.key_label,
        run_id=ctx.invocation_id,
        place_target=ctx.layout.place_target if ctx.layout is not None else None,
        read_target=staged_file,
        project_root=_marked_project_root(ctx.config),
        evidence_path=ctx.evidence_out,
        timings=ctx._ev_timings,
        engine_warnings=ctx._ev_engine_warnings,
        warnings=_quarantine_warnings(ctx, staged=staged_file is not None),
    )


def write_evidence(ctx: RunContext, disclosure: Disclosure) -> None:
    """The tail route (`--chunked`, a fixed folder, a host with no strict stage): write the
    manifest straight to `--evidence-out` after the outputs, as before the sink, then store the
    library record. A failed write raises the typed refusal.

    `disclosure` is the run's one decision, made before any output is announced or stored."""
    ctx._manifest = _manifest(ctx, None)
    if ctx._manifest is None:
        _record_skipped(ctx)
        return
    if ctx.evidence_out is not None:
        failed = None
        try:
            _put(ctx.evidence_out, _json.dumps(ctx._manifest, indent=2).encode("utf-8"))
        except AtomicWriteError as exc:
            failed = atomic_write_text(exc.code, exc.errno)
        if failed is not None:
            # Outside the block: the refusal has no context. `_errors.refused` prints and exits.
            raise EvidenceWriteRefusal(failed)
        _say_written(ctx, disclosure)
    _store_record(ctx, disclosure)


def _say_written(ctx: RunContext, disclosure: Disclosure) -> None:
    """The evidence announcement: the path when the run is ordinary, the flag's role when it is
    restricted (the path is an operand of a run that ends with findings)."""
    if ctx.state.mode is not OutputMode.json and ctx.state.mode is not OutputMode.quiet:
        from decoy.ui.theme import success as _success

        shown = (
            "written to the --evidence-out file"
            if disclosure is Disclosure.RESTRICTED
            else str(ctx.evidence_out)
        )
        ctx.state.console.print(_success("Evidence:"), shown, markup=False)


def _member(ctx: RunContext, final: Path) -> Path | None:
    """The staged member of the delivery that will become `final`, or None when `final` must
    be written under an attempt name (a project run folder, a path written through)."""
    sink = ctx._sink
    return None if sink is None else sink.side_file(final)


def _where(ctx: RunContext, final: Path, role: str) -> Path:
    """Where to write `final` before the visibility point: its staged member in a fixed folder,
    otherwise an attempt beside it that is registered to replace it after delivery."""
    member = _member(ctx, final)
    if member is not None:
        return member
    attempt = _attempt_name(ctx, final, role)
    ctx._attempts.append((attempt, final))
    ctx._unpublished.add(final)
    return attempt


def write_attempts(ctx: RunContext, staged_file: Callable[[str], Path] | None) -> None:
    """Before the visibility point: write the evidence manifest and an explicit
    `--integrity-out` report. Nothing live changes.

    In a fixed folder each file is a member of the batch (`_member`), so it becomes live at the
    batch's commit. Elsewhere it is written under an attempt name and published after a delivered
    receipt. A failed write raises the typed refusal (exit 3) and nothing is delivered. An attempt
    is registered before its write, so a write that publishes and then fails is still cleaned up.
    """
    ctx._manifest = _manifest(ctx, staged_file)
    # The publish after delivery cannot fail the run, so what it would refuse is refused now.
    failed = _blocked(ctx.evidence_out) if ctx.evidence_out is not None else None
    if failed is not None:
        raise EvidenceWriteRefusal(failed)
    if ctx.integrity_out is not None and ctx.integrity_out.is_dir():
        failed = write_run_report(ctx._post_scan, _integrity(ctx.integrity_out), ctx.config_sha256)
        if failed is not None:
            raise IntegrityWriteRefusal(failed, code=INTEGRITY_WRITE_FAILED)
    _write_evidence_attempt(ctx)
    _write_integrity_attempt(ctx)


def _write_evidence_attempt(ctx: RunContext) -> None:
    if ctx._manifest is None or ctx.evidence_out is None:
        return
    failed = None
    try:
        where = _where(ctx, ctx.evidence_out, "e")
        _put(where, _json.dumps(ctx._manifest, indent=2).encode("utf-8"))
    except AtomicWriteError as exc:
        failed = atomic_write_text(exc.code, exc.errno)
    if failed is not None:
        # Outside the block: the refusal has no context. `_errors.refused` prints and exits.
        raise EvidenceWriteRefusal(failed)


def _write_integrity_attempt(ctx: RunContext) -> None:
    if ctx.integrity_out is None or ctx._post_scan is None:
        return
    failed = None
    try:
        where = _where(ctx, ctx.integrity_out, "i")
    except AtomicWriteError as exc:
        failed = atomic_write_text(exc.code, exc.errno)
    if failed is not None:
        raise IntegrityWriteRefusal(failed, code=INTEGRITY_WRITE_FAILED)
    failed = write_run_report(ctx._post_scan, _integrity(where), ctx.config_sha256)
    if failed is not None:
        raise IntegrityWriteRefusal(failed, code=INTEGRITY_WRITE_FAILED)


def _integrity(path: Path) -> ReportDestination:
    """The explicit `--integrity-out` file (or its staged member or attempt) as a destination."""
    return ReportDestination(path, operands.integrity_out())


def publish_attempts(ctx: RunContext, disclosure: Disclosure) -> None:
    """After a delivered receipt: replace the live files with the attempts, then store the
    library record. The library store never changes the exit code (plan 4.17).

    A fixed folder has no attempts: its evidence went live with the outputs. An attempt is
    removed only after its own publish returned or failed with a refusal, an `OSError` or a `MemoryError`. A
    `KeyboardInterrupt` runs that publish once more, the loop finishes, and the interrupt is
    raised last, so the evidence follows the new outputs however the run is stopped.
    """
    interrupt: KeyboardInterrupt | None = None
    failure: Exception | None = None
    while ctx._attempts:
        attempt, final = ctx._attempts[0]
        try:
            try:
                _replace(ctx, attempt, final)
                ctx._unpublished.discard(final)
            except KeyboardInterrupt as stop:
                interrupt = interrupt or stop
                _replace(ctx, attempt, final)
                ctx._unpublished.discard(final)
        except (RunRefusal, OSError, MemoryError) as exc:
            failure = failure or exc
        del ctx._attempts[0]
        try:
            attempt.unlink(missing_ok=True)
        except OSError:
            # A leftover attempt file is harmless, so later files still publish; it is reported.
            ctx._cleanup_incomplete = True
    if failure is not None:
        raise interrupt or failure
    if ctx._manifest is None:
        _record_skipped(ctx)
    else:
        if ctx.evidence_out is not None:
            _say_written(ctx, disclosure)
        _store_record(ctx, disclosure)
    if interrupt is not None:
        raise interrupt


def _store_record(ctx: RunContext, disclosure: Disclosure) -> None:
    """Store the evidence record in the library; a failure is one warning, never the exit."""
    from decoy.cli.library import store_evidence

    assert ctx._manifest is not None  # both callers return first when there is no manifest
    store = not ctx.no_library and not ctx.duckdb_source
    choice = library_choice(ctx)
    if choice.code is not None:
        return  # the root fault was warned about once, where it was found
    resolved = library_label(ctx.config, restricted=disclosure is Disclosure.RESTRICTED)
    ctx.library_outcome = resolved.failed or store_evidence(
        ctx._manifest,
        root=choice.root,
        label=resolved.label,
        invocation_id=ctx.invocation_id,
        enabled=store,
    )
    # Not gated on --quiet: a warning about a lost record is not chatter.
    if ctx.library_outcome.status == "failed":
        ctx.state.err_console.print(
            warn("warning:"),
            Text(
                f"{ctx.library_outcome.code}: the run's evidence record was not stored in the "
                "library; the run's result is unchanged."
            ),
        )


def _put(path: Path, data: bytes) -> None:
    """The one atomic write of this module: an attempt file, and its later replacement of the
    live file."""
    write_local_target(path, data, WriteMode.REPLACE)


def _blocked(final: Path) -> SafeText | None:
    """The writer's own refusal text when `final` is a folder, which a later replace would hit."""
    if not final.is_dir():
        return None
    try:
        _put(final, b"")
    except AtomicWriteError as exc:
        return atomic_write_text(exc.code, exc.errno)
    return None


def _replace(ctx: RunContext, attempt: Path, final: Path) -> None:
    """Replace one live file with its attempt. A failure is the typed refusal: exit 3 on the tail
    route (`--chunked`, a fixed folder), and one cleanup warning inside the strict stage."""
    failed = None
    try:
        _put(final, attempt.read_bytes())
    except AtomicWriteError as exc:
        failed = atomic_write_text(exc.code, exc.errno)
    if failed is None:
        return
    if final == ctx.integrity_out:
        raise IntegrityWriteRefusal(failed, code=INTEGRITY_WRITE_FAILED)
    raise EvidenceWriteRefusal(failed)


def discard_attempts(ctx: RunContext) -> None:
    """Remove the attempt files that remain. Live files are never touched."""
    leftover, ctx._attempts[:] = list(ctx._attempts), []
    for attempt, _final in leftover:
        with contextlib.suppress(OSError):
            attempt.unlink()


def _record_skipped(ctx: RunContext) -> None:
    from decoy.cli.library import StoreOutcome

    if ctx.library_outcome is None or ctx.library_outcome.status != "failed":
        ctx.library_outcome = StoreOutcome("skipped")
