"""Read every data file the CLI reads, dispatching on a declared `format`.

`FileSource.format` is required by the engine's config schema and every
entry point (run, demo, the `mask()` API) validates before reading, so the
declared format is the only thing consulted here. A file's suffix says
nothing about how it should be parsed: a Parquet file named `.pq` and a CSV
named `.dat` both read correctly.

The engine owns the CSV dialect (`has_header`, `column_names`, `delimiter`) and
the headerless width scan. This module owns path resolution and the format
dispatch. It is the one place the CLI reads a data file (the sentry in
tests/sentry/test_csv_read_choke_point.py keeps it that way), and `read_csv_frame` is the one
place a CSV is read. `read_file` reads a file whose format is already decided: a CLI-written
target read back, or the Parquet input of `decoy init` and `decoy scan`. The format decision
for CLI-written files lives with their writer, in `cli/io/_targets.py`.
"""

from __future__ import annotations

import errno
from collections.abc import Callable, Iterable, Mapping, Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pyarrow as pa

from decoy._safe_messages import SafeMessageError, failure_text

if TYPE_CHECKING:
    from decoy_engine import DeclarationRequest, PreparedDeclaredSources

    from decoy._safe_messages import SafeText


def resolve_path(raw_path: str, base_dir: Path) -> Path:
    """Resolve a YAML path against the config's directory; absolute paths pass through.

    The one YAML path resolver: `run`, `demo` and the target writers share it. The choice of
    base and the join belong to the engine (`fileaccess.config_relative`); this wrapper keeps
    the CLI's `Path` type and its canonical form for a relative path.
    """
    from decoy_engine.fileaccess import config_relative

    joined = config_relative(raw_path, base_dir)
    return Path(joined) if Path(raw_path).is_absolute() else Path(joined).resolve()


def resolved_source_config(config_dict: dict[str, Any], base_dir: Path) -> dict[str, Any]:
    """A shallow copy of a config whose file sources name their files by absolute path.

    The engine profiles a run from the declared source descriptors and opens `path` and
    `column_names_file` as written, so a relative one reads from the working directory. The
    CLI hands the engine this copy instead (the engine's capacity estimate does the same).
    Sources are not part of the config hash, so the copy leaves the run's identity unchanged.
    """
    from decoy_engine import FILE_SOURCE_PATH_FIELDS

    sources = config_dict.get("sources")
    if not isinstance(sources, dict) or not sources:
        return config_dict
    resolved: dict[str, Any] = {}
    for name, descriptor in sources.items():
        if isinstance(descriptor, dict) and descriptor.get("type") == "file":
            descriptor = dict(descriptor)
            for field in FILE_SOURCE_PATH_FIELDS:
                value = descriptor.get(field)
                if isinstance(value, str) and value:
                    descriptor[field] = str(resolve_path(value, base_dir))
        resolved[name] = descriptor
    return {**config_dict, "sources": resolved}


def declared_sources(
    config_dict: Mapping[str, Any], sources: Mapping[str, Any] | None = None
) -> dict[str, Any]:
    """The source descriptors to read a config's CSV files with, `sources` or the config's own.

    In a column with a declared type a word such as `NA` is text and only an empty field is an
    empty cell. A reader learns those columns from the descriptor, so every read of a file that
    holds a table of the config goes through this."""
    from decoy_engine.declared_casting import profile_descriptors

    found = config_dict.get("sources") if sources is None else sources
    if not isinstance(found, Mapping):
        return {}
    return profile_descriptors({**config_dict, "sources": found})


def names_schema(names: Iterable[str]) -> pa.Schema:
    """An all-string Arrow schema holding only column names, for a declaration request."""
    return pa.schema([pa.field(name, pa.string()) for name in names])


def _has_path(descriptor: Any) -> bool:
    return isinstance(descriptor, dict) and isinstance(descriptor.get("path"), str)


def refusal_message(exc: Exception) -> SafeText:
    """An engine refusal's typed text, without its code, for a printer that shows the code itself."""
    return _refusal_text(exc)


def _read_refusal(exc: Exception) -> Any:
    """The coded, value-free refusal for an engine read failure of a declared source.

    A missing, unreadable or malformed file raises `OSError`, `ValueError` (Arrow and decode
    errors) or a non-gate `DecoyError`, and their text names the path. The refusal carries a
    registered code and a fixed text, so every caller catches the one `PipelineValidationError`.
    """
    from decoy_engine import PipelineValidationError, reasons

    if isinstance(exc, FileNotFoundError):
        code, text = (
            reasons.config.SOURCE_FILE_FILE_NOT_FOUND,
            "a declared source file was not found",
        )
    else:
        code = getattr(exc, "code", None) or reasons.runtime.CSV_MALFORMED
        text = "a declared source file could not be read (unreadable or malformed)"
    return PipelineValidationError(f"{code}: {text}", code=code)


def _prepare(
    request_for: Callable[[dict[str, Any]], DeclarationRequest],
    config_dict: dict[str, Any],
    base_dir: Path,
    *,
    passthrough: tuple[type[BaseException], ...],
) -> PreparedDeclaredSources:
    """Build a request on the reader-side copy and prepare it; the one exception contract.

    An exception in `passthrough` is a gate refusal and leaves as raised. Any other engine read
    failure (missing, unreadable or malformed source) becomes a `PipelineValidationError` with a
    registered code and a fixed, path-free text, raised after the handler closes so it carries no
    exception context. `PipelineConfigError` is both a `DecoyError` and a `ValueError`, so a route
    that expects it must list it in `passthrough` or it is relabeled as a read failure.
    """
    from decoy_engine import DecoyError, prepare_declared_sources

    resolved = resolved_source_config(config_dict, base_dir)
    refusal = None
    try:
        return prepare_declared_sources(request_for(resolved))
    except passthrough:
        raise
    except (OSError, ValueError, DecoyError) as read_error:
        refusal = _read_refusal(read_error)
    raise refusal


def prepared_sources(
    config_dict: dict[str, Any],
    *,
    base_dir: Path,
    schemas: Mapping[str, pa.Schema] | None = None,
) -> Any:
    """Check a validated config's source columns against its declarations before any row is read.

    The engine owns every rule (`prepare_declared_sources`); this builds its request and returns
    its `PreparedDeclaredSources` capability, which a reader needs before it opens a data row.
    With `schemas` (an in-memory table or a DuckDB `DESCRIBE`) the supplied schemas are checked
    and no file is opened; without them each declared source's header or footer is read, never a
    data row. The request holds the reader-side copy, so a relative `path` or
    `column_names_file` resolves against `base_dir` and not the working directory.

    One exception contract (shared with `scan_prepared_sources` through `_prepare`): a gate
    refusal is the engine's `PipelineValidationError` as raised, and an engine read failure
    (missing, unreadable or malformed source) becomes a `PipelineValidationError` with a
    registered code and a fixed, path-free text.
    """
    from decoy_engine import DeclarationRequest, PipelineValidationError

    def request_for(resolved: dict[str, Any]) -> DeclarationRequest:
        if schemas is not None:
            return DeclarationRequest.for_supplied(resolved, schemas)
        # A source with no `path` is not read (`source_is_materialized`), so it has no header.
        read = {n: d for n, d in (resolved.get("sources") or {}).items() if _has_path(d)}
        return DeclarationRequest.for_descriptors({**resolved, "sources": read})

    return _prepare(request_for, config_dict, base_dir, passthrough=(PipelineValidationError,))


def scan_gate_refusals() -> tuple[type[Exception], ...]:
    """The engine refusals `scan_prepared_sources` lets through as raised: coded, value-free.

    A function, not a module constant, so the engine is imported only when a scan runs.
    """
    from decoy_engine import ConfigError, PipelineValidationError
    from decoy_engine.config import PipelineConfigError

    return (PipelineValidationError, PipelineConfigError, ConfigError)


def scan_refusal_fields(exc: Exception) -> tuple[SafeText, str | None]:
    """The typed message and the reason code of a scan gate refusal, as the engine raised it.

    The code is the exception's own `code`, or its first config problem's code; a refusal the
    engine leaves untagged (a descriptor that fails validation) has none, and prints without a
    `[code]` prefix. The reason adapter is not asked: G-ONE-REASON keeps that call in `decoy run`'s
    failure helper. The message is the engine's own typed text or catalog summary
    (`failure_text`), which the printer shows after the code.
    """
    from decoy.ui.output import is_reason_code

    code = getattr(exc, "code", None)
    if not isinstance(code, str):
        problems = getattr(exc, "problems", ())
        code = getattr(problems[0], "code", None) if problems else None
    if not is_reason_code(code):
        code = None
    return _refusal_text(exc), code


def _refusal_text(exc: Exception) -> SafeText:
    """A config refusal shows the catalog summary of its first problem, like the gate does; any
    other engine refusal shows its own typed text or catalog summary."""
    from typing import cast

    from decoy.cli.gate import problem_text

    problems = getattr(exc, "problems", ())
    if problems:
        text = problem_text(problems[0])
        if not isinstance(text, str):
            return cast("SafeText", text)
    return failure_text(exc)


def scan_prepared_sources(
    sources_config: dict[str, Any],
    *,
    base_dir: Path,
    tables: Sequence[str] | None = None,
) -> PreparedDeclaredSources:
    """The scan's gate: a sources mapping (or a full pipeline) to a scan capability, no row read.

    `DeclarationRequest.for_scan` checks the shape, every descriptor, the table selection and the
    declared relationships; a names file is read once and inlined. It opens no data file, so a
    missing data file still fails during the scan. A refusal is one of `scan_gate_refusals()` as
    raised; any other read failure takes the same fixed refusal as `prepared_sources`.
    """
    from decoy_engine import DeclarationRequest

    return _prepare(
        lambda resolved: DeclarationRequest.for_scan(resolved, tables),
        sources_config,
        base_dir,
        passthrough=scan_gate_refusals(),
    )


# The CSV dialect keys of a file-source descriptor, the engine's `CsvDialect` fields plus
# `column_names_file`. The one list: `csv_file_source` accepts exactly these, and `replaced_source`
# carries exactly these over from a declared source.
CSV_DIALECT_KEYS: tuple[str, ...] = ("has_header", "column_names", "column_names_file", "delimiter")


def csv_file_source(path: str | Path, **dialect: Any) -> dict[str, Any]:
    """A `format: csv` file-source descriptor for a file the CLI names itself.

    The engine requires `has_header` on every csv descriptor (`resolve_csv_dialect` refuses
    one without it, and so does `FileSource`), so a descriptor built here states it. A file
    with no declaration is read the way it always was, with a header row. `dialect` keys
    (`CSV_DIALECT_KEYS`) override that; any other key is a TypeError.
    """
    unknown = sorted(set(dialect) - set(CSV_DIALECT_KEYS))
    if unknown:
        raise TypeError(f"csv_file_source: unknown dialect key(s) {unknown}")
    return {"type": "file", "format": "csv", "path": str(path), "has_header": True, **dialect}


def replaced_source(declared: object, path: Path, *, staged: bool = False) -> dict[str, Any]:
    """The descriptor of the local file that a run reads in place of a declared source.

    `declared` is the config's own entry, if any. The user's own file (`mask(data=path)`) is laid
    out as a declared file source says: its format, `layout` for fixed_width, and any CSV dialect
    key win over the suffix. They are carried as they are, so schema validation judges a missing
    format or a key the format does not take. With a cloud declaration or none, the suffix
    decides. A `staged` file is a Parquet copy that the CLI wrote itself.

    Every Parquet replacement keeps the declared `read_as_text`. An integer key would otherwise
    get another masked value than the same ID in a CSV file.
    """
    from decoy.cli.io._targets import format_for_path

    if not staged and isinstance(declared, dict) and declared.get("type", "file") == "file":
        keys = ["format", *CSV_DIALECT_KEYS, "read_as_text"]
        if declared.get("format") == "fixed_width":
            keys.append("layout")
        kept = {key: declared[key] for key in keys if key in declared}
        return {"type": "file", "path": str(path), **kept}
    fmt = "parquet" if staged else format_for_path(path)
    if fmt == "csv":
        return csv_file_source(path)
    entry = {"type": "file", "format": fmt, "path": str(path)}
    if fmt == "parquet" and isinstance(declared, dict) and "read_as_text" in declared:
        entry["read_as_text"] = declared["read_as_text"]
    return entry


def _unknown_format(table_name: str, fmt: object, kind: str = "source") -> ValueError:
    return ValueError(
        f"{kind} {table_name!r}: unsupported format {fmt!r} "
        "(expected one of csv, parquet, fixed_width)"
    )


def read_csv_frame(
    table_name: str,
    src: dict[str, Any],
    base_dir: Path,
    *,
    dtype: type[str] | None,
    nrows: int | None = None,
    chunk_size: int | None = None,
    columns: Sequence[str] | int | None = None,
    exact_text: bool = False,
    column_types: Mapping[str, type] | None = None,
) -> Any:
    """Read a declared CSV source through the engine reader, the one CSV read point.

    The source's `has_header`, `column_names` and `delimiter` apply; omitted keys take the
    engine defaults. `dtype` is a parameter because the callers differ: `decoy run` reads
    every cell as text (`dtype=str`), as `report integrity` does, while `report fidelity`
    keeps pandas dtypes (`dtype=None`) for its scores. With `chunk_size` the
    engine scans a headerless file at this call and the result is an iterator of frames
    (a `pandas.DataFrame` without it; the return type is `Any` for that reason). `columns`,
    `exact_text` and `column_types` are the engine reader's own.
    """
    from decoy_engine import read_csv_source, resolve_csv_dialect

    # The names file sits beside the data file in the YAML, so it resolves like `path`. The
    # descriptor copy keeps the caller's dict (and the config hash, which excludes sources) intact.
    names_file = src.get("column_names_file")
    if names_file:
        src = {**src, "column_names_file": str(resolve_path(names_file, base_dir))}
    return read_csv_source(
        resolve_path(src["path"], base_dir),
        resolve_csv_dialect(src),
        table=table_name,
        dtype=dtype,
        nrows=nrows,
        chunksize=chunk_size,
        columns=columns,
        exact_text=exact_text,
        column_types=column_types,
    )


def read_csv_sample(
    table_name: str,
    raw: bytes,
    *,
    dtype: type[str] | None,
    column_types: Mapping[str, type] | None = None,
) -> object:
    """Rows the caller picked from a CSV file, as a `pandas.DataFrame` by the rules of `read_csv_frame`.

    They stay in memory: no file is opened, and none is written that would hold source values."""
    from decoy_engine.profile import read_csv_bytes

    return read_csv_bytes(raw, table=table_name, dtype=dtype, column_types=column_types)


def duckdb_probe_raw(raw: Any, flags: list[Any]) -> dict[str, Any] | None:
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


def duckdb_probe_config(raw: Any, flags: list[Any]) -> dict[str, Any] | None:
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


def check_declared_before_acquire(
    validated: dict[str, Any], flags: list[Any], base_dir: Path
) -> None:
    """Refuse an undeclared column of a flagged DuckDB relation before any relation is staged.

    `validated` is `duckdb_probe_config`'s result and `flags` the flags parsed once up front.
    Each relation's columns come from `describe_relation`; the engine checks them against the
    config's table declarations (`prepared_sources`). A flag naming a table the config does not
    declare is left to the membership check.
    """
    from decoy.cli._duckdb_source import describe_relation

    declared = {t.get("name") for t in validated.get("tables") or [] if isinstance(t, dict)}
    schemas = {
        f.table: names_schema(describe_relation(resolve_path(f.db_path, base_dir), f.table))
        for f in flags
        if f.table in declared
    }
    if schemas:
        prepared_sources(validated, base_dir=base_dir, schemas=schemas)


class ReportSourceError(SafeMessageError):
    """A `--config` report refused before its `--source` was read. The text is typed and holds no
    path, column or value; `code` is the engine's reason code when the engine refused."""

    def __init__(self, message: SafeText, code: str | None = None) -> None:
        super().__init__(message)
        self.code = code


def _declared_table_for(source: Path, config_dict: dict[str, Any], config_dir: Path) -> str | None:
    """The table whose declared source is `source`, else the config's only table, else None."""
    target = source.resolve()
    for name, src in (config_dict.get("sources") or {}).items():
        if isinstance(src, dict) and src.get("path"):
            if resolve_path(src["path"], config_dir).resolve() == target:
                return str(name)
    names = [t.get("name") for t in config_dict.get("tables") or [] if isinstance(t, dict)]
    return str(names[0]) if len(names) == 1 else None


def gate_report_source(
    config_dict: dict[str, Any], config_dir: Path, source: Path, table: str | None = None
) -> str | None:
    """Check `source` against the selected table's declaration before it is read.

    The table is `table` when given (integrity anchors on the first declared one); otherwise the
    declared source whose resolved path is `source`, else the config's only table. The engine
    checks the table's own descriptor with `path` set to `source`, so the bytes read are the bytes
    checked, and a declared dialect applies. A selected table with no file source has nothing to check.
    Returns the selected table, or None when nothing was selected to check.
    """
    from decoy_engine import PipelineValidationError

    sources = {n: d for n, d in (config_dict.get("sources") or {}).items() if isinstance(d, dict)}
    # The table is selected before any early return (r12.2), whether or not `sources` has entries.
    if table is None:
        table = _declared_table_for(source, config_dict, config_dir)
        if table is None:
            declares_tables = any(isinstance(t, dict) for t in config_dict.get("tables") or [])
            if not (sources or declares_tables):
                return None  # no config at all: nothing declared, nothing to check
            from decoy.cli.io import REPORT_SOURCE_AMBIGUOUS

            raise ReportSourceError(REPORT_SOURCE_AMBIGUOUS.typed(), REPORT_SOURCE_AMBIGUOUS.code)
    descriptor = sources.get(table)
    if descriptor is None or descriptor.get("type", "file") != "file":
        return None  # no file source for the selected table: nothing to check
    # `read_report_source` reads any source that is not `format: csv` as a default CSV, so the
    # check uses the descriptor the reader will use, not the declared reader.
    target = str(source.resolve())
    checked = (
        {**descriptor, "path": target}
        if descriptor.get("format") == "csv"
        else csv_file_source(target)
    )
    gated = {**config_dict, "sources": {table: checked}}
    refusal: ReportSourceError | None = None
    try:
        prepared_sources(gated, base_dir=config_dir)
    except PipelineValidationError as exc:
        refusal = ReportSourceError(failure_text(exc), exc.code)
    if refusal is not None:
        raise refusal
    return table


def read_report_source(
    path: Path,
    config_dict: dict[str, Any],
    config_dir: Path,
    table: str | None = None,
    *,
    as_text: bool = False,
) -> Any:
    """Read the `--source` file of a report verb, with its declared dialect when it has one.

    The declared dialect applies when `table` names a `format: csv` source of `config_dict`
    (the table `gate_report_source` selected), or, with no `table`, when a csv source resolves
    to this very file. Any other file, or no config, reads with the default dialect. Pandas
    dtypes are kept for the fidelity scores; `as_text` reads every cell as its text, which a
    check for sensitive values needs.
    """
    target = path.resolve()
    for name, src in (config_dict.get("sources") or {}).items():
        if not (isinstance(src, dict) and src.get("format") == "csv" and src.get("path")):
            continue
        if name == table or (
            table is None and resolve_path(src["path"], config_dir).resolve() == target
        ):
            declared = {**src, "path": str(target)}
            if as_text:
                declared = declared_sources(config_dict, {name: declared})[name]
                return read_csv_frame(name, declared, config_dir, dtype=str)
            return read_csv_frame(name, declared, config_dir, dtype=None)
    # The user's own path is relative to the current folder, never to the config directory.
    source = csv_file_source(target)
    if as_text:
        name = table or path.stem
        source = declared_sources(config_dict, {name: source})[name]
        return read_csv_frame(name, source, config_dir, dtype=str)
    return read_csv_frame(path.stem, source, config_dir, dtype=None)


def table_to_frame(table: pa.Table) -> object:
    """An Arrow table as a `pandas.DataFrame` (typed `object`) with every integer exact.

    The one place the CLI turns Arrow into pandas. Plain `to_pandas()` and `pd.read_parquet()`
    read an integer column that holds a null as float64, which rounds a value past 2**53. The
    engine's `table_to_pandas_exact` keeps such a column as a nullable integer and raises its
    own coded refusal for a table it cannot read exactly; that refusal is not caught here.
    """
    from decoy_engine import table_to_pandas_exact

    return table_to_pandas_exact(table)


def read_file(
    path: Path,
    fmt: str,
    layout: Mapping[str, Any] | None,
    *,
    table: str,
    config: Mapping[str, Any] | None = None,
) -> Any:
    """Read one whole file whose format is already decided; returns a `pandas.DataFrame`.

    csv is read all-text through `read_csv_frame` (tokens and masked values match byte for
    byte), parquet keeps its native types, fixed_width is typed per `layout`. Any other
    format raises before the file is opened.
    """
    if fmt == "csv":
        # Absolute, so `resolve_path` does not join a relative path onto its own folder.
        source = csv_file_source(path.resolve())
        source = declared_sources(config or {}, {table: source})[table]
        return read_csv_frame(table, source, path.parent, dtype=str)
    if fmt == "parquet":
        # The reader takes a folder as one table, and an output is one file.
        if not path.is_file():
            raise FileNotFoundError(errno.ENOENT, "not a regular file", str(path))
        return table_to_frame(_read_parquet(table, {}, path.resolve()))
    if fmt == "fixed_width" and layout is not None:
        from decoy_engine import read_fixed_width

        return read_fixed_width(path, dict(layout))
    raise _unknown_format(table, fmt, kind="file")


def read_source(table_name: str, src: dict[str, Any], base_dir: Path) -> pa.Table:
    """Read one file source whole, per its declared `format`.

    csv keeps the `dtype=str` contract (every column arrives as a string);
    parquet keeps its native types, except the columns in `read_as_text`;
    fixed_width goes through the engine's public reader so the columns are typed
    per the declared layout, the same way the platform reads it.
    """
    fmt = src.get("format")
    path = resolve_path(src["path"], base_dir)
    if fmt == "parquet":
        return _read_parquet(table_name, src, path)
    if fmt == "csv":
        frame = read_csv_frame(table_name, src, base_dir, dtype=str)
        return pa.Table.from_pandas(frame, preserve_index=False)
    if fmt == "fixed_width":
        from decoy_engine import read_fixed_width

        df = read_fixed_width(path, src["layout"])
        return pa.Table.from_pandas(df, preserve_index=False)
    raise _unknown_format(table_name, fmt)


def _read_parquet(table: str, src: Mapping[str, Any], path: Path) -> pa.Table:
    """The one whole read of a Parquet file: the engine's own reader of a source.

    So a column in `read_as_text` of `src` is the text that a run reads, with the engine's
    refusals, and a `key=value` folder in the path adds no column."""
    from decoy_engine.profile import build_lazy_source

    descriptor = {**src, "type": "file", "format": "parquet", "path": str(path)}
    source: Any = build_lazy_source(table, descriptor)
    return source.to_table()


def parquet_schema(path: Path) -> pa.Schema:
    """The Arrow schema of a Parquet file, without reading its rows.

    The file is opened in a `with` block, so the handle closes on every path."""
    import pyarrow.parquet as pq

    with pq.ParquetFile(str(path)) as parquet_file:
        return parquet_file.schema_arrow
