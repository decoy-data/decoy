"""The text a command shows for an engine plan or subset refusal.

The engine's own message can quote a config value, so it is never shown. The text is built from
parts that hold no value: the catalog summary (`failure_text`), the names in the error's `path` that the config declares
(table, column and option, as name slots, from `config_place`) and, for a few codes, a fix the CLI writes itself.
"""

from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING, cast

from decoy._safe_slots import name_slot
from decoy.cli.gate._place import ConfigPlace, config_place

if TYPE_CHECKING:
    from decoy_engine.safe_output import SafeText


def plan_error_text(exc: Exception, config: object) -> SafeText:
    """The summary of `exc`, then where it is (names met on the config walk), then the fix."""
    from decoy_engine.safe_output import SafeText

    from decoy._safe_messages import failure_text

    text = failure_text(exc)
    place = config_place(getattr(exc, "path", None), config)
    for part in (*_where(place, exc), _fix(getattr(exc, "code", None))):
        if part is not None:
            text = cast(
                "SafeText",
                SafeText.literal_template("{head}{part}", texts={"head": text, "part": part}),
            )
    return text


def _where(place: ConfigPlace, exc: Exception) -> tuple[SafeText | None, ...]:
    """Where the refusal is, and the second column it is about (`exc.reference`): the one that a
    condition compares, or that a table step reads."""
    from decoy_engine.safe_output import SafeText

    read = getattr(exc, "reference", None)
    if not isinstance(read, str):
        return (place.where(),)
    if place.column is None:
        return (replace(place, column=read).where(),)
    names = {"column": name_slot(read)}
    reads = SafeText.literal_template(" It compares column '{column}'.", names=names)
    return place.where(), cast("SafeText", reads)


def _fix(code: object) -> SafeText | None:
    """The CLI's own next step for the codes whose engine message used to carry it."""
    from decoy_engine import reasons
    from decoy_engine.safe_output import SafeText

    if code == reasons.config.SUBSET_DANGLING_NOT_ACKNOWLEDGED:
        return cast(
            "SafeText",
            SafeText.const(
                " Add `allow dangling` to the subset block (YAML: `allow_dangling: true`) to "
                "accept orphaned child rows, or set the edge direction to 'both' or 'upward'."
            ),
        )
    if code == reasons.plan.DATE_SHIFT_REQUIRES_DATE_FORMAT:
        return cast(
            "SafeText",
            SafeText.const(" Set provider_config.date_format on the date_shift column."),
        )
    if code == reasons.plan.DATE_SHIFT_DATE_FORMAT_UNSUPPORTED:
        return cast(
            "SafeText",
            SafeText.const(' Use a date_format that writes a full date, for example "%Y-%m-%d".'),
        )
    if code == reasons.plan.DATE_SHIFT_WINDOW_INVALID:
        return cast(
            "SafeText",
            SafeText.const(
                " Give min_days and max_days, or jitter_days alone, in whole days of at most 36500. "
                "A window of 0 to 0 is refused."
            ),
        )
    if code == reasons.plan.BUCKET_PERTURB_DATE_FORMAT_UNSUPPORTED:
        return cast(
            "SafeText",
            SafeText.const(
                " A week or month bucket needs a date_format that writes a day, and a quarter "
                'bucket one that writes a month or a day. "%Y-%m-%d" fits every bucket.'
            ),
        )
    if code == reasons.plan.STRATEGY_OPTION_UNKNOWN:
        return cast(
            "SafeText", SafeText.const(" Correct the spelling of the option, or remove it.")
        )
    # Engine 0.28.24 does not have these two codes: the lookup is direct when the pin moves past it.
    if code is not None and code in (
        getattr(reasons.plan, "WHEN_LITERAL_TYPE_MISMATCH", None),
        getattr(reasons.plan, "EXPRESSION_LITERAL_TYPE_MISMATCH", None),
    ):
        return cast(
            "SafeText",
            SafeText.const(
                " Put quotes around a value for a text column, and none around a number or True. "
                "To use a CSV column as a number, declare it, for example "
                "`age as integer : passthrough` (YAML: `logical_type` and `parse_format`)."
            ),
        )
    if code == reasons.plan.STATISTICAL_SNAPSHOT_UNREADABLE:
        return cast(
            "SafeText",
            SafeText.const(
                " snapshot_file could not be read. A relative path and a relative column_names "
                "file resolve against the config file's folder, not the working directory."
            ),
        )
    return None
