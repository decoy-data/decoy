"""The one reader for small bookkeeping files the CLI trusts: project markers, claims and `LATEST`.

A planted symlink, Windows reparse point, FIFO or device at one of these paths must never be read
through. The path is checked with `lstat` first and refused unless it is a plain regular file, so
the guarantee does not depend on `O_NOFOLLOW` (absent on Windows, and Python documents it as
platform-dependent). The open then adds `O_NOFOLLOW`, `O_NONBLOCK` and `O_NOCTTY` where the
platform has them, and the opened descriptor must be the same regular file `lstat` saw, so a swap
between the check and the open is refused too (CERT FIO01-C: judge the descriptor, not the path).
`tests/sentry/io_policy/test_small_file_reader.py` keeps every other module under `cli/` from
building its own no-follow open.
`replaceable_export` stands here too: what an export may replace is read before it is judged.
"""

from __future__ import annotations

import os
import stat
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

# Not in `stat` on POSIX builds; the Windows value.
_REPARSE_POINT = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)


class UnsafeFileError(Exception):
    """Something other than a plain regular file is at the path, or it could not be read."""


# One limit for every bookkeeping file (claims, `LATEST`). The engine's `POINTER_LIMIT` is the same
# 4096 but is not exported, so a `LATEST` over this size is one the engine refuses too.
SMALL_FILE_MAX_BYTES = 4096


@dataclass(frozen=True)
class SmallFile:
    """At most the requested number of bytes, with the size and owner the descriptor reported."""

    data: bytes
    size: int
    uid: int


def _plain_regular(info: os.stat_result) -> bool:
    reparse = getattr(info, "st_file_attributes", 0) & _REPARSE_POINT
    return stat.S_ISREG(info.st_mode) and not reparse


def _open_checked(path: Path) -> tuple[int, os.stat_result] | None:
    """A descriptor of the plain regular file at `path` and what it reported; None when nothing
    is there, `UnsafeFileError` for anything else."""
    try:
        before = os.lstat(path)
    except (FileNotFoundError, NotADirectoryError):
        return None
    except OSError as exc:
        raise UnsafeFileError from exc
    if not _plain_regular(before):
        raise UnsafeFileError
    flags = (
        os.O_RDONLY
        | getattr(os, "O_NOFOLLOW", 0)
        | getattr(os, "O_NONBLOCK", 0)
        | getattr(os, "O_NOCTTY", 0)
        | getattr(os, "O_BINARY", 0)
    )
    try:
        fd = os.open(path, flags)
        info = os.fstat(fd)
    except OSError as exc:
        raise UnsafeFileError from exc
    if (info.st_dev, info.st_ino) != (before.st_dev, before.st_ino) or not _plain_regular(info):
        os.close(fd)
        raise UnsafeFileError
    return fd, info


def read_small_file(path: Path, max_bytes: int) -> SmallFile | None:
    """The first `max_bytes` of the regular file at `path`; None when nothing is there.

    Raises `UnsafeFileError` for a symlink, reparse point, FIFO, device, directory, a file that
    changed between the check and the open, or one that cannot be read.
    """
    opened = _open_checked(path)
    if opened is None:
        return None
    fd, info = opened
    try:
        return SmallFile(os.read(fd, max_bytes), info.st_size, info.st_uid)
    except OSError as exc:
        raise UnsafeFileError from exc
    finally:
        os.close(fd)


def read_small_bytes(path: Path) -> bytes | None:
    """At most `SMALL_FILE_MAX_BYTES` of the regular file at `path`, else None.

    None covers a missing or unreadable file and anything that is not a plain regular file, so a
    planted link, pipe or device in a run's bookkeeping files is never read through.
    """
    try:
        found = read_small_file(path, SMALL_FILE_MAX_BYTES)
    except UnsafeFileError:
        return None
    return found.data if found is not None else None


def replaceable_export(path: Path) -> bool:
    """A regular file that is empty, or an export that reads back whole: what an export may
    replace. A file that cannot be read is not."""
    from decoy_engine import RecordError

    try:
        opened = _open_checked(path)
        if opened is None:
            return False
        with os.fdopen(opened[0], "rb") as handle:
            return opened[1].st_size == 0 or _whole_export(handle)
    except (OSError, UnsafeFileError, RecordError, RecursionError, ValueError):
        return False


def _whole_export(lines: Iterable[bytes]) -> bool:
    """Whether the engine's export reader takes every line, and as many records as the header
    says: a note added by hand, a lost line or an altered one is not."""
    from decoy_engine import records

    items = records.read_export(lines)
    header = next(items)
    found = 0
    for item in items:
        if isinstance(item, records.BadLine):
            return False
        if isinstance(item, records.ExportedLog) and not item.verified:
            return False
        found += isinstance(item, records.ExportedRecord)
    return found == header.record_count
