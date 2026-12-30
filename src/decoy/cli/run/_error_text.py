"""The text and reason of a failed `decoy run`: what the registry says and what may be shown.

`failure_reason` reads the engine's reason registry for an exception, and `safe_error_text` picks
the one sentence the terminal and the `--json` document show for it. Only text the producer fixes
reaches the sentence; `str(exc)` of an arbitrary exception never does.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, NamedTuple

from decoy import _mask_secret_guidance  # noqa: F401
from decoy._atomic import AtomicWriteError
from decoy._safe_messages import (
    FallbackText,
    atomic_write_text,
    carries_message,
    checked,
    coded,
    coded_failure,
    engine_record,
    engine_summary,
    full_disk_reason,
    label_of,
    message_of,
    name_text,
)
from decoy._safe_slots import token_slot
from decoy.cli import exit_codes as _exit_codes
from decoy.cli.extras import MissingExtraError, refusal_guidance
from decoy.cli.gate import ERROR_TEXT_CAP, PreRunCheckError
from decoy.cli.io import LayoutError, TargetTableMissingError
from decoy.cli.run._context import (
    DeliveryRefusal,
    EvidenceWriteRefusal,
    IntegrityWriteRefusal,
)
from decoy.cli.run._vault import _VaultWriteError

if TYPE_CHECKING:
    from decoy._safe_messages import SafeText


def engine_family(exc_type: type) -> bool:
    """Whether the engine's reason adapter trusts this exception class.

    Reads only the families already imported: a live exception's class is always in an imported
    module, and a failure path must not import another family (a native library can fail to
    load) while it reports the original failure.
    """
    from decoy_engine.reason_adapter import loaded_families

    return issubclass(exc_type, tuple(loaded_families()))


def cli_refusal_types() -> tuple[type, ...]:
    """Refusals the CLI raises itself, so the engine has no reason for them.

    The exit-1 types that are not engine families, plus the vault write failure (exit 3) and
    the gate refusal (exit 1 or 5) and the evidence write refusal (exit 3).
    """
    owned = tuple(t for t in _exit_codes.usage_error_types() if not engine_family(t))
    return (
        *owned,
        _VaultWriteError,
        PreRunCheckError,
        DeliveryRefusal,
        EvidenceWriteRefusal,
        IntegrityWriteRefusal,
        TargetTableMissingError,
    )


class Failure(NamedTuple):
    """What the reason registry says about a run failure."""

    record: Any
    """The engine's `ReasonRecord`, or None when the CLI owns the refusal."""
    fixed_text: bool
    """`str(exc)` is authored by the CLI or a registry, so it holds no data value."""
    summary: SafeText | None
    """`<code>: <registry summary>` when the engine registered the exception's own code."""


def failure_reason(exc: Exception, engine_exc: Exception) -> Failure:
    """The engine's `ReasonRecord` for the failure and what text `exc` may show.

    `engine_exc` is the exception as the engine raised it, before the missing-extra and NER
    rewrites, so a rewrite keeps the engine's record. Every answer reads the engine's reason
    registry, so all are computed here only: any error in that read drops the reason, treats
    the text as free text (it falls back to the type name) and never changes the exit.
    """
    fixed_text = False
    try:
        fixed_text = isinstance(exc, fixed_text_types())
        if not engine_family(type(engine_exc)) and isinstance(exc, cli_refusal_types()):
            return Failure(None, fixed_text, None)
        record = engine_record(engine_exc)
        summary = None
        if exc is engine_exc and getattr(exc, "code", None) == record.code:
            # The engine's own wording can quote a cell (pyarrow cast errors do), so only the
            # registry summary of the code shows.
            summary = coded_summary(record.namespace, record.code)
        return Failure(record, fixed_text, summary)
    except Exception:
        return Failure(None, fixed_text, None)


def coded_summary(namespace: str, code: str) -> SafeText | None:
    """`<code>: <registry summary>` as typed text, or `None` when the catalog has no summary."""
    from decoy_engine.safe_output import SafeText, safe_reason_summary

    text = safe_reason_summary(namespace, code)
    if text is None:
        return None
    return typed(
        SafeText.literal_template(
            "{code}: {summary}",
            names={"code": token_slot(plain_text(code))},
            texts={"summary": text},
        )
    )


def plain_text(code: str) -> str:
    """An exact `str` of a registry code. The engine's `ReasonCode` is a `str` subclass, and
    `token_slot` takes an exact `str` only."""
    return "".join(code)


def typed(value: object) -> SafeText:
    """`value` as an exact `SafeText`; anything else is a sink miss (label in production)."""
    return checked(value, site="run.error_text")


def clipped(text: SafeText) -> SafeText:
    return typed(text.clipped(ERROR_TEXT_CAP))


def engine_text(exc: Exception) -> SafeText | None:
    """The registry summary of an engine error's own code, else `None`.

    The decision is `engine_summary`; this keeps the family check, so a class outside the
    engine's families never gets a summary. The renderer never reads `str(exc)`.
    """
    from decoy_engine import DecoyError

    try:
        if not (isinstance(exc, DecoyError) or engine_family(type(exc))):
            return None
        return engine_summary(exc)
    except (AttributeError, ImportError, LookupError, RuntimeError, TypeError, ValueError):
        return None  # the text is a nicety; the label row below always works


def with_unique_column(exc: Exception, summary: SafeText) -> SafeText:
    """`summary`, and for `uniqueness_impossible` the column and the edit.

    The engine writes that message from config names and counts. Only the two names are taken,
    through the name rule; the counts and the rest of its wording are not shown. A name with a
    dot in it cannot be told apart from the table, so such a message keeps the summary alone."""
    from decoy_engine import reasons
    from decoy_engine.safe_output import SafeText

    code = getattr(exc, "code", None)
    where = str(getattr(exc, "message", "")).partition(": unique ")[0]
    names = where.split(".")
    if code != reasons.runtime.UNIQUENESS_IMPOSSIBLE or len(names) != 2:
        return summary
    return typed(
        SafeText.literal_template(
            "{summary} Column {column} of table {table} has fewer distinct values than the rows "
            "need: lower the row count, drop unique, or use a source with more values.",
            texts={"summary": summary, "column": name_text(names[1]), "table": name_text(names[0])},
        )
    )


def fixed_text_types() -> tuple[type, ...]:
    """Exceptions whose text the CLI or its registries author, so it holds no data value.

    The CLI's own refusals (`cli_refusal_types`), the config file error and the
    missing-extra install line. An engine exception is not here: its text shows only when it is
    the registry summary of its own registered code (see `failure_reason`).
    """
    from decoy._config_file import ConfigFileError

    return (*cli_refusal_types(), ConfigFileError, MissingExtraError)


def safe_error_text(
    exc: Exception, failure: Failure, *, capacity_code: str | None, out_of_memory: bool
) -> SafeText | FallbackText:
    """The run error text for `exc`: typed text, or the fixed sentence a CLI class was raised with.

    `str(exc)` of an arbitrary exception can quote a source cell (pandas, pyarrow, a formula), and
    this text reaches the terminal in every mode, the `--json` document and the first-finding
    summary. A specific message is kept only when its producer supplies typed text: the text a
    CLI class was raised with, a file-write description, the registry summary of an engine
    error's own code, or the engine's typed text. The config file error and a missing extra are
    typed in `refusal_guidance`; a layout error with no stored text shows `<code>: <label>`.
    Everything else reads `run failed (<label>).`.
    """
    from decoy_engine.safe_output import SafeText

    if out_of_memory:
        return typed(SafeText.const("the run ran out of memory."))
    if capacity_code is not None:
        # The engine's own message is dropped: it quotes sizes and host figures.
        return typed(
            SafeText.literal_template(
                "the job needs more memory than this host has ({code}).",
                names={"code": token_slot(plain_text(capacity_code))},
            )
        )
    if carries_message(exc) and (own := message_of(exc)) is not None:
        # A layout refusal shows `<code>: <message>`; the class keeps the message alone.
        return clipped(coded(exc.code, own) if isinstance(exc, LayoutError) else own)
    elif isinstance(exc, AtomicWriteError):
        return clipped(atomic_write_text(exc.code, exc.errno))
    elif isinstance(exc, LayoutError):
        return clipped(coded_failure(exc))
    elif failure.fixed_text and (guidance := refusal_guidance(exc)) is not None:
        return guidance
    elif (full := full_disk_reason(exc)) is not None:
        return typed(SafeText.literal_template("run failed ({reason}).", texts={"reason": full}))
    elif failure.summary is not None:
        return clipped(with_unique_column(exc, failure.summary))
    else:
        engine_says = engine_text(exc)
        if engine_says is not None:
            return clipped(engine_says)
    return typed(SafeText.literal_template("run failed ({label}).", texts={"label": label_of(exc)}))
