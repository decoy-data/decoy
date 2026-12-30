"""What a CI report draws from: its fixed authored text, the only prose it can carry, and the
closed set of reason codes.

A finding and a note name an entry here by id, so no message from a check can reach a report.
`decoy.ci.contracts` enforces that and re-exports all three.
"""

from __future__ import annotations

SAFE_MESSAGES: dict[str, str] = {
    "ci.validation_failed": "Selected validation rule failed",
    "ci.validation_warning": "Selected validation rule raised a warning",
    "ci.drift_pii_bucket_increased": "A field's PII bucket increased against the saved baseline",
    "ci.drift_new_high_pii_field": "A new high-PII field appeared against the saved baseline",
    "ci.drift_new_quasi_identifier_group": (
        "A new quasi-identifier group appeared against the saved baseline"
    ),
    "ci.evidence_mismatch": "Evidence manifest does not match the current files",
    "ci.staged_pattern_match": "Configured sensitive pattern matched staged content",
}

NOTE_TEXTS: dict[str, str] = {
    "ci.precommit_mode_narrowed": (
        "Running in pre-commit mode; validation narrowed from 'full' to 'config' and only "
        "validation plus the staged scan ran (no source or preflight reads)."
    ),
    "ci.drift_risk_score_rose": "The re-identification risk score rose against the saved baseline",
}

REASON_CODES: frozenset[str] = frozenset(
    {
        "ci.manifest_unreadable",
        "ci.manifest_invalid",
        "ci.manifest_version_unsupported",
        "ci.manifest_path_rejected",
        "ci.input_missing",
        "ci.evidence_unreadable",
        "ci.drift_unreadable",
        "ci.regression_runner_unavailable",
        "ci.no_staged_files",
        "ci.staged_scan_limit",
        "ci.staged_unsupported_entry",
        "ci.staged_unmerged",
        "ci.git_failure",
        "ci.check_runtime_failure",
        "ci.capacity_refused",
        "ci.precommit_not_applicable",
    }
)
