"""The fixed text of every `decoy library` refusal, as typed text.

Each sentence is written once here, from a literal. A code, a class name, a record kind or a
policy field reaches the text only through a checked slot, so a refusal never holds a path, a
value or the text of the exception that caused it.

`LibraryError` and `TargetError` carry their text through `store_text`; `LibraryCommand.fail`
reads it back with `message_of`.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import TYPE_CHECKING, cast

from decoy._safe_messages import loc_text, token_text
from decoy._safe_slots import count_slot, token_slot

if TYPE_CHECKING:
    from decoy._safe_messages import SafeText


def _typed(text: object) -> SafeText:
    return cast("SafeText", text)


def _field(location: str) -> SafeText:
    """One policy field location, rebuilt segment by segment through the display rule."""
    from decoy._display import Loc

    return loc_text(Loc.of(*location.split(".")))


def _fields(locations: Sequence[str]) -> SafeText:
    from decoy_engine.safe_output import SafeText

    out: SafeText | None = None
    for location in locations:
        part = _field(location)
        out = (
            part
            if out is None
            else _typed(
                SafeText.literal_template("{head},{tail}", texts={"head": out, "tail": part})
            )
        )
    return out if out is not None else _typed(SafeText.const(""))


def library_failure(code: str, error_class: str, fields: Sequence[str]) -> SafeText:
    """`code`, `code (ErrorClass)`, and ` fields=a,b` after either when policy fields are named."""
    from decoy_engine.safe_output import SafeText

    if error_class:
        base = _typed(
            SafeText.literal_template(
                "{code} ({cls})",
                texts={"code": token_text("".join(code)), "cls": token_text("".join(error_class))},
            )
        )
    else:
        base = token_text("".join(code))
    if not fields:
        return base
    return _typed(
        SafeText.literal_template(
            "{base} fields={fields}", texts={"base": base, "fields": _fields(fields)}
        )
    )


def command_failed() -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _typed(SafeText.const("the library command failed"))


def since_invalid() -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _typed(SafeText.const("--since takes a date (YYYY-MM-DD) or an ISO time"))


def ref_with_filters() -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _typed(
        SafeText.const(
            "--ref exports what the ref reaches; it cannot be combined with --kind or --since"
        )
    )


def nothing_to_export() -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _typed(SafeText.const("there is no library to export here"))


def older_than_invalid() -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _typed(SafeText.const("--older-than takes a number and d, h or m, for example 90d"))


def keep_last_negative() -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _typed(SafeText.const("--keep-last takes 0 or more"))


def record_unreadable() -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _typed(
        SafeText.const("cannot diff a record of a kind or version this Decoy cannot read")
    )


def kinds_differ(old: str, new: str) -> SafeText:
    """Both kinds are registered ones: a record of an unknown kind is refused before this."""
    from decoy_engine.safe_output import SafeText

    return _typed(
        SafeText.literal_template(
            "cannot diff records of different kinds ({old} and {new})",
            texts={"old": token_text(old), "new": token_text(new)},
        )
    )


def ref_name_shape() -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _typed(SafeText.const("a ref name is KIND/NAME, for example scan-set/baseline"))


def no_ref_set() -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _typed(SafeText.const("no ref of that name is set"))


def no_record() -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _typed(SafeText.const("no record"))


# --- the text of a `TargetError` ---------------------------------------------------------------


def not_a_ref_name(code: str) -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _typed(
        SafeText.literal_template(
            "not a ref name ({code})", texts={"code": token_text("".join(code))}
        )
    )


def id_shape() -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _typed(SafeText.const("an id or prefix needs 8 to 64 lower-case hex digits"))


def no_record_with_id() -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _typed(SafeText.const("no record has that id"))


def ambiguous_prefix(count: int) -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _typed(
        SafeText.literal_template(
            "ambiguous id prefix: {count} records match; give more digits",
            counts={"count": count_slot(count)},
        )
    )


def latest_missing(latest: str, count: int, back: int) -> SafeText:
    """`latest` is the spelling of the computed ref (`LATEST`), a fixed word."""
    from decoy_engine.safe_output import SafeText

    return _typed(
        SafeText.literal_template(
            "{count} record(s) of that kind; {latest}~{back} does not exist",
            names={"latest": token_slot(latest)},
            counts={"count": count_slot(count), "back": count_slot(back)},
        )
    )
