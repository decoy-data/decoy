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

import errno
import re
from collections.abc import Iterable
from pathlib import Path
from typing import TYPE_CHECKING, Any, NamedTuple, cast, overload

from decoy._private_file import create_private_empty
from decoy._safe_messages import SafeMessageError, label_of
from decoy.cli._sources import replaced_source
from decoy.ui import stop_signals

# A relation name we will interpolate into `COPY (SELECT * FROM <name>)`. The
# allowlist is exactly a simple SQL identifier, so the name cannot carry a
# quote, a space, or any metacharacter -- interpolation is injection-safe by
# construction and no identifier-quoting helper is needed.
_IDENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*\Z")


class DuckDBSourceError(SafeMessageError):
    """A `--duckdb-source` the operator can fix: a malformed flag value, a
    missing database file, an unknown relation, or an unreadable database.
    `decoy run` maps it to EXIT_INPUT and never prints a traceback. The text is typed and holds
    no part of the flag value."""

    @classmethod
    def needs_mapping_config(cls) -> DuckDBSourceError:
        return cls(_text_needs_mapping_config())

    @classmethod
    def sources_not_mapping(cls) -> DuckDBSourceError:
        return cls(_text_sources_not_mapping())

    @classmethod
    def table_not_declared(cls) -> DuckDBSourceError:
        return cls(_text_table_not_declared())


if TYPE_CHECKING:
    from decoy._safe_messages import SafeText


class DuckDBFlag(NamedTuple):
    """One parsed `--duckdb-source`: the table it feeds and the database, as an absolute path."""

    table: str
    database: Path


def parse_flags(values: Iterable[str]) -> list[DuckDBFlag]:
    """Parse every flag before any database is touched; the first bad one refuses.

    A relative path is read from the current folder, like every path typed on the command line.
    It is resolved here, once, so whatever looks at the database looks at the same one."""
    parsed = (parse_flag(v) for v in values)
    return [DuckDBFlag(table, _resolved(typed)) for table, typed in parsed]


def _resolved(typed: str) -> Path:
    # Strict: a lenient resolve drops a part it cannot follow, and `link/../x` would name a
    # sibling of the link.
    try:
        return Path(typed).resolve(strict=True)
    except FileNotFoundError:
        return Path(typed).absolute()  # stays missing; the read says the file is not found
    except (OSError, RuntimeError):  # a symlink loop raises `RuntimeError` before Python 3.13
        pass
    raise DuckDBSourceError(_text_unresolvable())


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
        raise DuckDBSourceError(_text_not_an_identifier())
    if not db_path:
        raise DuckDBSourceError(_text_empty_path())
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
        raise DuckDBSourceError(_text_file_not_found())
    if not _IDENT_RE.match(relation):
        # Defensive: callers pass a parse_flag-validated name, but never trust a
        # raw identifier into the COPY below.
        raise DuckDBSourceError(_text_invalid_relation())

    import duckdb

    try:
        conn = duckdb.connect(str(db_path), read_only=True)
    except Exception as exc:
        raise DuckDBSourceError(_text_cannot_open(exc)) from None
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
            raise DuckDBSourceError(_text_relation_not_found())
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
        # The file holds every source row, so it is made owner-only here and then written in
        # place (DuckDB's own temp file would take the umask mode).
        create_private_empty(dest)
        options = "FORMAT PARQUET, USE_TMP_FILE FALSE"
        conn.execute(f"COPY (SELECT * FROM \"{actual_sql}\") TO '{dest_sql}' ({options})")
    except DuckDBSourceError:
        raise
    except Exception as exc:
        if dest_dir is not None and _ran_out_of_space(exc):
            raise DuckDBSourceError(_text_temp_full()) from None
        raise DuckDBSourceError(_text_read_failed(exc)) from None
    finally:
        conn.close()
        stop_signals.raise_if_stopped()  # DuckDB reports an interrupt as its own error
    return dest


# --- the fixed text of each refusal, as typed text ------------------------------------


def _text_unresolvable() -> SafeText:
    from decoy_engine.safe_output import SafeText

    return cast("SafeText", SafeText.const("--duckdb-source: the database path cannot be resolved"))


def _text_expected_table_eq_path() -> SafeText:
    from decoy_engine.safe_output import SafeText

    return cast("SafeText", SafeText.const("--duckdb-source: expected TABLE=DB_PATH"))


def _text_not_an_identifier() -> SafeText:
    from decoy_engine.safe_output import SafeText

    return cast(
        "SafeText",
        SafeText.const(
            "--duckdb-source: the table name is not a simple identifier "
            "(letters, digits, underscore; not starting with a digit)"
        ),
    )


def _text_empty_path() -> SafeText:
    from decoy_engine.safe_output import SafeText

    return cast("SafeText", SafeText.const("--duckdb-source: the DB_PATH is empty"))


def _text_file_not_found() -> SafeText:
    from decoy_engine.safe_output import SafeText

    return cast("SafeText", SafeText.const("--duckdb-source: the database file was not found"))


def _text_invalid_relation() -> SafeText:
    from decoy_engine.safe_output import SafeText

    return cast("SafeText", SafeText.const("--duckdb-source: the relation name is not valid"))


def _text_cannot_open(error: BaseException) -> SafeText:
    from decoy_engine.safe_output import SafeText

    return cast(
        "SafeText",
        SafeText.literal_template(
            "--duckdb-source: cannot open the database read-only ({label})",
            texts={"label": label_of(error)},
        ),
    )


def _text_relation_not_found() -> SafeText:
    from decoy_engine.safe_output import SafeText

    return cast(
        "SafeText", SafeText.const("--duckdb-source: the relation was not found in the database")
    )


def _ran_out_of_space(error: BaseException) -> bool:
    """Whether writing the copy found the disk full. DuckDB says so only in its own text, which
    is matched here and never shown."""
    if isinstance(error, OSError):
        return error.errno == errno.ENOSPC
    return type(error).__name__ == "IOException" and "No space left on device" in str(error)


def _text_temp_full() -> SafeText:
    from decoy_engine.safe_output import SafeText

    return cast(
        "SafeText",
        SafeText.const(
            "--duckdb-source: the temporary folder is full, so the copy of the relation could "
            "not be written. Free space there, or set TMPDIR to another folder."
        ),
    )


def _text_read_failed(error: BaseException) -> SafeText:
    from decoy_engine.safe_output import SafeText

    return cast(
        "SafeText",
        SafeText.literal_template(
            "--duckdb-source: failed reading the relation from the database ({label})",
            texts={"label": label_of(error)},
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


def _text_table_not_declared() -> SafeText:
    from decoy_engine.safe_output import SafeText

    return cast(
        "SafeText",
        SafeText.const(
            "--duckdb-source: a flag names a table that is not in the pipeline `tables:`"
        ),
    )


def duckdb_probe_raw(raw: object, flags: list[DuckDBFlag]) -> dict[str, Any] | None:
    """The raw config with a placeholder Parquet source for each flagged, declared table.

    Staging has not run when a `--duckdb-source` run is checked, and the model requires a source
    per mask table, so a copy stands one in for each flagged table. No file is opened. None when
    `raw` is not a mapping or its `sources` is not one; a flag naming an undeclared table is left
    to the membership check.
    """
    if not isinstance(raw, dict):
        return None
    # A null `sources` block is an omitted one, as in staging.
    sources = raw.get("sources")
    if sources is not None and not isinstance(sources, dict):
        return None
    tables = raw.get("tables")
    declared = (
        {t.get("name") for t in tables if isinstance(t, dict)}
        if isinstance(tables, list)
        else set()
    )
    probe_sources = dict(sources or {})
    for flag in flags:
        if flag.table in declared:
            probe_sources[flag.table] = replaced_source(
                probe_sources.get(flag.table), Path("staged.parquet"), staged=True
            )
    return {**raw, "sources": probe_sources}


def duckdb_probe_config(raw: object, flags: list[DuckDBFlag]) -> dict[str, Any] | None:
    """`duckdb_probe_raw` validated, or None when the config does not parse.

    The one deliberate parse before the gate (r11 ruling 4, r12.1): it opens no file. The caller
    refuses a None through the gate, so an invalid config keeps the gate's own error and no
    database is opened for it.
    """
    from decoy_engine import ConfigError, PipelineValidationError, parse_pipeline_config
    from decoy_engine.config import PipelineConfigError

    probe = duckdb_probe_raw(raw, flags)
    if probe is None:
        return None
    try:
        return parse_pipeline_config(probe).model_dump()
    except (PipelineConfigError, PipelineValidationError, ConfigError):
        return None
