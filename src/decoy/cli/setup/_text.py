"""The fixed text of `decoy setup` refusals, as typed text.

Each sentence is written once here, from a literal. The settings refusal is chosen by the closed
reason code of `_resources.ResourceError`; its own text is not read.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, cast

from decoy._safe_messages import atomic_write_text

if TYPE_CHECKING:
    from decoy._atomic import AtomicWriteError
    from decoy._safe_messages import SafeText


def _typed(text: object) -> SafeText:
    return cast("SafeText", text)


def needs_terminal() -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _typed(SafeText.const("setup needs a terminal; pass --yes to accept."))


def writable_hint() -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _typed(SafeText.const("check the directory is writable."))


def settings_words() -> dict[str, SafeText]:
    """The setup refusal for every `ResourceError` reason code. A test pins its keys to
    `_resources.reason_codes()`, so a new reason cannot ship with the generic line."""
    from decoy_engine.safe_output import SafeText

    return {
        "size": SafeText.const(
            'settings.json: must be a size such as 8GiB, 512MiB or 4000000000, or "auto"'
        ),
        "count": SafeText.const('settings.json: must be a whole number from 1 to 65535, or "auto"'),
        "version": SafeText.const(
            'settings.json: schema_version must be a string like "1.0" with major version 1'
        ),
        "no_version": SafeText.const(
            "settings.json has no schema_version; add this line after the opening brace: "
            '"schema_version": "1.0",'
        ),
        "linked": SafeText.const(
            "settings.json is a link, which decoy setup does not replace; edit the file that "
            "it points to"
        ),
        "table": SafeText.const("settings.json: resources must be a table"),
        "fit_table": SafeText.const("settings.json: fit must be a table"),
        "rows": SafeText.const("settings.json: must be a whole number of 1 or more"),
        "unreadable": SafeText.const("settings.json cannot be read"),
        "invalid": SafeText.const("settings.json is not a valid settings object"),
        "over_limit": SafeText.const(
            "settings.json is larger than the 64 KiB settings limit; shrink it by hand"
        ),
        "busy": SafeText.const(
            "settings.json is being updated by another decoy process; re-run in a moment"
        ),
        "detect": SafeText.const(
            "settings.json: could not detect this host's value; set it explicitly"
        ),
    }


def settings_refused(code: str) -> SafeText:
    """The refusal for a `ResourceError` reason code. The words are the ones in
    `_resources._reasons`; a test pins the two tables together."""
    from decoy_engine.safe_output import SafeText

    words = settings_words()
    fallback = SafeText.const("settings.json cannot be used")
    return _typed(words.get(code, fallback))


def not_written(exc: AtomicWriteError) -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _typed(
        SafeText.literal_template(
            "settings not written: {reason}",
            texts={"reason": atomic_write_text(exc.code, exc.errno)},
        )
    )


def lock_not_created() -> SafeText:
    from decoy_engine.safe_output import SafeText

    return _typed(SafeText.const("settings not written: the settings lock could not be created"))
