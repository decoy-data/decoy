"""The record store: `put`, `get`, `resolve` and the ref entry points over content-addressed object files.

The shape is git's object store: immutable objects named by their content hash under a two-hex
fan-out (`objects/ab/<62 hex>.json`), written to a temp file and moved into place without ever
replacing a file. An existing object is success only when it passes the one id rule
(`decoy_engine.records.record_id`, which `records.decode` also applies: parse, drop `id`,
canonicalize, hash), so a CRLF checkout of a valid record is fine and a different file under the
same name is `record_corrupt` (plan 4.3, 4.8). A record may only link to records already stored
(plan 4.3): ids hash their links, so the link graph has no cycles by construction. Record writes
take no lock (plan 4.8); the index row is inserted only after the object exists, and a failed
insert never fails the put (the next locked open catches up, plan 4.4).

`open_library` probes for a network filesystem and runs the index freshness sync once. A remote
root or an index that cannot be locked puts the library in degraded mode (plan 4.8): `put` still
works, ref updates refuse with `library_lock_unavailable`, and queries parse the object files.

`put` is the only writer under `library/objects/` and `records.encode` is called only here
(G-LIB-WRITER, tests/sentry/io_policy/test_library_writer.py). Plan sections 4.2, 4.3, 4.5, 4.8
and 4.9 of `plan/local-record-library:docs/plans/2026-11-05-local-record-library.md`.
"""

from __future__ import annotations

import contextlib
import json
import os
import sqlite3
from collections.abc import Callable
from contextlib import AbstractContextManager
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path

from decoy_engine import DecodedRecord, OpaqueRecord, RecordError, RecordNeedsNewer, records

from decoy.cli.io import LayoutWarning, ensure_decoy_dir, write_decoy_gitignore
from decoy.cli.library import _index
from decoy.cli.library._errors import (
    LIBRARY_FILE_TOO_LARGE,
    LIBRARY_LAYOUT_DAMAGED,
    LIBRARY_LAYOUT_NEWER,
    LIBRARY_LOCK_UNAVAILABLE,
    LIBRARY_PATH_UNSAFE,
    LIBRARY_WRITE_FAILED,
    RECORD_CORRUPT,
    RECORD_INVALID,
    RECORD_LINK_MISSING,
    RECORD_NOT_FOUND,
    LibraryError,
    library_error,
)
from decoy.cli.library._fs import (
    ensure_private_dir,
    entries,
    entry_of,
    kind_of,
    read_capped,
    write_dotfile_once,
    write_once,
)
from decoy.cli.library._index import IndexRow
from decoy.cli.library._paths import (
    GITATTRIBUTES,
    GITATTRIBUTES_TEXT,
    ID_PREFIX,
    LAYOUT_FILE,
    LAYOUT_VERSION,
    LIBRARY,
    OBJECTS,
    SCRATCH,
    TMP,
    check_root_budget,
    id_from_name,
    is_project_folder,
    object_path,
    record_digest,
    record_prefix,
)
from decoy.cli.library._refs import read_ref, set_ref
from decoy.cli.library._remote import remote_filesystem
from decoy.cli.library._scratch import DeleteReport, ScratchAllocation, allocate, delete_tree

__all__ = ["Library", "PutResult", "open_library"]

# Records hold names, counts and digests only; 16 MiB is far above any real one and keeps a
# planted file from being read whole. `put` refuses a record it could not read back.
MAX_RECORD_BYTES = 16 * 1024 * 1024
MAX_LAYOUT_BYTES = 4096

Decoded = DecodedRecord | OpaqueRecord | RecordNeedsNewer
Probe = Callable[[Path], "str | None"]
REMOTE_FILESYSTEM = "remote_filesystem"
LOCK_UNAVAILABLE = "lock_unavailable"


def layout_fault(data: bytes) -> str | None:
    """Why this `LAYOUT` content cannot be written to, or None: a later version's number is
    "newer", anything that is not a version number is "damaged"."""
    found: object = None
    with contextlib.suppress(ValueError, RecursionError):
        found = json.loads(data)
    version = found.get("layout") if isinstance(found, dict) else None
    if type(version) is not int or version < LAYOUT_VERSION:
        return LIBRARY_LAYOUT_DAMAGED
    return None if version == LAYOUT_VERSION else LIBRARY_LAYOUT_NEWER


@dataclass(frozen=True)
class PutResult:
    """`created` is False when the record was already stored (the same id is the same bytes).
    `warnings` are project-layout warnings from the first write (a `.gitignore` it could not
    write)."""

    id: str
    created: bool
    warnings: tuple[LayoutWarning, ...] = ()


class Library:
    """One library root. Build it with `open_library`; setup runs once, on the first `put`.

    `degraded` is None, `"remote_filesystem"` (with `filesystem` naming it) or
    `"lock_unavailable"`. `stale` is True when the index could not be caught up this time (the
    lock was busy); queries then read the object files.
    """

    def __init__(self, root: Path) -> None:
        self.root = root
        self._library = root / LIBRARY
        self._objects = self._library / OBJECTS
        self._tmp = self._library / TMP
        self._ready = False
        self.layout_warnings: tuple[LayoutWarning, ...] = ()
        self.degraded: str | None = None
        self.filesystem: str | None = None
        self.stale = False

    def _open(self, probe: Probe) -> None:
        self.filesystem = probe(self.root)
        if self.filesystem is not None:
            self.degraded = REMOTE_FILESYSTEM
        elif self.present:
            self._catch_up()

    def _catch_up(self) -> None:
        """The freshness sync under the lock (plan 4.4); a missing or corrupt index is rebuilt."""
        code: str | None = None
        try:
            _index.run_locked(self._library, self._sync_all)
        except LibraryError as exc:
            code = exc.code
        if code == LIBRARY_LOCK_UNAVAILABLE:
            self.degraded = LOCK_UNAVAILABLE
        elif code is not None:
            self.stale = True

    def object_path(self, record_id: str) -> Path | None:
        """Where the object file for this full id lives (whether or not it exists)."""
        digest = record_digest(record_id)
        return None if digest is None else self._object(digest)

    def index_row(self, record_id: str) -> IndexRow | None:
        """The index row for a stored object, read from its file (see `_index_row`)."""
        return self._index_row(record_id)

    def _sync_all(self, conn: sqlite3.Connection) -> None:
        _index.ensure_schema(conn)
        _index.sync(conn, _index.object_ids(self.root, self._objects), self._index_row)

    def _ready_index(self, conn: sqlite3.Connection) -> None:
        """The schema in place; a schema just (re)built is filled from the objects at once, so
        a rebuild in the middle of a process never answers with an empty index."""
        if _index.ensure_schema(conn):
            _index.sync(conn, _index.object_ids(self.root, self._objects), self._index_row)

    def _index_row(self, record_id: str) -> IndexRow | None:
        """The row for a stored object, or None when it is corrupt or of an unreadable major
        (fsck reports those)."""
        try:
            decoded = self.get(record_id)
        except LibraryError:
            return None
        if isinstance(decoded, RecordNeedsNewer) and not decoded.verified:
            return None
        digest = record_digest(record_id) or ""
        found = entry_of(self.root, self._object(digest))
        if found is None or found.kind != "file":
            return None
        size = found.size
        return _index.row_from(decoded.raw, size, isinstance(decoded, DecodedRecord))

    def _index_put(self, row: IndexRow) -> None:
        if self.degraded is not None:
            return

        def work(conn: sqlite3.Connection) -> None:
            self._ready_index(conn)
            _index.insert(conn, row)

        try:
            _index.run_locked(self._library, work)
        except LibraryError:
            self.stale = True  # the object is stored; the next locked open inserts the row

    def scratch(
        self, owner: str, invocation_id: str, *, ttl: timedelta | None = None
    ) -> AbstractContextManager[ScratchAllocation]:
        """A protected scratch allocation for rows (plan 4.6, 4.7), from the engine allocator.

        With no `ttl` it is staging, removed when the block exits on success or error, with
        files another program holds open reported in `.report` and left for a later cleanup.
        With a `ttl` it is kept under `scratch/<owner>-<invocation_id>` (sample output). Raises
        `LibraryError` (`scratch_acl_failed`, `scratch_unsafe`) before the block runs, leaving
        no directory, or `ValueError` for an owner outside `[a-z0-9][a-z0-9-]{0,31}`.
        """
        return allocate(self, owner, invocation_id, ttl)

    def delete_scratch(self, path: Path) -> DeleteReport:
        """Best-effort delete of a folder inside `scratch/`; held-open files are reported."""
        scratch = Path(os.path.normpath(self.root / SCRATCH))
        target = Path(os.path.normpath(path))
        if scratch not in target.parents:  # by text: a link is judged by `_fs`, never resolved
            raise ValueError("only a folder inside scratch/ can be deleted here")
        return delete_tree(self.root, target)

    def has(self, record_id: str) -> bool:
        """Whether an object file exists for this full id (no read)."""
        digest = record_digest(record_id)
        return digest is not None and self._stored(digest)

    def rebuild_index(self) -> None:
        """Drop the index and rebuild it from the object files, under the lock (fsck --repair).
        Raises `LibraryError` when the lock cannot be taken."""

        def work(conn: sqlite3.Connection) -> None:
            _index.rebuild(conn)
            _index.sync(conn, _index.object_ids(self.root, self._objects), self._index_row)

        _index.run_locked(self._library, work)
        self.stale = False

    def rows(
        self, *, kind: str | None = None, pipeline: str | None = None, table: str | None = None
    ) -> list[IndexRow]:
        """Rows matching the filters, oldest first. From the index; when the library is
        degraded or the index is stale, from the object files."""
        return _index.select(self._all_rows(), kind=kind, pipeline=pipeline, table=table)

    def latest(
        self, kind: str, *, pipeline: str | None = None, table: str | None = None
    ) -> str | None:
        """The virtual `latest` (plan 4.5): the largest `(created_at, id)` of `kind`."""
        return _index.latest(self._all_rows(), kind=kind, pipeline=pipeline, table=table)

    def _all_rows(self) -> list[IndexRow]:
        if not self.present:
            return []
        if self.degraded is None and not self.stale:

            def work(conn: sqlite3.Connection) -> list[IndexRow]:
                self._ready_index(conn)
                return _index.all_rows(conn)

            rows: list[IndexRow] | None = None
            try:
                rows = _index.run_locked(self._library, work)
            except LibraryError:
                rows = None
            if rows is not None:
                return rows
        loaded = (self._index_row(i) for i in sorted(_index.object_ids(self.root, self._objects)))
        return [row for row in loaded if row is not None]

    @property
    def present(self) -> bool:
        """Whether `library/` exists; `library_path_unsafe` when it is a link or not a folder,
        so nothing under an outside folder is read, locked or written."""
        found = kind_of(self.root, self._library)
        if found is None:
            return False
        if found != "dir":
            raise LibraryError(LIBRARY_PATH_UNSAFE)
        return True

    def _stored(self, digest: str) -> bool:
        """An object file for these digits: a regular file reached through real folders (a
        linked object or folder is not stored; a link above it is `library_path_unsafe`)."""
        found = entry_of(self.root, self._object(digest))
        return found is not None and found.kind == "file"

    def _object(self, digest: str) -> Path:
        return object_path(self._objects, digest)

    def put(self, envelope: records.RecordEnvelope) -> PutResult:
        """Store a built envelope; storing it again is success. Raises `LibraryError`."""
        digest = (
            record_digest(envelope.id) if isinstance(envelope, records.RecordEnvelope) else None
        )
        if digest is None:
            raise LibraryError(RECORD_INVALID)
        for link in envelope.links:
            target = record_digest(link.id)
            if target is None or not self._stored(target):
                raise LibraryError(RECORD_LINK_MISSING)
        warnings = self.prepare()
        data = records.encode(envelope)
        if len(data) > MAX_RECORD_BYTES:
            raise LibraryError(LIBRARY_FILE_TOO_LARGE)
        stored = self._object(digest)
        ensure_private_dir(self.root, stored.parent)
        created = write_once(self.root, stored.parent, stored.name, data, tmp_dir=self._tmp)
        if not created:
            self._verify(self.root, stored, envelope.id)
        self._index_put(_index.row_from(envelope.to_dict(), len(data), True))
        return PutResult(envelope.id, created, warnings)

    def get(self, record_id: str) -> Decoded:
        """The verified record stored under this full id. Raises `LibraryError`:
        `record_not_found`, `record_corrupt` (the content is not this record) or the engine's
        `record_invalid` (a payload its read model refuses).

        `records.decode` applies the one id rule and returns the typed view with the raw
        envelope, an `OpaqueRecord` for a kind this version does not know, or
        `RecordNeedsNewer`. This is the one library read (G-ONE-SCAN-READER exempts this file).
        """
        digest = record_digest(record_id)
        data = (
            None
            if digest is None
            else read_capped(self.root, self._object(digest), MAX_RECORD_BYTES)
        )
        if data is None:
            raise LibraryError(RECORD_NOT_FOUND)
        failure: RecordError | None = None
        decoded: Decoded | None = None
        try:
            decoded = records.decode(data)
        except RecordError as exc:
            failure = exc
        if failure is not None:
            raise library_error(failure.code, failure)
        if decoded is None or decoded.id != record_id or not getattr(decoded, "verified", True):
            raise LibraryError(RECORD_CORRUPT)
        return decoded

    def resolve(self, text: str) -> tuple[str, ...]:
        """Every stored id that `text` (a full id, or 8 or more hex digits) is a prefix of.

        Empty for no match or for text that is not a prefix; more than one means ambiguous.
        """
        digest = record_prefix(text)
        if digest is None:
            return ()
        fan = self._objects / digest[:2]
        listed = entries(self.root, fan) or []
        found = (id_from_name(fan.name, e.name) for e in listed if e.kind == "file")
        return tuple(
            sorted(i for i in found if i is not None and i[len(ID_PREFIX) :].startswith(digest))
        )

    @property
    def library_dir(self) -> Path:
        return self._library

    @property
    def tmp_dir(self) -> Path:
        return self._tmp

    def set_ref(self, kind: str, name: str, record_id: str) -> None:
        """Point `refs/<kind>/<name>` at a stored record, under the library lock (plan 4.5)."""
        set_ref(self, kind, name, record_id)

    def read_ref(self, kind: str, name: str) -> str | None:
        """The record id `refs/<kind>/<name>` holds, or None when the ref is not set."""
        return read_ref(self, kind, name)

    def prepare(self) -> tuple[LayoutWarning, ...]:
        """Make the root, its git files, `library/`, `tmp/`, `LAYOUT` and `objects/`, once."""
        if self._ready:
            return ()
        warnings: tuple[LayoutWarning, ...] = ()
        ensure_private_dir(self.root, self.root)
        if is_project_folder(self.root):
            failure: OSError | None = None
            try:
                warnings = ensure_decoy_dir(self.root.parent)
            except OSError as exc:
                failure = exc
            if failure is not None:
                raise library_error(LIBRARY_WRITE_FAILED, failure)
        else:  # a `--library DIR` or `DECOY_LIBRARY` root: the same git files, once, if absent
            warnings = write_decoy_gitignore(self.root)
        write_dotfile_once(self.root, self.root / GITATTRIBUTES, GITATTRIBUTES_TEXT.encode("utf-8"))
        ensure_private_dir(self.root, self._library)
        ensure_private_dir(self.root, self._tmp)
        self._check_layout()
        ensure_private_dir(self.root, self._objects)
        self._ready = True
        self.layout_warnings = warnings
        return warnings

    def _check_layout(self) -> None:
        """Write `LAYOUT` once; refuse a library whose layout this version does not write."""
        layout = records.canonical_bytes({"layout": LAYOUT_VERSION})
        if write_once(self.root, self._library, LAYOUT_FILE, layout, tmp_dir=self._tmp):
            return
        data = read_capped(self.root, self._library / LAYOUT_FILE, MAX_LAYOUT_BYTES)
        fault = layout_fault(data or b"")
        if fault is not None:
            raise LibraryError(fault)

    @staticmethod
    def _verify(root: Path, path: Path, record_id: str) -> None:
        """An existing object is the same record only if its parsed content has this id.

        Parsing first means a CRLF or re-indented copy keeps its id. Only the id is checked: a
        record of a kind or major this version cannot read is still the same bytes.
        """
        data = read_capped(root, path, MAX_RECORD_BYTES)
        parsed: object = None
        try:
            parsed = json.loads(data) if data is not None else None
        except ValueError:
            parsed = None
        same = False
        if isinstance(parsed, dict) and parsed.get("id") == record_id:
            try:
                same = records.record_id(parsed) == record_id
            except (TypeError, ValueError):  # NaN, or a value JSON cannot hold
                same = False
        if not same:
            raise LibraryError(RECORD_CORRUPT)


def open_library(root: Path, *, probe: Probe | None = None) -> Library:
    """The library at `root` (from `resolve_root`). Checks the Windows path budget, probes for a
    network filesystem (`probe`, default `_remote.remote_filesystem`) and, when the library
    exists, catches the index up with the object files. Creates nothing for a new library until
    the first `put`."""
    check_root_budget(root)
    library = Library(root)
    library._open(probe or remote_filesystem)
    return library
