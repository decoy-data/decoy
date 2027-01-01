"""The codes the CLI's own gate puts on a finding, spelled once.

Each code is a constant here or in the module that raises it (preflight check names,
`extras`, the loader's text codes, the target-format rule). `gate_finding_codes()` is their
union and the only list of them; `decoy ci` builds its rule-id allowlist from it. Codes the
engine or the schema supplies (registry codes, pydantic error types, `lang.*`) are not the
gate's and are not listed.
"""

from __future__ import annotations

from functools import cache

COMPILE_ERROR = "compile_error"
COMPILE_WARNING = "compile_warning"
COMPILE_NEEDS_PROFILE = "compile.needs_profile"
PIPELINE_VALIDATION_ERROR = "pipeline.validation_error"
STATISTICAL_NUMERIC_RANGE_ONLY = "statistical_numeric_range_only"
VALIDATION_ERROR = "validation_error"


@cache
def gate_finding_codes() -> frozenset[str]:
    """Every code a finding from this gate can carry, whoever spells it."""
    # Imported here: the owners sit in packages that import the gate.
    from decoy._text_codes import checked_text_codes
    from decoy.cli.extras import CLOUD_ENDPOINT_UNSUPPORTED, MISSING_EXTRA
    from decoy.cli.gate._messages import ADVICE_CODE
    from decoy.cli.io._targets import FORMAT_UNKNOWN, SUFFIX_MISMATCH
    from decoy.cli.preflight._result import (
        CAPACITY_CHECK,
        DECLARED_COLUMNS_CHECK,
        NATIVE_COMPANION_CHECK,
        PLAN_UNCOMPILABLE_CHECK,
        SOURCE_UNREADABLE_CHECK,
    )

    loader = {code for code in checked_text_codes() if not code.startswith("lang.")}
    return loader | {
        ADVICE_CODE,
        COMPILE_ERROR,
        COMPILE_WARNING,
        COMPILE_NEEDS_PROFILE,
        PIPELINE_VALIDATION_ERROR,
        STATISTICAL_NUMERIC_RANGE_ONLY,
        VALIDATION_ERROR,
        CLOUD_ENDPOINT_UNSUPPORTED,
        MISSING_EXTRA,
        FORMAT_UNKNOWN,
        SUFFIX_MISMATCH,
        CAPACITY_CHECK,
        DECLARED_COLUMNS_CHECK,
        NATIVE_COMPANION_CHECK,
        PLAN_UNCOMPILABLE_CHECK,
        SOURCE_UNREADABLE_CHECK,
    }
