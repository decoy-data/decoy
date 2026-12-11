"""Text helpers for the QA finding code: how submitted bytes read as text, and how a record is
written as TOML (plan 5.6).

`findings.py` holds the rules (kinds, grammars, needles, the refusal set). This module holds the
mechanics that have no policy of their own, so the rules file stays small. `Refused` is the one
error for a record or text that was turned away. Its message never holds the offending text, and
callers raise it outside any handler so it has no `__cause__` or `__context__`.
"""

from __future__ import annotations

import errno
import math
import os
import stat
from collections.abc import Mapping
from pathlib import Path

from scripts.qa import io

# What opening a submitted entry reports when it is a link, a socket or a device: the tester's
# doing, so a refusal. Any other open error is the host's fault.
NOT_A_FILE = frozenset({errno.ELOOP, errno.ENXIO, errno.ENODEV, errno.EISDIR})


class Refused(ValueError):
    """A record or text was refused. The message never holds the offending text."""


def decodings(blob: bytes) -> list[str]:
    """The ways a byte string can read as text.

    UTF-8, plus Latin-1 when it is not valid UTF-8, plus UTF-32 or UTF-16 when a BOM says so (and
    UTF-16 either way round when it holds NULs).
    """
    try:
        texts = [blob.decode("utf-8")]
    except UnicodeDecodeError:
        texts = [blob.decode("utf-8", "replace"), blob.decode("latin-1")]
    if blob[:4] in (b"\xff\xfe\x00\x00", b"\x00\x00\xfe\xff"):
        texts.append(blob.decode("utf-32", "replace"))
    elif blob[:2] in (b"\xff\xfe", b"\xfe\xff"):
        texts.append(blob.decode("utf-16", "replace"))
    elif b"\x00" in blob:
        texts += [blob.decode("utf-16-le", "replace"), blob.decode("utf-16-be", "replace")]
    return texts


def unencodable(text: str) -> bool:
    """True for text that cannot be stored as UTF-8 (a lone surrogate)."""
    try:
        text.encode("utf-8")
    except UnicodeEncodeError:
        return True
    return False


def strings(value: object) -> list[str]:
    """Every string inside a value, however deeply nested."""
    if isinstance(value, str):
        return [value]
    if isinstance(value, Mapping):
        return [t for k, v in value.items() for t in strings(k) + strings(v)]
    if isinstance(value, list | tuple | set):
        return [t for v in value for t in strings(v)]
    return []


_ESCAPES = {
    '"': '\\"',
    "\\": "\\\\",
    "\b": "\\b",
    "\t": "\\t",
    "\n": "\\n",
    "\f": "\\f",
    "\r": "\\r",
}


def _toml_value(value: object) -> str:
    """A TOML basic string, integer, finite float or boolean. Non-BMP text is written as it is
    (UTF-8), never as a JSON surrogate pair, which TOML cannot read."""
    if type(value) is bool:
        return "true" if value else "false"
    if type(value) is int:
        return str(value)
    if type(value) is float and math.isfinite(value):
        return repr(value)
    if type(value) is not str:
        raise Refused("a value has a type the record cannot hold")
    out = []
    for ch in value:
        if ch in _ESCAPES:
            out.append(_ESCAPES[ch])
        elif ord(ch) < 0x20 or ord(ch) == 0x7F:
            out.append(f"\\u{ord(ch):04x}")
        else:
            out.append(ch)
    return '"' + "".join(out) + '"'


def render(doc: Mapping[str, object], version: int) -> bytes:
    """The record as TOML bytes, `schema_version` first."""
    lines = [f"schema_version = {version}"]
    lines += [f"{name} = {_toml_value(v)}" for name, v in doc.items() if name != "schema_version"]
    return ("\n".join(lines) + "\n").encode("utf-8")


def utf8(blob: bytes) -> str:
    """The bytes as text, or a refusal when they are not valid UTF-8."""
    text = blob.decode("utf-8", "surrogateescape")
    if unencodable(text):
        raise Refused("a submitted file is not valid text")
    return text


def read_inbox_file(path: Path, limit: int) -> bytes:
    """Read one exported inbox file: a regular file, never a link, of at most `limit` bytes.

    A tester controls the inbox, so the file is opened once without following a link and without
    blocking (`io.open_read_nofollow`), then `fstat` on that descriptor decides: a FIFO, a device
    or a folder is refused, and nothing swapped in after a path check can be read. A file over its
    limit is refused before it is held in memory in full. Messages never name the file.

    Only a structural problem is a `Refused`. An operational error (permission, I/O, a missing
    file) is raised as the `OSError` it is, so a caller never treats a failed read as a refusal and
    throws the submission away.
    """
    try:
        fd = io.open_read_nofollow(path)
    except OSError as exc:
        if exc.errno not in NOT_A_FILE:
            raise  # a read fault is not a verdict on the file: the caller must not discard it
        raise Refused("an inbox file cannot be opened as a regular file") from None
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise Refused("an inbox file is not a regular file")
        chunks: list[bytes] = []
        total = 0
        while total <= limit:
            chunk = os.read(fd, limit + 1 - total)
            if not chunk:
                break
            chunks.append(chunk)
            total += len(chunk)
    finally:
        os.close(fd)
    if total > limit:
        raise Refused("an inbox file is over its size limit")
    return b"".join(chunks)
