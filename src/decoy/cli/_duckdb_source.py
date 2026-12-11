"""Acquire a DuckDB relation into a temporary Parquet file for `decoy run`.

Database input follows the engine's established snapshot-to-Parquet pattern
(`decoy_engine.connectors.postgres_snapshot.snapshot_tables_to_parquet`): DuckDB
owns the read and the type mapping, Decoy stages the relation to a Parquet file,
and the normal file-based masking path runs over that Parquet unchanged. The CLI
never adds a new engine source format (the engine's `SourceDescriptor` stays a
closed file/s3/gcs union) and never accepts a raw user SQL string -- only a
structured relation identifier, matched against the catalog and double-quoted --
so there is no SQL-injection surface from the flag.

Scope note: the relation can be a VIEW, whose definition is trusted SQL authored
by whoever created the DuckDB file. A hostile view could read other files via
DuckDB's own file functions. This is the single local operator's own database
file (they point the flag at it), so this is self-trust, not an external attack
surface; do not point `--duckdb-source` at an untrusted `.duckdb` file.

Reference: DuckDB Parquet export via `COPY (...) TO ... (FORMAT PARQUET)`
(https://duckdb.org/docs/stable/sql/statements/copy) over a read-only
connection, the same posture as the postgres_snapshot connector.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from pathlib import Path
from typing import TYPE_CHECKING, NamedTuple, cast, overload

from decoy._safe_messages import SafeMessageError, joined, label_of, name_text
from decoy._safe_slots import path_slot

# A relation name we will interpolate into `COPY (SELECT * FROM <name>)`. The
# allowlist is exactly a simple SQL identifier, so the name cannot carry a
# quote, a space, or any metacharacter -- interpolation is injection-safe by
# construction and no identifier-quoting helper is needed.
_IDENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*\Z")


class DuckDBSourceError(SafeMessageError):
    """A `--duckdb-source` the operator can fix: a malformed flag value, a
    missing database file, an unknown relation, or an unreadable database.
    `decoy run` maps it to EXIT_USAGE and never prints a traceback. The text is typed and holds
    no part of the flag value."""

    @classmethod
    def with_evidence_out(cls) -> DuckDBSourceError:
        return cls(_text_with_evidence_out())

    @classmethod
    def needs_mapping_config(cls) -> DuckDBSourceError:
        return cls(_text_needs_mapping_config())

    @classmethod
    def sources_not_mapping(cls) -> DuckDBSourceError:
        return cls(_text_sources_not_mapping())

    @classmethod
    def table_not_declared(cls, table: str, declared: list[str]) -> DuckDBSourceError:
        return cls(_text_table_not_declared(table, declared))


if TYPE_CHECKING:
    from decoy._safe_messages import SafeText


class DuckDBFlag(NamedTuple):
    """One parsed `--duckdb-source`: the table it feeds and the database path as typed."""

    table: str
    db_path: str


def parse_flags(values: Iterable[str]) -> list[DuckDBFlag]:
    """Parse every flag before any database is touched; the first bad one refuses."""
    return [DuckDBFlag(*parse_flag(v)) for v in values]


def parse_flag(value: str) -> tuple[str, str]:
    """Parse one `--duckdb-source TABLE=DB_PATH` value into `(table, db_path)`.

    `TABLE` must be a simple identifier (it is both the pipeline table name and
    the DuckDB relation read); `DB_PATH` is the path to the `.duckdb` file.
    """
    table, sep, db_path = value.partition("=")
    if not sep:
        raise DuckDBSourceError(_text_expected_table_eq_path())
    table = table.strip()
    db_path = db_path.strip()
    if not _IDENT_RE.match(table):
        raise DuckDBSourceError(_text_not_an_identifier(table))
    if not db_path:
        raise DuckDBSourceError(_text_empty_path(table))
    return table, db_path


def describe_relation(db_path: Path, relation: str) -> tuple[str, ...]:
    """The ordered column names of `relation` (a `DESCRIBE`); no row is read or staged.

    One connection point with `acquire_relation`, so both carry the same restrictions."""
    return acquire_relation(db_path, relation, None)


@overload
def acquire_relation(db_path: Path, relation: str, dest_dir: Path) -> Path: ...
@overload
def acquire_relation(db_path: Path, relation: str, dest_dir: None) -> tuple[str, ...]: ...
def acquire_relation(db_path: Path, relation: str, dest_dir: Path | None) -> Path | tuple[str, ...]:
    """Copy `relation` from the read-only DuckDB at `db_path` to a Parquet file
    under `dest_dir`, returning that Parquet path.

    With `dest_dir=None` nothing is copied and the relation's ordered column names come back
    instead (`describe_relation` is the typed way to ask).

    DuckDB owns the type mapping on export. The connection is read-only, so the
    source database is never modified. `relation` is verified against the
    database catalog (case-insensitively, parameter-bound) before it is read;
    it is already constrained to a simple identifier by `parse_flag`.
    """
    if not db_path.exists() or not db_path.is_file():
        raise DuckDBSourceError(_text_file_not_found(db_path))
    if not _IDENT_RE.match(relation):
        # Defensive: callers pass a parse_flag-validated name, but never trust a
        # raw identifier into the COPY below.
        raise DuckDBSourceError(_text_invalid_relation(relation))

    import duckdb

    try:
        conn = duckdb.connect(str(db_path), read_only=True)
    except Exception as exc:
        raise DuckDBSourceError(_text_cannot_open(db_path, exc)) from None
    try:
        # Match only the default (current) schema, so the lookup agrees with the
        # unqualified COPY below: a table that exists ONLY in a non-default schema
        # is reported "not found" rather than found-here-but-unreadable-there.
        # Schema-qualified relation names are not supported (the identifier
        # allowlist forbids the ``.`` anyway).
        row = conn.execute(
            "SELECT table_name FROM information_schema.tables "
            "WHERE lower(table_name) = lower(?) AND table_schema = current_schema() LIMIT 1",
            [relation],
        ).fetchone()
        if not row:
            raise DuckDBSourceError(_text_relation_not_found(relation, db_path))
        # Use the catalog's exact-case name, double-quoted, so a table whose name
        # is a SQL reserved word (e.g. ``order``) or a case variant reads correctly.
        # The name comes from the catalog (not the caller), the caller's name
        # already passed the identifier allowlist, and any embedded quote is
        # doubled, so this cannot inject.
        actual = str(row[0])
        actual_sql = actual.replace('"', '""')
        if dest_dir is None:
            return tuple(str(r[0]) for r in conn.execute(f'DESCRIBE "{actual_sql}"').fetchall())
        dest = dest_dir / f"{relation}.parquet"
        dest_sql = str(dest.as_posix()).replace("'", "''")
        conn.execute(f"COPY (SELECT * FROM \"{actual_sql}\") TO '{dest_sql}' (FORMAT PARQUET)")
    except DuckDBSourceError:
        raise
    except Exception as exc:
        raise DuckDBSourceError(_text_read_failed(relation, db_path, exc)) from None
    finally:
        conn.close()
    return dest


# --- the fixed text of each refusal, as typed text ------------------------------------


def _db_text(path: object) -> SafeText:
    from decoy_engine.safe_output import SafeText

    return cast(
        "SafeText",
        SafeText.literal_template("{path}", paths={"path": path_slot(str(path))}),
    )


def _text_expected_table_eq_path() -> SafeText:
    from decoy_engine.safe_output import SafeText

    return cast("SafeText", SafeText.const("--duckdb-source: expected TABLE=DB_PATH"))


def _text_not_an_identifier(table: str) -> SafeText:
    from decoy_engine.safe_output import SafeText

    return cast(
        "SafeText",
        SafeText.literal_template(
            "--duckdb-source: table name {table} is not a simple identifier "
            "(letters, digits, underscore; not starting with a digit)",
            texts={"table": name_text(table)},
        ),
    )


def _text_empty_path(table: str) -> SafeText:
    from decoy_engine.safe_output import SafeText

    return cast(
        "SafeText",
        SafeText.literal_template(
            "--duckdb-source: {table} has an empty DB_PATH", texts={"table": name_text(table)}
        ),
    )


def _text_file_not_found(path: object) -> SafeText:
    from decoy_engine.safe_output import SafeText

    return cast(
        "SafeText",
        SafeText.literal_template(
            "--duckdb-source: database file not found: {path}", texts={"path": _db_text(path)}
        ),
    )


def _text_invalid_relation(relation: str) -> SafeText:
    from decoy_engine.safe_output import SafeText

    return cast(
        "SafeText",
        SafeText.literal_template(
            "--duckdb-source: invalid relation name {relation}",
            texts={"relation": name_text(relation)},
        ),
    )


def _text_cannot_open(path: object, error: BaseException) -> SafeText:
    from decoy_engine.safe_output import SafeText

    return cast(
        "SafeText",
        SafeText.literal_template(
            "--duckdb-source: cannot open {path} read-only ({label})",
            texts={"path": _db_text(path), "label": label_of(error)},
        ),
    )


def _text_relation_not_found(relation: str, path: object) -> SafeText:
    from decoy_engine.safe_output import SafeText

    return cast(
        "SafeText",
        SafeText.literal_template(
            "--duckdb-source: relation {relation} not found in {path}",
            texts={"relation": name_text(relation), "path": _db_text(path)},
        ),
    )


def _text_read_failed(relation: str, path: object, error: BaseException) -> SafeText:
    from decoy_engine.safe_output import SafeText

    return cast(
        "SafeText",
        SafeText.literal_template(
            "--duckdb-source: failed reading {relation} from {path} ({label})",
            texts={
                "relation": name_text(relation),
                "path": _db_text(path),
                "label": label_of(error),
            },
        ),
    )


def _text_with_evidence_out() -> SafeText:
    from decoy_engine.safe_output import SafeText

    return cast(
        "SafeText",
        SafeText.const(
            "--duckdb-source is not supported with --evidence-out yet "
            "(the manifest's input fingerprint for a transient snapshot "
            "is unspecified); run them separately."
        ),
    )


def _text_needs_mapping_config() -> SafeText:
    from decoy_engine.safe_output import SafeText

    return cast("SafeText", SafeText.const("--duckdb-source needs a mapping pipeline config"))


def _text_sources_not_mapping() -> SafeText:
    from decoy_engine.safe_output import SafeText

    return cast(
        "SafeText",
        SafeText.const("pipeline `sources:` must be a mapping to use --duckdb-source"),
    )


def _text_table_not_declared(table: str, declared: list[str]) -> SafeText:
    from decoy_engine.safe_output import SafeText

    return cast(
        "SafeText",
        SafeText.literal_template(
            "--duckdb-source: {table} is not a table in the pipeline `tables:` ({declared})",
            texts={
                "table": name_text(table),
                "declared": joined([name_text(n) for n in declared]),
            },
        ),
    )
