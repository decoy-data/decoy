"""The delivery step of `decoy run`: open the sink, decide, deliver, and project the receipt.

The sink lives in `cli/io`, which never imports `cli/run`; this module builds the one
`DeliveryHooks` value that carries the run-side work (evidence, warnings) across.
"""

from __future__ import annotations

import contextlib
from typing import TYPE_CHECKING

from rich.text import Text

from decoy._atomic import ATOMIC_WRITE_FAILED
from decoy._safe_messages import atomic_write_text, token_text
from decoy.cli.exit_codes import EXIT_FINDINGS, EXIT_OK, outcome_word
from decoy.cli.io import (
    INTEGRITY_WRITE_FAILED,
    VAULT_KEPT,
    DeliveryHooks,
    DeliverySink,
    LayoutWarning,
    Phrase,
    ReportDestination,
    SideFile,
    SideFileBusy,
    SideFileUnwritable,
    deliverable,
    engine_report,
    replaces_final,
    table_records,
    write_run_report,
)
from decoy.cli.run import _evidence
from decoy.cli.run._context import (
    CLEANUP_CODE,
    CLEANUP_TEXT,
    DELIVERY_SIDE_FILE_BUSY,
    DeliveryRefusal,
    Disclosure,
    IntegrityWriteRefusal,
    RunContext,
    cleanup_noted,
    delivery_withheld,
    sample_discarded,
    select_disclosure,
    shown_published,
)
from decoy.ui.output import OutputMode
from decoy.ui.theme import warn

_ROLLED_BACK_TEXT = (
    "an earlier run stopped part way through delivering to this folder; its files were put back."
)
_REPORT_CODE = "post_scan_report_write_failed"
_REPORT_TEXT = "the post-scan report could not be published."

if TYPE_CHECKING:
    from decoy._safe_messages import SafeText


def show_layout_warning(ctx: RunContext, item: LayoutWarning) -> None:
    """One warning of the layout or the sink. That this run is not the latest goes with the run's
    own warnings, so `--json` carries it and the summary prints it once; the rest go to stderr."""
    from decoy_engine.reasons.decoy import DELIVERY_POINTER_MOVED

    if item.code == DELIVERY_POINTER_MOVED:
        ctx.add_cli_warning(item.code, item.message)
        return
    kept = item.code == VAULT_KEPT.code  # it needs an answer: said in every mode, and in --json
    if kept:
        ctx.add_cli_warning(item.code, item.message)
    if kept or ctx.state.mode is not OutputMode.quiet:
        ctx.state.err_console.print(warn("warning:"), Text(f"{item.code}: {item.message}"))


def open_sink(ctx: RunContext) -> DeliverySink:
    """Open the sink after the layout exists and before the first write."""
    assert ctx.layout is not None
    hooks = DeliveryHooks(
        write_attempts=lambda staged: _evidence.write_attempts(ctx, staged),
        publish_attempts=lambda: _evidence.publish_attempts(ctx, completed_disclosure(ctx)),
        discard_attempts=lambda: _evidence.discard_attempts(ctx),
        show_warning=lambda item: show_layout_warning(ctx, item),
        integrity_out=ctx.integrity_out,
        side_files=side_files(ctx),
        pipeline_sha256=ctx.config_sha256,
    )
    sink = DeliverySink.open(ctx.layout, ctx.config_dict, hooks, ctx.invocation_id)
    _surface_recovery(ctx, sink.recovery, sink.journal_mismatch)
    return sink


def _surface_recovery(ctx: RunContext, recovery: str, mismatch: bool) -> None:
    from decoy_engine.reasons.decoy import DELIVERY_ROLLED_BACK, PUBLICATION_FAILED
    from decoy_engine.safe_output import SafeText

    if recovery == "refused":
        if mismatch:
            text = SafeText.const(
                "the output folder holds a batch journal for files that are no longer the ones it "
                "names; nothing was changed. Check the folder, then delete .decoy-batch.journal."
            )
        else:
            text = SafeText.const(
                "the output folder holds a batch journal this version cannot read; nothing was "
                "changed."
            )
        raise DeliveryRefusal(text, code=PUBLICATION_FAILED)
    if recovery == "rolled_back":
        ctx.add_cli_warning(DELIVERY_ROLLED_BACK, _ROLLED_BACK_TEXT)


def side_files(ctx: RunContext) -> tuple[SideFile, ...]:
    """The vault and evidence files this run publishes, each with its writer's link policy."""
    found = []
    if ctx.evidence_out is not None:
        found.append(
            SideFile(ctx.evidence_out, follow_final=not replaces_final(Phrase.EVIDENCE_OUT))
        )
    if ctx.vault_writer is not None:
        found.append(SideFile(ctx.vault, follow_final=not replaces_final(Phrase.VAULT)))
    return tuple(found)


def _enforced(ctx: RunContext) -> bool:
    """`--check-output-enforce` with failed checks: the one expression of that decision."""
    return bool(
        ctx.check_output_enforce and (ctx._report_quality_metrics or {}).get("failed_checks")
    )


def blocking_failed(ctx: RunContext) -> bool:
    """Whether the run exits 4: `--check-output-enforce` with failed checks, or a delivery the
    sink withheld for the post-scan rule. The one place the decision is made."""
    return _enforced(ctx) or _withheld(ctx)


def completed_outcome(ctx: RunContext) -> str:
    """The one word for a completed run, `ok` or `findings`: the card and the envelope say it,
    and a notification is to be told it."""
    return outcome_word(EXIT_FINDINGS if blocking_failed(ctx) else EXIT_OK)


def completed_disclosure(ctx: RunContext) -> Disclosure:
    """The disclosure of a run that completed without an exception: restricted when it exits 4.
    Read where an output is announced or stored, so no output waits for the final render."""
    return select_disclosure(failed=False, blocking_failed=blocking_failed(ctx))


def _withheld(ctx: RunContext) -> bool:
    return delivery_withheld(ctx)


def shown_tables(ctx: RunContext) -> list[dict]:
    """The table records both renderers show. On the strict route a path is kept only for a
    table of a run whose recorded receipt is `delivered`: nothing, an uncertain receipt and a
    missing receipt show no path, however the run got out (the one projection)."""
    shown = shown_published(ctx)
    if sample_discarded(ctx):
        return [{**r, "path": None} for r in ctx._table_records]
    if ctx._sink is None or ctx._sink.mode != "strict":
        return ctx._table_records
    return [
        {**r, "path": str(shown[r["name"]]) if r["name"] in shown else None}
        for r in ctx._table_records
    ]


def shown_quality(ctx: RunContext) -> dict:
    """The quality metrics a renderer may show. A discarded sample shows an allowlist: the code
    of each failed check and nothing else. A check message, the quality summary, the plan and the
    fidelity reports can quote a source value, and the rows they describe are gone."""
    metrics = ctx._report_quality_metrics or {}
    if not sample_discarded(ctx):
        return metrics
    codes = [c.get("code") for c in metrics.get("failed_checks") or [] if isinstance(c, dict)]
    return {"failed_checks": [{"code": c} for c in codes if isinstance(c, str)]}


def shown_report(ctx: RunContext) -> ReportDestination | None:
    """The post-scan report both renderers show (its path when ordinary, its lookup when
    restricted): where it really is, or none."""
    staged = ctx._post_scan_file
    if staged is not None and staged.path in ctx._unpublished:
        return None
    sink = ctx._sink
    if sample_discarded(ctx):
        return None
    if sink is None:
        return staged
    if sink.mode != "strict":
        return ctx._report_published  # recorded when its write returned, not guessed from a path
    return sink.report_location(staged)


def report_unpublished(ctx: RunContext, receipt_state: str) -> bool:
    """True when the run delivered but its `--integrity-out` report never went live."""
    return (
        receipt_state == "delivered"
        and ctx.integrity_out is not None
        and ctx.integrity_out in ctx._unpublished
    )


def note_cleanup(ctx: RunContext) -> None:
    """Record the one `delivery_cleanup_incomplete` warning, however many steps failed."""
    if not any(w["code"] == CLEANUP_CODE for w in ctx._cli_warnings):
        ctx.add_cli_warning(CLEANUP_CODE, CLEANUP_TEXT)


def release_target(ctx: RunContext) -> None:
    """Close the engine sink if the engine never did (Ctrl-C on a route that skips its abort)."""
    target = ctx._target_sink
    if target is not None:
        with contextlib.suppress(Exception):
            target.release()


def show_cleanup(ctx: RunContext) -> None:
    """The one stderr line for a cleanup that left something behind, whatever way the run ended.

    Stderr only, so `--quiet` keeps an empty stdout; `--json` carries it as a record instead.
    Never raises: it runs in a `finally`.
    """
    if ctx.state.mode is OutputMode.json or not cleanup_noted(ctx):
        return
    with contextlib.suppress(Exception):
        ctx.state.err_console.print(warn("warning:"), CLEANUP_TEXT, markup=False, soft_wrap=True)


def _report_missing(ctx: RunContext) -> bool:
    """Whether the post-scan gate applies and the run has no report to show for it.

    The gate applies when the config declares a relationship or asks for `post_scan.integrity`
    (the engine's one predicate). The report is not written unless `post_scan.integrity` asks, so
    a relationship-only run is judged by the engine's own metrics. A chunked run never runs the
    key check: `--chunked` refuses integrity and warns for a relationship (slice CR)."""
    from decoy_engine.config import post_scan_gate_applies

    if ctx.chunked or not post_scan_gate_applies(ctx.config_dict) or ctx._post_scan is not None:
        return False
    metrics = ctx._execution.quality_metrics if ctx._execution is not None else {}
    return engine_report(metrics) is None


def _gate_withholds(ctx: RunContext) -> bool:
    """W2: an applicable post-scan with no report, or an enforced failure, delivers nothing.

    An enforced failure withholds only in a project run folder. A fixed folder keeps its output
    and exits with the findings code, as documented for `--check-output-enforce`. A sample is the
    exception: its blocked rows must not stay in scratch, so it withholds too."""
    missing = _report_missing(ctx)
    sink = ctx._sink
    run_folder = sink is not None and sink.kind.value == "run_folder"
    return missing or (_enforced(ctx) and (run_folder or ctx.sample is not None))


def _stage_report(ctx: RunContext, sink: DeliverySink) -> None:
    """The implicit post-scan report: a member of the run folder, or the placed file."""
    if ctx._post_scan is None or ctx._post_scan_file is None:
        return

    def write(where: ReportDestination, *, create_only: bool = False) -> SafeText | None:
        return write_run_report(ctx._post_scan, where, ctx.config_sha256, create_only=create_only)

    if ctx.integrity_out is not None:
        sink.keep_report(write)  # the attempt file carries it when the run delivers
        return

    failed = sink.stage_report(ctx._post_scan_file, write)
    if failed is not None:
        raise IntegrityWriteRefusal(failed, code=INTEGRITY_WRITE_FAILED)


def _not_delivered(sink: DeliverySink, cause: SafeText) -> SafeText:
    """The refusal of a publication that failed. It does not say "nothing" beside a kept vault
    or after a roll-back that is not whole."""
    from decoy_engine.safe_output import SafeText

    if sink.vault_kept:
        return SafeText.literal_template(
            "the output may be incomplete; the vault was kept ({cause}).", texts={"cause": cause}
        )
    if sink.incomplete:
        return SafeText.literal_template(
            "the output may be incomplete ({cause}).", texts={"cause": cause}
        )
    return SafeText.literal_template(
        "nothing was delivered ({cause}); the previous run stays current.", texts={"cause": cause}
    )


def deliver(ctx: RunContext) -> None:
    """End of the plain branch: decide, deliver and project what the receipt says."""
    from decoy_engine.delivery import plan_delivery
    from decoy_engine.publication import StageDecision
    from decoy_engine.reasons.decoy import DELIVERY_POINTER_MOVED
    from decoy_engine.safe_output import SafeText

    sink = ctx._sink
    assert sink is not None
    # Settled first: staging the report can fail, and a sample must still read as blocked.
    withhold = _gate_withholds(ctx)
    sink.withheld = withhold
    # A blocked sample publishes no report: its scratch folder is about to be removed.
    if sink.mode == "strict" and not (withhold and ctx.sample is not None):
        _stage_report(ctx, sink)
    plan = plan_delivery(ctx.config_dict, deliverable(ctx.config_dict))
    sink.decision = plan
    delivered = frozenset(n for n, t in plan.tables.items() if t.state == "delivered")
    written = frozenset(sink.final_paths())
    decision = StageDecision(
        plan.deliver and not withhold, frozenset() if withhold else delivered | written
    )
    # A pass-through run publishes (or drops) its staged files only now that the rule has decided.
    sink.publish_staged(
        ctx._published, ctx.config_dict.get("targets") or (), publish=decision.deliver
    )
    if ctx._ev_row_counts is not None:  # the paths of a pass-through run exist only now
        ctx._table_records = table_records(ctx._ev_row_counts, sink.final_paths() or ctx._published)
    busy = False
    unwritable: SideFileUnwritable | None = None
    try:
        receipt = sink.deliver(decision, ctx._published)
    except SideFileBusy:
        busy = True
    except SideFileUnwritable as exc:
        unwritable = exc
    if unwritable is not None:
        cause = atomic_write_text(ATOMIC_WRITE_FAILED, unwritable.errno)
        raise DeliveryRefusal(
            SafeText.literal_template(
                "the vault or evidence file cannot be written ({cause}); nothing was delivered.",
                texts={"cause": cause},
            ),
            code=ATOMIC_WRITE_FAILED,
        )
    if busy:
        # Raised outside the handler, so the refusal carries no context.
        raise DeliveryRefusal(
            SafeText.const(
                "another run holds the vault or evidence file this run would publish; nothing "
                "was delivered."
            ),
            code=DELIVERY_SIDE_FILE_BUSY,
        )
    if sink.report_failed or report_unpublished(ctx, receipt.state):
        ctx.add_cli_warning(_REPORT_CODE, _REPORT_TEXT)
    if sink.cleanup_failed or ctx._cleanup_incomplete:
        note_cleanup(ctx)
    if receipt.state == "nothing" and decision.deliver:
        cause = None if receipt.cause is None else str(receipt.cause)
        shown = token_text(cause) if cause else SafeText.const("no cause reported")
        raise DeliveryRefusal(
            SafeText.literal_template(
                "nothing was delivered ({cause}); LATEST was changed by something other than a "
                "Decoy run.",
                texts={"cause": shown},
            )
            if cause == DELIVERY_POINTER_MOVED
            else _not_delivered(sink, shown),
            code=cause,
        )
