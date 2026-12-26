"""Typed text of the preflight checks (F31 AC1d).

Each function builds one check message from fixed words and slots, so a check never carries
exception text or the engine's capacity prose. A path shows in the spelling the config gave it; a
name, path or number the slot rules refuse shows as `<withheld>`.

`decoy.cli.preflight` writes the checks and `decoy.cli.gate` reads them; both use these builders.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, cast

from decoy._safe_messages import label_of
from decoy._safe_slots import count_slot, name_slot, path_slot, token_slot

if TYPE_CHECKING:
    from decoy_engine import CapacityEstimate
    from decoy_engine.safe_output import SafeText


def _typed(text: object) -> SafeText:
    return cast("SafeText", text)


def yaml_valid() -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _typed(SafeText.const("Pipeline syntax is valid."))


def schema_valid() -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _typed(SafeText.const("Pipeline schema is valid."))


def plan_checks_passed() -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _typed(SafeText.const("Profile-free plan-compile checks passed."))


# --- source files -------------------------------------------------------------------------------


def source_not_file_type(table: str, kind: str) -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _typed(
        SafeText.literal_template(
            "Source '{table}': non-file type '{kind}'; skipping local file check.",
            names={"table": name_slot(table), "kind": name_slot(kind)},
        )
    )


def source_no_path(table: str) -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _typed(
        SafeText.literal_template(
            "Source '{table}': no 'path' declared.", names={"table": name_slot(table)}
        )
    )


def source_not_found(path: str) -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _typed(
        SafeText.literal_template("Source file not found: {path}", paths={"path": path_slot(path)})
    )


def source_not_regular() -> SafeText:
    """No path: a folder or device a config names can carry any text in its own name."""
    from decoy_engine.safe_output import SafeText

    return _typed(SafeText.const("Source path is not a regular file."))


def source_unreadable(path: str, exc: BaseException) -> SafeText:
    """The path, then the closed label of the OS error. Never the error's own text."""
    from decoy_engine.safe_output import SafeText

    return _typed(
        SafeText.literal_template(
            "Source file not readable: {path}: {reason}",
            paths={"path": path_slot(path)},
            texts={"reason": label_of(exc)},
        )
    )


def source_readable(path: str) -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _typed(
        SafeText.literal_template(
            "Source file exists and is readable: {path}", paths={"path": path_slot(path)}
        )
    )


def declared_columns_refused(code: str, source: str | None, summary: SafeText) -> SafeText:
    """`<code>: source <name> (<summary>)`, the line `decoy run` has always given for a source
    file the declared columns do not fit. The code is the engine's registry code, the name goes
    through the display rule, and the summary is the catalog's fixed text."""
    from decoy_engine.safe_output import SafeText

    if source is None:
        return _typed(
            SafeText.literal_template(
                "{code}: {summary}", names={"code": token_slot(code)}, texts={"summary": summary}
            )
        )
    return _typed(
        SafeText.literal_template(
            "{code}: source {name} ({summary})",
            names={"code": token_slot(code), "name": name_slot(source)},
            texts={"summary": summary},
        )
    )


def remote_columns_unchecked(table: str) -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _typed(
        SafeText.literal_template(
            "Source '{table}': declared columns not checked: remote source, checked at run.",
            names={"table": name_slot(table)},
        )
    )


# --- output targets -----------------------------------------------------------------------------


def target_path_invalid(table: str) -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _typed(
        SafeText.literal_template(
            "Output target path for table {table} is invalid.", names={"table": name_slot(table)}
        )
    )


def target_would_overwrite(path: str) -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _typed(
        SafeText.literal_template(
            "Output target already exists and would be overwritten: {path}",
            paths={"path": path_slot(path)},
        )
    )


def target_parent_unwritable(table: str) -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _typed(
        SafeText.literal_template(
            "Output target directory for table {table} cannot be created or written.",
            names={"table": name_slot(table)},
        )
    )


# --- native companion ---------------------------------------------------------------------------


def native_healthy(version: object) -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _typed(
        SafeText.literal_template(
            "native companion present and healthy (v{version}).",
            names={"version": token_slot(str(version))},
        )
    )


def native_unusable(reason: object, expected: object, actual: object) -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _typed(
        SafeText.literal_template(
            "native companion present but not usable ({reason}) -- expected ABI {expected}, got "
            "'{actual}'. A default run refuses before reading rows; rerun with --no-native to run on "
            "Python (internal: not covered by the 1.x stability promise).",
            names={
                "reason": token_slot(str(reason)),
                "expected": token_slot(str(expected)),
                "actual": token_slot(str(actual)),
            },
        )
    )


def native_absent() -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _typed(
        SafeText.const(
            "native companion not installed. A default run refuses before reading rows; "
            "rerun with --no-native to run on Python (internal: not covered by the 1.x stability promise)."
        )
    )


# --- capacity -----------------------------------------------------------------------------------


def capacity_skipped_remote() -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _typed(
        SafeText.const(
            "not checked -- capacity is estimated only for file sources in local preflight."
        )
    )


def capacity_skipped_missing() -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _typed(
        SafeText.const(
            "not checked -- one or more declared source files are missing or unreadable; see "
            "the source-file findings above."
        )
    )


def source_empty(table: str) -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _typed(
        SafeText.literal_template(
            "Cannot estimate capacity -- a source was not parsed, and the source file of {table} "
            "is empty (0 bytes)",
            names={"table": name_slot(table)},
        )
    )


def capacity_source_unparsed(cause: BaseException | None, fallback: BaseException) -> SafeText:
    """The closed label of the error that stopped the parse (its cause when it has one)."""
    from decoy_engine.safe_output import SafeText

    return _typed(
        SafeText.literal_template(
            "Cannot estimate capacity -- source not parsed ({reason})",
            texts={"reason": label_of(cause if cause is not None else fallback)},
        )
    )


def capacity_plan_uncompilable(code: str, namespace_hint: bool) -> SafeText:
    from decoy_engine.safe_output import SafeText

    if namespace_hint:
        return _typed(
            SafeText.literal_template(
                "Cannot estimate capacity -- the plan does not compile ({code}). Run `decoy "
                "explain pipeline` for how namespaces are resolved.",
                names={"code": token_slot("".join(code))},
            )
        )
    return _typed(
        SafeText.literal_template(
            "Cannot estimate capacity -- the plan does not compile ({code}). Run `decoy validate "
            "compile` for the compile error.",
            names={"code": token_slot("".join(code))},
        )
    )


def gib(byte_count: int | None) -> SafeText:
    """A size as `~<whole>.<tenth> GB`, rounded the way `format_gib` rounds."""
    from decoy_engine.safe_output import SafeText

    if not byte_count:
        return _typed(SafeText.const("an unknown amount"))
    whole, tenth = (int(part) for part in f"{byte_count / 1024**3:.1f}".split("."))
    return _typed(
        SafeText.literal_template(
            "~{whole}.{tenth} GB", counts={"whole": count_slot(whole), "tenth": count_slot(tenth)}
        )
    )


def capacity_ok(needed: int | None, available: int | None) -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _typed(
        SafeText.literal_template(
            "OK -- OOC-FK estimated resident floor is within budget (does not include ingestion "
            "peak). Needs {needed}, budget {available}.",
            texts={"needed": gib(needed), "available": gib(available)},
        )
    )


def _floor_sentence(estimate: CapacityEstimate) -> SafeText:
    """The floor nears its cap (still under it), or exceeds it."""
    from decoy_engine.safe_output import SafeText

    sizes = {"floor": gib(estimate.floor_bytes), "cap": gib(estimate.cap_bytes)}
    cap = estimate.cap_bytes
    if cap is not None and estimate.floor_bytes < cap:
        return _typed(
            SafeText.literal_template(
                "The predicted relation-build floor is {floor}, near the build cap of {cap}.",
                texts=sizes,
            )
        )
    return _typed(
        SafeText.literal_template(
            "The predicted relation-build floor is {floor}, above the build cap of {cap}.",
            texts=sizes,
        )
    )


def capacity_advisory(estimate: CapacityEstimate) -> SafeText:
    """FIT with a build-floor warning."""
    from decoy_engine.safe_output import SafeText

    return _typed(
        SafeText.literal_template(
            "ADVISORY -- {sentence} Recommends {needed} (budget {available}); the job is not "
            "refused, this is a recommendation.",
            texts={
                "sentence": _floor_sentence(estimate),
                "needed": gib(estimate.needed_bytes),
                "available": gib(estimate.available_bytes),
            },
        )
    )


def capacity_advisory_unconfirmed(estimate: CapacityEstimate) -> SafeText:
    """UNKNOWN with a build-floor warning."""
    from decoy_engine.safe_output import SafeText

    return _typed(
        SafeText.literal_template(
            "ADVISORY (route unconfirmed) -- {sentence} Recommends {needed} (budget "
            "{available}); the job is not refused, this is a recommendation.",
            texts={
                "sentence": _floor_sentence(estimate),
                "needed": gib(estimate.needed_bytes),
                "available": gib(estimate.available_bytes),
            },
        )
    )


def capacity_not_checked() -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _typed(SafeText.const("not checked -- Capacity could not be determined for this job."))


def capacity_not_applicable() -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _typed(SafeText.const("not applicable -- The job does not use the out-of-core route."))


def insufficient(detail: SafeText) -> SafeText:
    """`INSUFFICIENT -- ` and the detail (the exception's text or the estimate's)."""
    from decoy_engine.safe_output import SafeText

    return _typed(SafeText.literal_template("INSUFFICIENT -- {detail}", texts={"detail": detail}))


def chunked_advisory(detail: SafeText) -> SafeText:
    """The CHUNKED route's advisory: the same detail, with the route note in front."""
    from decoy_engine.safe_output import SafeText

    return _typed(
        SafeText.literal_template(
            "ADVISORY (--chunked never takes the out-of-core FK route this check prices, so the "
            "job is not refused) -- {detail}",
            texts={"detail": detail},
        )
    )


def plan_not_compiled_note() -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _typed(
        SafeText.const("Capacity not checked: the plan does not compile (see the compile error).")
    )


def insufficient_detail(estimate: CapacityEstimate) -> SafeText:
    """The text after `INSUFFICIENT -- `, built from the estimate's fields, never its prose.

    The generate floor holds whatever the values are, so no run admits that job; the
    out-of-core estimate is conservative and full-frame recovery may still admit it.
    """
    from decoy_engine.reasons.runtime import GENERATION_BUDGET_EXCEEDED
    from decoy_engine.safe_output import SafeText, safe_reason_summary

    sizes = {"needed": gib(estimate.needed_bytes), "budget": gib(estimate.available_bytes)}
    if estimate.code == GENERATION_BUDGET_EXCEEDED:
        summary = safe_reason_summary("runtime", GENERATION_BUDGET_EXCEEDED)
        head = (
            summary
            if summary is not None
            else cast("SafeText", SafeText.const("The generated output does not fit in memory."))
        )
        if estimate.binding_table:
            return cast(
                "SafeText",
                SafeText.literal_template(
                    "{head} Table {table} needs {needed}, budget {budget}. Lower the table's "
                    "row_count or use a host with more memory.",
                    names={"table": name_slot(estimate.binding_table)},
                    texts={"head": head, **sizes},
                ),
            )
        return cast(
            "SafeText",
            SafeText.literal_template(
                "{head} Needs {needed}, budget {budget}. Lower the table's row_count or use a "
                "host with more memory.",
                texts={"head": head, **sizes},
            ),
        )
    return cast(
        "SafeText",
        SafeText.literal_template(
            "needs {needed}, budget {budget}; use a larger tier or reduce the job. This "
            "estimate is conservative: a real run may still admit the job via full-frame "
            "recovery.",
            texts=sizes,
        ),
    )
