"""The fixed text of a saved-scan refusal, as typed text. A table name goes in through the
display rule and a schema tag only when it has the exact version shape."""

from __future__ import annotations

from collections.abc import Sequence
from typing import TYPE_CHECKING, cast

from decoy._safe_messages import joined, name_text
from decoy._safe_slots import count_slot, path_slot

if TYPE_CHECKING:
    from decoy._safe_messages import SafeText


def not_a_scan() -> SafeText:
    from decoy_engine.safe_output import SafeText

    return cast("SafeText", SafeText.const("not a saved scan Decoy can read"))


def no_schema_tag() -> SafeText:
    from decoy_engine.safe_output import SafeText

    return cast(
        "SafeText",
        SafeText.const(
            "the file has no scan_schema tag (expected scan-set/v1); "
            "rerun decoy scan --output to save a new one"
        ),
    )


def schema_unsupported(tag: str | None) -> SafeText:
    """`tag` is a version string already matched against the exact shape, else `None`."""
    from decoy_engine.safe_output import SafeText

    if tag is None:
        return cast(
            "SafeText", SafeText.const("unsupported scan_schema value (expected scan-set/v1)")
        )
    return cast(
        "SafeText",
        SafeText.literal_template(
            "scan_schema {tag} is not supported (expected scan-set/v1)",
            paths={"tag": path_slot(tag)},
        ),
    )


def no_tables() -> SafeText:
    from decoy_engine.safe_output import SafeText

    return cast("SafeText", SafeText.const("the scan holds no table; scan the files again"))


def add_table_flag() -> SafeText:
    """Fixed words: the hint does not pick a table for the user."""
    from decoy_engine.safe_output import SafeText

    return cast("SafeText", SafeText.const("add --table NAME"))


def no_shared_table() -> SafeText:
    from decoy_engine.safe_output import SafeText

    return cast("SafeText", SafeText.const("the two scans share no table"))


def other_pair() -> SafeText:
    from decoy_engine.safe_output import SafeText

    return cast("SafeText", SafeText.const("compare two scans that hold the same table"))


def choose_shared_table() -> SafeText:
    from decoy_engine.safe_output import SafeText

    return cast(
        "SafeText",
        SafeText.const(
            "the scans hold more than one table; pass --table NAME, a table that both scans hold"
        ),
    )


def one_table_each() -> SafeText:
    from decoy_engine.safe_output import SafeText

    return cast(
        "SafeText", SafeText.const("each scan holds one table, so they compare as they are")
    )


def leave_out_table() -> SafeText:
    from decoy_engine.safe_output import SafeText

    return cast("SafeText", SafeText.const("leave out --table"))


def several_tables(names: Sequence[str]) -> SafeText:
    from decoy_engine.safe_output import SafeText

    return cast(
        "SafeText",
        SafeText.literal_template(
            "the scan holds {count} tables ({names}); pass --table NAME",
            counts={"count": count_slot(len(names))},
            texts={"names": joined([name_text(n) for n in names])},
        ),
    )


def no_such_table(names: Sequence[str]) -> SafeText:
    """The refusal of a table the scan lacks. The rejected argument is not echoed."""
    from decoy_engine.safe_output import SafeText

    return cast(
        "SafeText",
        SafeText.literal_template(
            "the scan has no such table; it holds: {names}",
            texts={"names": joined([name_text(n) for n in names])},
        ),
    )


def record_corrupt() -> SafeText:
    from decoy_engine.safe_output import SafeText

    return cast("SafeText", SafeText.const("the record is corrupt or cannot be read"))


def record_newer() -> SafeText:
    from decoy_engine.safe_output import SafeText

    return cast(
        "SafeText", SafeText.const("the record was written by a newer Decoy; upgrade to read it")
    )


def record_not_scan() -> SafeText:
    from decoy_engine.safe_output import SafeText

    return cast("SafeText", SafeText.const("the record is not a scan record"))


def record_name_mismatch() -> SafeText:
    from decoy_engine.safe_output import SafeText

    return cast("SafeText", SafeText.const("the record file name does not match its id"))


def no_library() -> SafeText:
    from decoy_engine.safe_output import SafeText

    return cast(
        "SafeText", SafeText.const("no library is available here to read a scan record from")
    )


def no_record() -> SafeText:
    from decoy_engine.safe_output import SafeText

    return cast(
        "SafeText", SafeText.const("no scan record matches that id or ref (or the id is ambiguous)")
    )


def too_few_records() -> SafeText:
    from decoy_engine.safe_output import SafeText

    return cast(
        "SafeText",
        SafeText.const("the library holds fewer than two scan records with the same tables"),
    )
