"""The operands one invocation received, so a refusal can tell them from names it may show.

A command line, an environment value or a prompt answer is data the user typed. When a check
rejects it, the refusal must not print it back. This package keeps a per-invocation record of
what the user supplied. A name, token or path slot compares its text with the record and
withholds a match (`matches`).

Scope: `operand_scope()` opens a record and restores the previous one in a `finally`. A call
outside a scope records nothing and matches nothing. The record lives in memory only and is
never logged or written.

The package imports the standard library only, so every layer can use it and it imports no UI
or Typer code. `_identity` holds the table-identity admission rule; it reads the engine only when
a check runs.
"""

from __future__ import annotations

import contextvars
import os
import unicodedata
from collections.abc import Iterator
from contextlib import contextmanager
from enum import Enum
from pathlib import Path

__all__ = [
    "TABLE_NAME_REFUSED",
    "Owned",
    "PublicLocation",
    "RunScope",
    "Source",
    "active",
    "config_dir",
    "config_plain_text",
    "config_text",
    "default_report",
    "integrity_out",
    "matches",
    "name_refused",
    "operand_refused",
    "operand_scope",
    "operand_text",
    "out_dir",
    "owned",
    "record",
    "refuse_api_identities",
    "refused_table_identity",
    "result_file",
    "run_folder",
    "run_scope",
    "strict_report",
    "target",
]


class Source(str, Enum):
    """Where an operand came from."""

    COMMAND_LINE = "command_line"
    ENVIRONMENT = "environment"
    PROMPT = "prompt"


_FORMS_LIMIT = 4096
_forms: contextvars.ContextVar[set[str] | None] = contextvars.ContextVar(
    "decoy_operand_forms", default=None
)


def _fold(text: str) -> str:
    """The comparison spelling: NFKC, then case folded."""
    return unicodedata.normalize("NFKC", text).casefold()


def _forms_of(raw: str) -> set[str]:
    """Every spelling of one operand a later slot could show: the text, name, stem, resolved path."""
    out = {raw}
    if raw and "\x00" not in raw:
        path = Path(raw)
        out.update((path.name, path.stem))
        try:
            out.add(str(path.resolve()))
        except (OSError, RuntimeError, ValueError):
            pass
        out.add(os.path.normpath(raw))
    return {_fold(form) for form in out if form}


class Owned(str):
    """A word a registry or a validated reader returned, as opposed to one the user typed.

    It is built only by `owned`, which the owner of the lookup calls with the entry it selected.
    A name, token or path slot unwraps it and skips the operand comparison: the same word typed
    by the user and found in a registry is shown once, because the registry supplied it.
    """

    __slots__ = ()

    def __new__(cls, value: str, key: object = None) -> Owned:
        if key is not _OWNER_KEY:
            raise TypeError("build an owned word with operands.owned")
        return super().__new__(cls, value)

    def __reduce__(self) -> tuple[object, tuple[str]]:
        return (str, (str(self),))


_OWNER_KEY = object()


def owned(entry: str) -> Owned:
    """Mark `entry`, a member the owning registry or validated reader returned, as source-owned.

    The caller passes the selected entry itself, never the user's candidate: ranking and lookup
    stay with the registry, and a caller cannot supply its own domain built from the command line.
    """
    if type(entry) is not str and not isinstance(entry, Owned):
        raise TypeError("owned takes the entry a registry returned")
    return Owned(str(entry), _OWNER_KEY)


def active() -> bool:
    """Whether a scope is open."""
    return _forms.get() is not None


def record(value: object, source: Source) -> None:
    """Keep a string, a path or a repeated value of these as an operand. Outside a scope: nothing.

    Booleans, numbers and `None` are flags or defaults, never operands, so they are skipped.
    """
    forms = _forms.get()
    if forms is None:
        return
    if isinstance(value, (list, tuple, set, frozenset)):
        for item in value:
            record(item, source)
        return
    if isinstance(value, os.PathLike):
        value = os.fspath(value)
    if isinstance(value, bytes) or not isinstance(value, str) or not value:
        return
    if len(forms) < _FORMS_LIMIT:
        forms.update(_forms_of(value))


def matches(text: str) -> bool:
    """Whether `text` is the same word as an operand of this invocation, in any recorded spelling.

    A source-owned word (`owned`) never matches: its registry supplied it."""
    if isinstance(text, Owned):
        return False
    forms = _forms.get()
    if not forms or not isinstance(text, str) or not text:
        return False
    return _fold(text) in forms


@contextmanager
def operand_scope() -> Iterator[None]:
    """Open an empty record for one invocation and restore the previous one on exit."""
    token = _forms.set(set())
    try:
        yield
    finally:
        _forms.reset(token)


from decoy.operands._identity import (  # noqa: E402
    TABLE_NAME_REFUSED,
    config_plain_text,
    config_text,
    name_refused,
    operand_refused,
    operand_text,
    refuse_api_identities,
    refused_table_identity,
)
from decoy.operands._location import (  # noqa: E402  (after Owned: the module imports it)
    PublicLocation,
    RunScope,
    config_dir,
    default_report,
    integrity_out,
    out_dir,
    result_file,
    run_folder,
    run_scope,
    strict_report,
    target,
)
