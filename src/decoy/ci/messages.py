"""The fixed authored text of a CI report: the only prose one can carry.

A finding and a note name an entry here by id, so no message from a check can reach a report.
`decoy.ci.contracts` enforces that and re-exports both tables.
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
}
