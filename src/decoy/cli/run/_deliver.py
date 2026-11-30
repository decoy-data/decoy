"""The delivery step of `decoy run`: open the sink, decide, deliver, and project the receipt.

The sink lives in `cli/io`, which never imports `cli/run`; this module builds the one
`DeliveryHooks` value that carries the run-side work (evidence, warnings) across.
"""

from __future__ import annotations

from pathlib import Path

from rich.text import Text

from decoy.cli.io import (
    INTEGRITY_WRITE_FAILED,
    DeliveryHooks,
    DeliverySink,
    LayoutWarning,
    SideFile,
    SideFileBusy,
    engine_report,
    replaces_final,
    write_run_report,
)
from decoy.cli.run import _evidence
from decoy.cli.run._context import (
    DELIVERY_SIDE_FILE_BUSY,
    DeliveryRefusal,
    IntegrityWriteRefusal,
    RunContext,
    delivery_withheld,
    sample_discarded,
    shown_published,
)
from decoy.ui.output import OutputMode
from decoy.ui.theme import warn

_BUSY_TEXT = (
    "another run holds the vault or evidence file this run would publish; nothing was delivered."
)
_JOURNAL_TEXT = (
    "the output folder holds a batch journal this version cannot read; nothing was changed."
)
_MISMATCH_TEXT = (
    "the output folder holds a batch journal for files that are no longer the ones it names; "
    "nothing was changed. Check the folder, then delete .decoy-batch.journal."
)
_FAILED_TEXT = (
    "the output folder holds a batch journal that could not be applied (another run holds the "
    "folder, or a restore failed); this run wrote nothing. Run again, or check the folder."
)
_ROLLED_BACK_TEXT = (
    "an earlier run stopped part way through delivering to this folder; its files were put back."
)
_REPORT_CODE = "post_scan_report_write_failed"
_REPORT_TEXT = "the post-scan report could not be published."
_CLEANUP_CODE = "delivery_cleanup_incomplete"
_CLEANUP_TEXT = (
    "delivery finished, but cleaning up after it did not: a temporary file may remain beside "
    "the outputs."
)


def _show(ctx: RunContext, item: LayoutWarning) -> None:
    if ctx.state.mode is not OutputMode.quiet:
        ctx.state.err_console.print(warn("warning:"), Text(f"{item.code}: {item.message}"))


def open_sink(ctx: RunContext) -> DeliverySink:
    """Open the sink after the layout exists and before the first write."""
    assert ctx.layout is not None
    hooks = DeliveryHooks(
        write_attempts=lambda staged: _evidence.write_attempts(ctx, staged),
        publish_attempts=lambda: _evidence.publish_attempts(ctx),
        discard_attempts=lambda: _evidence.discard_attempts(ctx),
        show_warning=lambda item: _show(ctx, item),
        integrity_out=ctx.integrity_out,
        side_files=side_files(ctx),
    )
    sink = DeliverySink.open(ctx.layout, ctx.config_dict, hooks, ctx.invocation_id)
    _surface_recovery(ctx, sink.recovery, sink.journal_mismatch)
    return sink


def recover_for_chunked(ctx: RunContext) -> None:
    """The chunked route writes its own files, not through the batch: a journal left by a
    crashed batch run is recovered or refused first, as `open_sink` does."""
    assert ctx.layout is not None
    _surface_recovery(ctx, *DeliverySink.recover_fixed_folder(ctx.layout, ctx.config_dict))


def _surface_recovery(ctx: RunContext, recovery: str, mismatch: bool) -> None:
    from decoy_engine.reasons.decoy import DELIVERY_ROLLED_BACK, PUBLICATION_FAILED

    if recovery == "failed":
        raise DeliveryRefusal(_FAILED_TEXT, code=PUBLICATION_FAILED)
    if recovery == "refused":
        text = _MISMATCH_TEXT if mismatch else _JOURNAL_TEXT
        raise DeliveryRefusal(text, code=PUBLICATION_FAILED)
    if recovery == "rolled_back":
        ctx.add_cli_warning(DELIVERY_ROLLED_BACK, _ROLLED_BACK_TEXT)


def side_files(ctx: RunContext) -> tuple[SideFile, ...]:
    """The vault and evidence files this run publishes, each with its writer's link policy."""
    found = []
    if ctx.evidence_out is not None:
        found.append(SideFile(ctx.evidence_out, follow_final=not replaces_final("--evidence-out")))
    if ctx.vault_writer is not None:
        found.append(SideFile(ctx.vault, follow_final=not replaces_final("--vault")))
    return tuple(found)


def _enforced(ctx: RunContext) -> bool:
    """`--post-validate-enforce` with failed checks: the one expression of that decision."""
    return bool(
        ctx.post_validate_enforce and (ctx._report_quality_metrics or {}).get("failed_checks")
    )


def blocking_failed(ctx: RunContext) -> bool:
    """Whether the run exits 4: `--post-validate-enforce` with failed checks, or a delivery the
    sink withheld for the post-scan rule. The one place the decision is made."""
    return _enforced(ctx) or _withheld(ctx)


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


def shown_report(ctx: RunContext) -> Path | None:
    """The post-scan report path both renderers show: where it really is, or none."""
    if ctx._post_scan_file in ctx._unpublished:
        return None
    sink = ctx._sink
    if sample_discarded(ctx):
        return None
    return ctx._post_scan_file if sink is None else sink.report_location(ctx._post_scan_file)


def report_unpublished(ctx: RunContext, receipt_state: str) -> bool:
    """True when the run delivered but its `--integrity-out` report never went live."""
    return (
        receipt_state == "delivered"
        and ctx.integrity_out is not None
        and ctx.integrity_out in ctx._unpublished
    )


def note_cleanup(ctx: RunContext) -> None:
    """Record the one `delivery_cleanup_incomplete` warning, however many steps failed."""
    if not any(w["code"] == _CLEANUP_CODE for w in ctx._cli_warnings):
        ctx.add_cli_warning(_CLEANUP_CODE, _CLEANUP_TEXT)


def _report_missing(ctx: RunContext) -> bool:
    """Whether the post-scan gate applies and the run has no report to show for it.

    A run asks for the report with `post_scan.integrity`. A sample is stricter: the engine's own
    gate predicate also applies for a relationship, so a relationship-only config whose run came
    back with no report is blocked too, and the report is looked for in the engine's metrics
    because it is not written unless `post_scan.integrity` asks (until DELIV C5 gives every plain
    run this predicate)."""
    from decoy_engine.config import post_scan_gate_applies, post_scan_integrity_requested

    if ctx.sample is None:
        return post_scan_integrity_requested(ctx.config_dict) and ctx._post_scan is None
    if not post_scan_gate_applies(ctx.config_dict) or ctx._post_scan is not None:
        return False
    metrics = ctx._execution.quality_metrics if ctx._execution is not None else {}
    return engine_report(metrics) is None


def _gate_withholds(ctx: RunContext) -> bool:
    """W2: an applicable post-scan with no report, or an enforced failure, delivers nothing.

    An enforced failure withholds only in a project run folder. A fixed folder keeps its output
    and exits with the findings code, as documented for `--post-validate-enforce`. A sample is the
    exception: its blocked rows must not stay in scratch, so it withholds too."""
    missing = _report_missing(ctx)
    sink = ctx._sink
    run_folder = sink is not None and sink.kind.value == "run_folder"
    return missing or (_enforced(ctx) and (run_folder or ctx.sample is not None))


# The target types `plan_delivery` gives a state to. The engine keeps the set private, so a
# guard test compares this copy with the engine's.
DELIVERABLE_TYPES = frozenset({"file", "s3", "gcs"})


def _deliverable(config: dict) -> dict[str, None]:
    """The tables `plan_delivery` expects an outcome for, each one a success."""
    names = {t["name"] for t in config.get("tables") or []}
    targets = config.get("targets") or {}
    return {
        n: None for n, t in targets.items() if n in names and t.get("type") in DELIVERABLE_TYPES
    }


def _stage_report(ctx: RunContext, sink: DeliverySink) -> None:
    """The implicit post-scan report: a member of the run folder, or the placed file."""
    if ctx._post_scan is None or ctx._post_scan_file is None:
        return

    def write(path: Path, *, create_only: bool = False) -> str | None:
        return write_run_report(ctx._post_scan, path, ctx.config_sha256, create_only=create_only)

    if ctx.integrity_out is not None:
        sink.keep_report(write)  # the attempt file carries it when the run delivers
        return

    failed = sink.stage_report(ctx._post_scan_file, write)
    if failed is not None:
        raise IntegrityWriteRefusal(failed, code=INTEGRITY_WRITE_FAILED)


def deliver(ctx: RunContext) -> None:
    """End of the plain branch: decide, deliver and project what the receipt says."""
    from decoy_engine.delivery import plan_delivery
    from decoy_engine.publication import StageDecision

    sink = ctx._sink
    assert sink is not None
    # Settled first: staging the report can fail, and a sample must still read as blocked.
    withhold = _gate_withholds(ctx)
    sink.withheld = withhold
    # A blocked sample publishes no report: its scratch folder is about to be removed.
    if sink.mode == "strict" and not (withhold and ctx.sample is not None):
        _stage_report(ctx, sink)
    plan = plan_delivery(ctx.config_dict, _deliverable(ctx.config_dict))
    sink.decision = plan
    delivered = frozenset(n for n, t in plan.tables.items() if t.state == "delivered")
    written = frozenset(sink.final_paths())
    decision = StageDecision(
        plan.deliver and not withhold, frozenset() if withhold else delivered | written
    )
    busy = False
    try:
        receipt = sink.deliver(decision, ctx._published)
    except SideFileBusy:
        busy = True
    if busy:
        # Raised outside the handler, so the refusal carries no context.
        raise DeliveryRefusal(_BUSY_TEXT, code=DELIVERY_SIDE_FILE_BUSY)
    if sink.report_failed or report_unpublished(ctx, receipt.state):
        ctx.add_cli_warning(_REPORT_CODE, _REPORT_TEXT)
    if sink.cleanup_failed or ctx._cleanup_incomplete:
        note_cleanup(ctx)
    if receipt.state == "nothing" and decision.deliver:
        cause = None if receipt.cause is None else str(receipt.cause)
        raise DeliveryRefusal(
            f"nothing was delivered ({cause or 'no cause reported'}); the previous run stays current.",
            code=cause,
        )
