"""The library's failure type and its one builder, `library_error`: a code plus a class name.

Every library failure is rendered as `code (ErrorClass)` and nothing else: an `OSError` text
names the path, and a path can name a user or a host, so it never reaches `str(exc)` (the engine
`write_private` rule, plan 4.9 step 5). The builder is called after the `except` block closes,
so no `OSError` is chained as `__cause__` or `__context__`.

Codes the engine registry holds are imported from `decoy_engine.reasons`, never copied
(tests/sentry/test_engine_reason_code_copies.py). The library-only codes below are CLI constants
(re-FRAME owner answer Q4): they are printed, never written into a job-log event.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import TYPE_CHECKING, cast

from decoy_engine.reasons import runtime, warning

from decoy._safe_messages import SafeMessageError, loc_text, token_text
from decoy._safe_slots import count_slot, token_slot

__all__ = [
    "EXPORT_DESTINATION_UNSAFE",
    "EXPORT_NOT_CLOSED",
    "LIBRARY_BUSY",
    "LIBRARY_FILE_TOO_LARGE",
    "LIBRARY_INDEX_CORRUPT",
    "LIBRARY_INDEX_FAILED",
    "LIBRARY_LAYOUT_NEWER",
    "LIBRARY_LOCK_UNAVAILABLE",
    "LIBRARY_PATH_TOO_LONG",
    "LIBRARY_PATH_UNSAFE",
    "LIBRARY_POLICY_INVALID",
    "LIBRARY_POLICY_UNTRUSTED",
    "LIBRARY_READ_FAILED",
    "LIBRARY_UNEXPLAINED_ENTRIES",
    "LIBRARY_WRITE_FAILED",
    "RECORD_CORRUPT",
    "RECORD_INVALID",
    "RECORD_LINK_MISSING",
    "RECORD_NOT_FOUND",
    "REF_KIND_MISMATCH",
    "REF_NAME_INVALID",
    "REF_NAME_RESERVED",
    "USAGE_CODES",
    "LibraryError",
    "library_error",
]

RECORD_CORRUPT = runtime.RECORD_CORRUPT
RECORD_INVALID = runtime.RECORD_INVALID
LIBRARY_WRITE_FAILED = warning.LIBRARY_WRITE_FAILED

LIBRARY_BUSY = "library_busy"
LIBRARY_LOCK_UNAVAILABLE = "library_lock_unavailable"
# The index (a cache) failed after the lock was taken: corrupt pages, or any other SQLite error
# such as a full disk. Callers treat the index as stale and read the object files.
LIBRARY_INDEX_CORRUPT = "library_index_corrupt"
LIBRARY_INDEX_FAILED = "library_index_failed"
LIBRARY_PATH_TOO_LONG = "library_path_too_long"
# A path under the library runs through a link, a junction or a non-folder, or leaves the root:
# refused before any read, write or remove, so nothing outside the library is touched.
LIBRARY_PATH_UNSAFE = "library_path_unsafe"
LIBRARY_LAYOUT_NEWER = "library_layout_newer"
RECORD_LINK_MISSING = "record_link_missing"
RECORD_NOT_FOUND = "record_not_found"
# A ref kind that is not a registered kind, or a name outside the ref grammar (plan 4.5).
REF_NAME_INVALID = "ref_name_invalid"
# A ref may point only at a record of its own kind (`scan-set/main` names a scan-set record).
REF_KIND_MISMATCH = "ref_kind_mismatch"
# A one-part ref name that is a scope other refs live under (`scan-set/baseline/<slug>`).
REF_NAME_RESERVED = "ref_name_reserved"
# `.decoy/library.yaml` is unreadable, not YAML, or fails the policy model (field names only).
LIBRARY_POLICY_INVALID = "library_policy_invalid"
# `library.yaml` owned by another user (the project marker rule, git `safe.directory`).
LIBRARY_POLICY_UNTRUSTED = "library_policy_untrusted"
# An object file exists but cannot be read (permissions, I/O error); not corruption.
LIBRARY_READ_FAILED = "library_read_failed"
# A library file larger than its cap: refused unread, so a planted huge file cannot exhaust memory.
LIBRARY_FILE_TOO_LARGE = "library_file_too_large"


# prune or export met an entry it cannot account for (a ref it cannot read, a record file with
# no index row, a link or pipe among the objects): acting could delete or drop what that entry
# protects, so `--yes` and export refuse until `decoy library fsck` explains or repairs it.
LIBRARY_UNEXPLAINED_ENTRIES = "library_unexplained_entries"
# `export --output` names a file inside the library or its scratch area, or a symlink.
EXPORT_DESTINATION_UNSAFE = "export_destination_unsafe"
# export would write a set whose records link outside it; refused before anything is written.
EXPORT_NOT_CLOSED = "export_not_closed"

# Codes that describe what the user typed; every other code is the library's own state. The
# commands exit `EXIT_USAGE` for these and `EXIT_RUNTIME` for the rest (`_cli.LibraryCommand`).
USAGE_CODES = frozenset(
    {
        REF_NAME_INVALID,
        REF_NAME_RESERVED,
        REF_KIND_MISMATCH,
        LIBRARY_PATH_TOO_LONG,
        LIBRARY_POLICY_INVALID,
        LIBRARY_POLICY_UNTRUSTED,
        EXPORT_DESTINATION_UNSAFE,
    }
)


class LibraryError(SafeMessageError):
    """A library operation failed. `code` is one of the constants above; `error_class` names the
    underlying exception's class, or is empty when there was none. `fields` are dotted field
    locations (a policy file's keys), never values. The text is typed."""

    def __init__(self, code: str, error_class: str = "", fields: tuple[str, ...] = ()) -> None:
        super().__init__(library_failure(code, error_class, fields), site="library.error")
        self.code = code
        self.error_class = error_class
        self.fields = fields


def library_error(code: str, exc: BaseException | None = None) -> LibraryError:
    """The one builder: the code and, when given, the class name of `exc`; never its text."""
    return LibraryError(code, type(exc).__name__ if exc is not None else "")


# --- the text of every `decoy library` refusal, as typed text ---------------------------------
# Each sentence is written once here, from a literal. A code, a class name, a record kind or a
# policy field reaches the text only through a checked slot.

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
