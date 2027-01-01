"""The warnings `decoy run` raises itself: their codes, and the one function that builds one.

Closed, so `--json` has one list. The engine codes `warning_entry` also takes are read there,
lazily, to keep startup light.
"""

from __future__ import annotations

from decoy._text_codes import NOTIFY_REASONS
from decoy.cli.io import VAULT_KEPT

# Cells a run emptied. `error_policy: null` is a warning; a word the pipeline lists in
# `sentinel_to_null` was asked for, so its count is a note.
CELLS_EMPTIED = "cells_emptied"
SENTINEL_CELLS_EMPTIED = "sentinel_cells_emptied"

CLI_WARNING_CODES: frozenset[str] = frozenset(NOTIFY_REASONS) | frozenset(
    {
        CELLS_EMPTIED,
        SENTINEL_CELLS_EMPTIED,
        "chunked_key_check_not_run",
        "post_scan_report_write_failed",
        "run_result_build_failed",
        "run_result_write_failed",
        "settings_key_unknown",
        VAULT_KEPT.code,  # a publication warning, listed in the layout registry
    }
)


def warning_entry(
    code: str, message: str, *, listed: frozenset[str] = CLI_WARNING_CODES, **more: object
) -> dict:
    """One warning of the run, refused unless its code is `listed` or is one of the engine codes
    the CLI repeats."""
    from decoy_engine.reasons.decoy import DELIVERY_POINTER_MOVED, DELIVERY_ROLLED_BACK
    from decoy_engine.reasons.plan import NAMESPACE_KEY_TYPES_DIFFER
    from decoy_engine.reasons.route import MEMORY_MAY_NOT_FIT
    from decoy_engine.reasons.warning import (
        DRIFT_NOT_CHECKED,
        UNMASKED_CHECK_INCOMPLETE,
        UNMASKED_EMAIL_FOUND,
        UNMASKED_IBAN_FOUND,
    )

    engine_codes = (
        DELIVERY_POINTER_MOVED,
        DELIVERY_ROLLED_BACK,
        DRIFT_NOT_CHECKED,
        NAMESPACE_KEY_TYPES_DIFFER,
        MEMORY_MAY_NOT_FIT,
        UNMASKED_CHECK_INCOMPLETE,
        UNMASKED_EMAIL_FOUND,
        UNMASKED_IBAN_FOUND,
    )
    if code not in listed and code not in engine_codes:
        raise ValueError(f"unknown CLI warning code: {code!r}")
    return {"code": code, "message": message, **more}
