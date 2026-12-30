"""Thin adapters from Decoy's EXISTING check results to value-free `CheckOutcome`s.

Nothing here re-implements a check. Each adapter calls the same seam the direct command
uses (`validate.run_gate`, `scanning.diff_scan_sets`, `evidence.verify_manifest_issues`),
keeps only codes, severities, counts and logical paths from the result, and discards the
raw prose before the report boundary. Any exception becomes a `failed` check with a fixed
reason; its text goes to the unsafe debug sink and nowhere else.
"""

from __future__ import annotations

from pathlib import Path

from decoy._source_positions import Position
from decoy.ci.contracts import (
    TABLE_LABEL,
    CheckOutcome,
    DriftCheck,
    EvidenceCheck,
    PipelineRef,
    RegressionRef,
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
                    rule_id=f"validate.{rule_code(item.code, validation_codes())}",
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


def _table_label(name: str, position: int) -> str:
    """The table as the report shows it: its name, or `#N` when the name rule or the report's
    character set refuses it."""
    from decoy._safe_messages import name_text

    shown = str(name_text(name))
    return shown if TABLE_LABEL.fullmatch(shown) else f"#{position}"


def _drift_findings(
    baseline: Path, current: Path, check_id: str, level: str, location: SourceLocation | None
) -> list[SafeFinding]:
    """The findings of every table pair of two saved scans."""
    # An absolute path always: the shared loader treats the literal "-" as stdin.
    from decoy.cli.io import load_scan_set, pair_tables
    from decoy.cli.scanning import diff_scan_sets

    findings: list[SafeFinding] = []
    pairs = pair_tables(load_scan_set(str(baseline)), load_scan_set(str(current)))
    for position, (name, old, new) in enumerate(pairs, start=1):
        diff = diff_scan_sets(old, new)
        table = None if name is None else _table_label(name, position)
        findings += [
            SafeFinding.create(
                rule_id=rule,
                level=level,
                safe_message_id=message,
                check_id=check_id,
                location=location,
                occurrences=len(getattr(diff, bucket)),
                table=table,
            )
            for rule, message, bucket in _DRIFT_RULES
            if getattr(diff, bucket)
        ]
    return findings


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
            findings = _drift_findings(baseline, current, check_id, level, location)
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
            )
        return CheckOutcome.create(
            id=check_id,
            kind="drift",
            status="ok",
            reason_code=None,
            findings=findings,
            exit_code=EXIT_OK,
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
