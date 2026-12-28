"""The run-start pre-scan of `decoy run`: scan the declared sources, then judge the coverage.

`check_pre_scan` is the core. It holds no `RunContext`, prints nothing, raises no route error and
takes no mode flag, so `decoy run` (`run_pre_scan`) and `decoy.mask` call the same step. The scan
is `scan_descriptors`, the one CLI caller of the engine scan; the coverage rule is the engine's
`evaluate_pre_scan`. A finding names a table, a column and the detector sources, never a value.

Only the scan can raise inside the core. A model, capacity or gate refusal keeps its own exit;
any other failure becomes `PreScanFailedError`, raised after the `except` block closes so the
error carries no cause or context (an engine message can quote a cell).
"""

from dataclasses import dataclass, replace
from pathlib import Path
from typing import Protocol

from decoy.cli.run._context import RunContext
from decoy.ui.output import ErrorContext, OutputMode, error_context, plain_record
from decoy.ui.records import name, word
from decoy.ui.theme import warn


class PreScanFindingView(Protocol):
    """The fields of the engine's `PreScanFinding` this package reads."""

    table: str
    column: str
    sources: tuple[str, ...]
    partial: bool


class PreScanVerdictView(Protocol):
    """The fields of the engine's `PreScanVerdict` this package reads."""

    status: str
    findings: tuple[PreScanFindingView, ...]
    detectors: tuple[str, ...]
    tables_scanned: tuple[str, ...]
    blocking: bool


_DRIFT_TEXT = (
    "scan_baseline.on_drift is set, but this run does not compare the scan with the baseline yet."
)


@dataclass(frozen=True)
class PreScanModelRefused:
    """A requested model cannot run here. `status` is the engine's `ModelStatus`."""

    status: object


def _pass_through() -> tuple[type[BaseException], ...]:
    """Failures of the scan that keep their own exit: a model (1), memory (5) and the gate's."""
    from decoy_engine import ModelUnavailableError

    from decoy.cli.io import scan_gate_refusals

    return (ModelUnavailableError, MemoryError, *scan_gate_refusals())


def _capacity_refusal(exc: BaseException) -> bool:
    from decoy_engine import DecoyError

    from decoy.cli.gate import capacity_codes

    return isinstance(exc, DecoyError) and getattr(exc, "code", None) in capacity_codes()


# Class names the engine's table scan keeps when it wraps a failure (`ScanSourceError.cause_class`).
_CAPACITY_CLASSES = frozenset({"MemoryError", "ArrowMemoryError", "ArrowCapacityError"})


def _scan(
    config_dict: dict, base_dir: Path, names: list[str], policy: object
) -> tuple[dict, list[str]]:
    """The scan core, and the tables whose scanned column names are not the run's own.

    The persisted core names the columns of a header that looks like data by position
    (`c0`, `c1`), so a rule would be matched to the wrong column by name. A table is judged only
    when its core names equal the names the scan read; any other table is left out of the core.
    """
    from decoy.cli.io import scan_prepared_sources
    from decoy.cli.scanning import DEFAULT_SCAN_ROWS, scan_descriptors

    prepared = scan_prepared_sources(config_dict, base_dir=base_dir, tables=names)
    # The integrity pass and the row total would both read past the head.
    run = scan_descriptors(
        prepared,
        rows=DEFAULT_SCAN_ROWS,
        strategy="head",
        pre_scan=policy,
        integrity=False,
        count_rows=False,
    )
    real = {t.name: [f.name for f in t.profile.fields] for t in run.result.tables}
    core = run.core
    unmatched = [
        t["name"] for t in core["tables"] if real.get(t["name"]) != [f["name"] for f in t["fields"]]
    ]
    core["tables"] = [t for t in core["tables"] if t["name"] not in unmatched]
    return core, unmatched


def check_pre_scan(
    config_dict: dict, base_dir: Path
) -> PreScanVerdictView | PreScanModelRefused | None:
    """The pre-scan verdict of a validated config, `PreScanModelRefused`, or None.

    None means no `pre_scan` block: nothing is scanned. Without a mask table the verdict is
    `passed` and no source is touched.
    """
    from decoy_engine import classify_table_kinds, parse_pipeline_config
    from decoy_engine.profiling import PreScanFailedError, evaluate_pre_scan

    from decoy.cli.io import load_detector_set, pre_scan_models

    models = pre_scan_models(config_dict)
    if models is None:
        return None
    _, refused = load_detector_set(*models)
    if refused is not None:
        return PreScanModelRefused(refused)
    names = sorted(n for n, kind in classify_table_kinds(config_dict).items() if kind == "mask")
    if not names:
        return evaluate_pre_scan(config_dict, {"tables": []})
    policy = parse_pipeline_config(config_dict).pre_scan
    scanned: tuple[dict, list[str]] | None = None
    failed = capacity = False
    try:
        scanned = _scan(config_dict, base_dir, names, policy)
    except _pass_through():
        raise
    except Exception as exc:
        if _capacity_refusal(exc):
            raise
        # The engine wraps a failure as `ScanSourceError` with the class name only.
        capacity = getattr(exc, "cause_class", None) in _CAPACITY_CLASSES
        failed = True
    if capacity:
        raise MemoryError
    if failed or scanned is None:
        raise PreScanFailedError()
    core, unmatched = scanned
    verdict = evaluate_pre_scan(config_dict, core)
    # Fail closed: a table whose names cannot be matched is never judged covered, whatever
    # `on_findings` says. Its finding names the table only (a data-like header is a value).
    return replace(verdict, status="failed") if unmatched else verdict


def pre_scan_record(verdict: PreScanVerdictView) -> ErrorContext:
    """The `pre_scan` member, classified once: both output modes project this record."""
    return error_context(
        status=word(verdict.status),
        detectors=[word(d) for d in verdict.detectors],
        tables_scanned=[name(t) for t in verdict.tables_scanned],
        findings=[
            error_context(
                table=name(f.table),
                column=name(f.column),
                sources=[word(s) for s in f.sources],
                partial=f.partial,
            )
            for f in verdict.findings
        ],
    )


def pre_scan_member(verdict: PreScanVerdictView) -> dict:
    """The `pre_scan` member of `--json`: the one record, as an ordinary document shows it."""
    return plain_record(pre_scan_record(verdict))


def finding_line(finding: PreScanFindingView) -> str:
    """One stderr line for an uncovered column, from names only."""
    if finding.sources == ("not_scanned",):
        return f"pre-scan: {finding.table} was not scanned"
    sources = ", ".join(finding.sources)
    return (
        f"pre-scan: {finding.table}.{finding.column} looks like PII ({sources}) and is not masked"
    )


def _note_drift(ctx: RunContext) -> None:
    baseline = ctx.config_dict.get("scan_baseline")
    if isinstance(baseline, dict) and baseline.get("on_drift") is not None:
        from decoy_engine.reasons.warning import DRIFT_NOT_CHECKED

        ctx.add_cli_warning(DRIFT_NOT_CHECKED, _DRIFT_TEXT)


def run_pre_scan(ctx: RunContext) -> None:
    """The run-start step of `decoy run`: scan, record the check, print each finding, and stop
    under `on_findings: fail`. Ends no run itself: it raises typed errors."""
    from decoy_engine.profiling import PreScanBlockedError

    from decoy.cli.gate import PreRunCheckError, model_finding

    _note_drift(ctx)
    outcome = check_pre_scan(ctx.config_dict, ctx.config.parent)
    if outcome is None:
        return
    if isinstance(outcome, PreScanModelRefused):
        raise PreRunCheckError.from_findings([model_finding(outcome.status, "pre_scan")])
    ctx._pre_scan = outcome
    ctx._pre_checks = (outcome.to_check(),)
    if ctx.state.mode is not OutputMode.quiet:
        for finding in outcome.findings:
            ctx.state.err_console.print(warn("warning:"), finding_line(finding), markup=False)
    if outcome.blocking:
        raise PreScanBlockedError(outcome)
