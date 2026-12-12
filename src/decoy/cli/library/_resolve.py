"""Turn what a user typed into one record id (plan 4.5): an id, a prefix, a ref, or `latest`.

- `sha256:<64 hex>` or any unique prefix of 8 or more hex digits, with or without `sha256:`, as
  git allows abbreviated object names; several matches are refused, never the first taken.
- `<kind>/<name>` or `<kind>/<scope>/<name>`: a stored ref.
- `<kind>/latest` and `<kind>/latest~N`: the newest record of that kind by `(created_at, id)`,
  and the N-th before it (git's `HEAD~N`); computed from the index, never stored.

Messages name the problem, never the typed text.
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

from decoy._safe_messages import message_of, store_text
from decoy.cli.library import _text
from decoy.cli.library._errors import LibraryError
from decoy.cli.library._paths import record_prefix
from decoy.cli.library._refs import LATEST

if TYPE_CHECKING:
    from decoy._safe_messages import SafeText
    from decoy.cli.library._store import Library

__all__ = ["TargetError", "resolve_target"]

_LATEST = re.compile(rf"{LATEST}(?:~([0-9]{{1,6}}))?")


class TargetError(Exception):
    """The text names no record, or more than one. The message is typed text."""

    def __init__(self, text: SafeText) -> None:
        store_text(self, text, site="library.target")
        kept = message_of(self)
        super().__init__(*(() if kept is None else (str(kept),)))


def resolve_target(library: Library, text: str) -> str:
    """The one record id `text` names. Raises `TargetError`."""
    if "/" in text:
        kind, _, name = text.partition("/")
        found = _LATEST.fullmatch(name)
        if found is not None:
            return _latest(library, kind, int(found.group(1) or 0))
        code: str | None = None
        rid: str | None = None
        try:
            rid = library.read_ref(kind, name)
        except LibraryError as exc:
            code = exc.code
        if code is not None:
            raise TargetError(_text.not_a_ref_name(code))
        if rid is None:
            raise TargetError(_text.no_ref_set())
        return rid
    if record_prefix(text) is None:
        raise TargetError(_text.id_shape())
    matches = library.resolve(text)
    if not matches:
        raise TargetError(_text.no_record_with_id())
    if len(matches) > 1:
        raise TargetError(_text.ambiguous_prefix(len(matches)))
    return matches[0]


def _latest(library: Library, kind: str, back: int) -> str:
    rows = library.rows(kind=kind)
    if back >= len(rows):
        raise TargetError(_text.latest_missing(LATEST, len(rows), back))
    return rows[-1 - back].id
