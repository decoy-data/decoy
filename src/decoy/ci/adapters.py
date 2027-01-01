"""Thin adapters from Decoy's EXISTING check results to value-free `CheckOutcome`s.

Nothing here re-implements a check. Each adapter calls the same seam the direct command
uses (`validate.run_gate`, the engine's `diff_scan_documents`, `evidence.verify_manifest_issues`),
keeps only codes, severities, counts and logical paths from the result, and discards the
raw prose before the report boundary. Any exception becomes a `failed` check with a fixed
reason; its text goes to the unsafe debug sink and nowhere else.
"""

from __future__ import annotations

from functools import cache
from pathlib import Path
from typing import TYPE_CHECKING

from decoy._source_positions import Position
from decoy.ci.contracts import (
    CheckOutcome,
    DriftCheck,
    EvidenceCheck,
    PipelineRef,
    RegressionRef,
    ReportNote,
    SafeFinding,
    SourceLocation,
)
from decoy.ci.debug import DebugSink
from decoy.ci.manifest import LoadedManifest
from decoy.ci.rule_codes import EVIDENCE_KINDS, rule_code, validation_codes
from decoy.cli.exit_codes import (
    EXIT_CAPACITY,
    EXIT_FINDINGS,
    EXIT_INPUT,
    EXIT_OK,
    EXIT_RUNTIME,
    EXIT_WARNINGS,
)

if TYPE_CHECKING:
    from decoy_engine.profiling import TableDiff


@cache
def allowed_rule_codes() -> frozenset[str]:
    """Every code a validation finding's rule_id may carry: the gate's own and the rest."""
    from decoy.cli.gate import gate_finding_codes

    return validation_codes() | gate_finding_codes()


def _source_location(rel: str, position: Position | None) -> SourceLocation | None:
    """The report's location for a file-relative `Position`; a file-level one has no region."""
    if position is None:
        return None
    return SourceLocation(
        uri=rel,
        start_line=position.line,
        start_column=position.column,
        end_line=position.end_line,
        end_column=position.end_column,
    )


def failed(check_id: str, kind: str, sink: DebugSink) -> CheckOutcome:
    sink.add_exception(f"{check_id}")
    return CheckOutcome.create(
        id=check_id,
        kind=kind,
        status="failed",
        reason_code="ci.check_runtime_failure",
        exit_code=EXIT_RUNTIME,
    )


def refused(check_id: str, kind: str, reason: str) -> CheckOutcome:
    return CheckOutcome.create(
        id=check_id, kind=kind, status="refused", reason_code=reason, exit_code=EXIT_INPUT
    )


def not_applicable(check_id: str, kind: str) -> CheckOutcome:
    return CheckOutcome.create(
        id=check_id,
        kind=kind,
        status="noop",
        reason_code="ci.precommit_not_applicable",
        exit_code=EXIT_OK,
    )


# ---------------------------------------------------------------------------
# Validation (full / config) over the existing pre-run gate
# ---------------------------------------------------------------------------


def validation_outcome(
    loaded: LoadedManifest,
    ref: PipelineRef,
    *,
    mode: str,
    fail_on_warning: bool,
    sink: DebugSink,
) -> CheckOutcome:
    check_id = f"validation.{ref.id}"
    try:
        from decoy.cli.gate import gate_exit_code, run_config_gate, run_gate

        path = loaded.resolve(ref.path)
        rel = loaded.repo_relative(path)
        if rel is None or not path.is_file():
            return refused(check_id, "validation", "ci.input_missing")
        # The gate loads the file once and gives each finding its own position.
        result = run_config_gate(path) if mode == "config" else run_gate(path)
        findings: list[SafeFinding] = []
        for item in result.findings:
            logical = item.logical_path or item.lookup_text
            findings.append(
                SafeFinding.create(
                    rule_id=f"validate.{rule_code(item.code, allowed_rule_codes())}",
                    level="error" if item.severity == "error" else "warning",
                    safe_message_id=(
                        "ci.validation_failed"
                        if item.severity == "error"
                        else "ci.validation_warning"
                    ),
                    check_id=check_id,
                    location=_source_location(rel, item.position),
                    logical_path=logical,
                    artifact_path=rel,
                )
            )
        code = gate_exit_code(result, fail_on_warning)
        if code == EXIT_CAPACITY:
            status, reason = "refused", "ci.capacity_refused"
        elif code in (EXIT_INPUT, EXIT_WARNINGS):
            status, reason = "findings", None
        else:
            status, reason = "ok", None
        return CheckOutcome.create(
            id=check_id,
            kind="validation",
            status=status,
            reason_code=reason,
            findings=findings,
            exit_code=code,
        )
    except Exception:
        return failed(check_id, "validation", sink)


# ---------------------------------------------------------------------------
# Drift (saved scans) over the existing categorizer
# ---------------------------------------------------------------------------


_DRIFT_RULES = (
    ("drift.pii_bucket_increased", "ci.drift_pii_bucket_increased", "pii_increased"),
    ("drift.new_high_pii_field", "ci.drift_new_high_pii_field", "new_high_pii"),
    ("drift.new_quasi_identifier_group", "ci.drift_new_quasi_identifier_group", "qi_added"),
)
_RISK_ROSE_NOTE = "ci.drift_risk_score_rose"


def _table_diffs(old: dict, new: dict) -> list[tuple[int | None, TableDiff]]:
    """Each compared table as (its place in the current scan from 1, its diff).

    The engine matches tables by name and refuses a repeated one. The CI rules are here: two
    one-table scans compare whatever the tables are called, scans that share no table are not
    compared, an added table is compared with an empty one, and a place is given only when the
    current scan holds several tables.
    """
    from decoy_engine.profiling import diff_scan_documents, diff_scan_tables

    if len(old["tables"]) == 1 and len(new["tables"]) == 1:
        return [(None, diff_scan_tables(old["tables"][0], new["tables"][0]))]
    matched = {diff.table: diff for diff in diff_scan_documents(old, new).tables}
    if not matched:
        raise ValueError("the two scans share no table")
    several = len(new["tables"]) > 1
    return [
        (
            place if several else None,
            matched[table["name"]] if table["name"] in matched else diff_scan_tables({}, table),
        )
        for place, table in enumerate(new["tables"], start=1)
    ]


def _drift_results(
    baseline: Path, current: Path, check_id: str, level: str, location: SourceLocation | None
) -> tuple[list[SafeFinding], list[ReportNote]]:
    """The findings and notes of two saved scans. A higher risk score alone is a note: the score
    can vary between deliveries, so it never changes the exit code."""
    # An absolute path always: the shared loader treats the literal "-" as stdin.
    from decoy.cli.io import load_scan_set

    findings: list[SafeFinding] = []
    notes: list[ReportNote] = []
    for place, diff in _table_diffs(load_scan_set(str(baseline)), load_scan_set(str(current))):
        if diff.risk_delta is not None and diff.risk_delta > 0:
            notes.append(ReportNote(_RISK_ROSE_NOTE, place, check_id))
        findings += [
            SafeFinding.create(
                rule_id=rule,
                level=level,
                safe_message_id=message,
                check_id=check_id,
                location=location,
                occurrences=len(getattr(diff, bucket)),
                table=place,
            )
            for rule, message, bucket in _DRIFT_RULES
            if getattr(diff, bucket)
        ]
    return findings, notes


def drift_outcome(loaded: LoadedManifest, check: DriftCheck, sink: DebugSink) -> CheckOutcome:
    check_id = f"drift.{check.id}"
    try:
        baseline = loaded.resolve(check.baseline)
        current = loaded.resolve(check.current)
        if not baseline.is_file() or not current.is_file():
            return refused(check_id, "drift", "ci.input_missing")
        rel = loaded.repo_relative(current)
        location = SourceLocation(uri=rel) if rel else None
        level = "error" if check.blocking else "warning"
        try:
            findings, notes = _drift_results(baseline, current, check_id, level, location)
        except (OSError, ValueError, AttributeError, TypeError, KeyError) as exc:
            sink.add(check_id, f"unreadable scan: {exc!r}")
            return refused(check_id, "drift", "ci.drift_unreadable")
        if findings and check.blocking:
            return CheckOutcome.create(
                id=check_id,
                kind="drift",
                status="findings",
                reason_code=None,
                findings=findings,
                exit_code=EXIT_FINDINGS,
                notes=notes,
            )
        return CheckOutcome.create(
            id=check_id,
            kind="drift",
            status="ok",
            reason_code=None,
            findings=findings,
            exit_code=EXIT_OK,
            notes=notes,
        )
    except Exception:
        return failed(check_id, "drift", sink)


# ---------------------------------------------------------------------------
# Evidence (cli-evidence/v1 manifests, cli-local-1 read) over the existing typed verifier
# ---------------------------------------------------------------------------


def evidence_files(path: Path) -> list[Path]:
    """The evidence manifest and every file its check hashes; the manifest alone when it
    cannot be read."""
    found = [path]
    try:
        from decoy.cli.evidence import ManifestError, read_manifest
    except (ImportError, OSError, ValueError, SyntaxError):
        return found
    try:
        read_manifest(path, seen=found.append)
    except (ManifestError, ImportError, OSError, ValueError):
        pass
    return found


def evidence_outcome(loaded: LoadedManifest, check: EvidenceCheck, sink: DebugSink) -> CheckOutcome:
    check_id = f"evidence.{check.id}"
    try:
        from decoy.cli.evidence import ManifestError, read_manifest, verify_manifest_issues

        path = loaded.resolve(check.manifest)
        try:
            # The shared reader owns every check of the file and its object; a project-relative
            # manifest reads from the marker above its own file, never the working directory or
            # DECOY_PROJECT, so the check passes from any folder.
            manifest = read_manifest(path)
            issues = verify_manifest_issues(manifest, manifest_file=path, regular_files_only=True)
        except ManifestError as exc:
            sink.add(check_id, exc.message)
            reason = "ci.input_missing" if exc.kind == "missing" else "ci.evidence_unreadable"
            return refused(check_id, "evidence", reason)
        for issue in issues:
            sink.add(check_id, issue.message)
        rel = loaded.repo_relative(path)
        from decoy.ci.contracts import SourceLocation

        location = SourceLocation(uri=rel) if rel else None
        findings = [
            SafeFinding.create(
                rule_id=f"evidence.{rule_code(issue.kind, EVIDENCE_KINDS)}",
                level="error",
                safe_message_id="ci.evidence_mismatch",
                check_id=check_id,
                location=location,
            )
            for issue in issues
        ]
        return CheckOutcome.create(
            id=check_id,
            kind="evidence",
            status="findings" if findings else "ok",
            reason_code=None,
            findings=findings,
            exit_code=EXIT_FINDINGS if findings else EXIT_OK,
        )
    except Exception:
        return failed(check_id, "evidence", sink)


# ---------------------------------------------------------------------------
# F12 regression suites: no public runner exists at this baseline -> fail closed
# ---------------------------------------------------------------------------


def regression_outcome(ref: RegressionRef) -> CheckOutcome:
    return refused(f"regression.{ref.id}", "regression", "ci.regression_runner_unavailable")


__all__ = [
    "drift_outcome",
    "evidence_outcome",
    "failed",
    "not_applicable",
    "refused",
    "regression_outcome",
    "validation_outcome",
]
