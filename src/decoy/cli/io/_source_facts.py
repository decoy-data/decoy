"""What the CLI knows about a run's sources before it reads them.

The one builder of the source facts every CLI compile passes as `sources=` is here, and so is
the one list of the files a run reads (`source_inputs`), which no output may be written onto.

A local Parquet source gets the schema from its footer, which `parquet_schema` reads without a
row. Under the engine's column-shape rule that schema is what lets `bucketize` take a float
column and `date_shift` take a date column with no declaration. CSV and fixed-width sources get
no facts: `build_source_facts` marks every caller table resident, and a resident table is shaped
by its own Arrow schema, so a CSV table in the facts would lose its text rule. Cloud sources,
staged placeholders, and files that are missing or unreadable also get none, so they stay
`unknown` and need a declaration.

The sentry `tests/sentry/io_policy/test_source_facts_single_builder.py` bans any other builder.
"""

from __future__ import annotations

from collections.abc import Callable, Collection, Mapping, MutableMapping
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pyarrow as pa

from decoy._display import Loc
from decoy._mask_secret import secret_file
from decoy._safe_messages import name_text
from decoy._safe_slots import name_refused
from decoy.cli._sources import parquet_schema, resolved_source_config
from decoy.cli.io._layout_errors import Label, Phrase

if TYPE_CHECKING:
    from decoy_engine.contracts.column_shape import SourceFacts

    SourceFactsReader = Callable[[dict[str, Any]], SourceFacts]

# What a footer read can raise: I/O errors, a bad magic number (ArrowInvalid is a ValueError),
# other pyarrow errors, and a few metadata paths that raise RuntimeError. Any other exception is
# a defect and propagates.
_UNREADABLE = (OSError, pa.ArrowException, ValueError, RuntimeError)


def _local_parquet_schema(entry: object, base_dir: Path) -> pa.Schema | None:
    """The footer schema of one local Parquet entry, or None when it gives no facts.

    The path resolves through `resolved_source_config`, the resolver the run itself uses, one
    entry at a time and inside the handler, so a bad path in this source (a symlink loop raises
    `RuntimeError`) costs only this source. Only a regular file is opened: a
    FIFO with no writer would block the open for ever, and preflight already reports it."""
    if not isinstance(entry, dict):
        return None
    if entry.get("type") != "file" or entry.get("format") != "parquet":
        return None
    path = entry.get("path")
    if not isinstance(path, str) or not path:
        return None
    try:
        resolved = resolved_source_config({"sources": {"t": entry}}, base_dir)["sources"]["t"]
        file = Path(resolved["path"])
        if not file.is_file():
            return None
        return parquet_schema(file)
    except _UNREADABLE:
        # Value-free on purpose: the error text can carry a path or cell text, and the
        # compile layer already refuses an unknown column with a coded finding.
        return None


def pipeline_source_facts(
    config: dict[str, Any], base_dir: Path, *, staged: Collection[str] = ()
) -> SourceFacts:
    """The value every CLI compile passes as `sources=`: the footer schema of each local
    Parquet source. CSV and fixed width stay text through their format; cloud, staged,
    missing and unreadable sources stay unknown. Reads no row and never raises.

    A source that is staged, not `type: file` or not `format: parquet` is skipped before its
    path is touched."""
    from decoy_engine.contracts.column_shape import build_source_facts

    sources = config.get("sources")
    caller: dict[str, pa.Schema | None] = {}
    if isinstance(sources, Mapping):
        for table, entry in sources.items():
            if table in staged:
                continue
            schema = _local_parquet_schema(entry, base_dir)
            if schema is not None:
                caller[table] = schema
    return build_source_facts(caller=caller)


def take_number_readings(
    exact: MutableMapping[str, Any],
    read_typed: Callable[[], Mapping[str, Any]],
    config_dict: Mapping[str, Any],
    table: str,
) -> MutableMapping[str, Any]:
    """`exact` with the number reading of each declared column of `table` that is not `string`,
    where that reading drops no cell and keeps every digit. `read_typed` is called only for one."""
    columns = [
        column["name"]
        for entry in config_dict.get("tables") or []
        if isinstance(entry, dict) and entry.get("name") == table
        for column in entry.get("columns") or []
        if isinstance(column, dict)
        and column.get("logical_type") not in (None, "string")
        and column.get("name") in exact
    ]
    typed = read_typed() if columns else None
    for name in columns:
        numbers = typed[name]
        # A float holds every whole number only below 2**53.
        rounded = numbers.dtype.kind == "f" and bool((numbers.abs() >= 2**53).any())
        if not rounded and exact[name].isna().equals(numbers.isna()):
            exact[name] = numbers
    return exact


def facts_read_once(base_dir: Path, *, staged: Collection[str] = ()) -> SourceFactsReader:
    """`pipeline_source_facts` for the checks of one config: the first call reads each footer, and
    the later ones get the same facts, so two checks cannot judge two states of a file."""
    held: list[SourceFacts] = []

    def read(config: dict[str, Any]) -> SourceFacts:
        if not held:
            held.append(pipeline_source_facts(config, base_dir, staged=staged))
        return held[0]

    return read


def _snapshot_files(config_dict: dict, base_dir: Path) -> list[tuple[Label, Path]]:
    """The `snapshot_file` of every generate column that names one. A compile reads them for more
    than one column type, so the type is not asked."""
    from decoy_engine.fileaccess import config_relative

    found: list[tuple[Label, Path]] = []
    tables = config_dict.get("tables")
    for table in tables if isinstance(tables, list) else []:
        columns = table.get("generate_columns") if isinstance(table, dict) else None
        for column in columns if isinstance(columns, list) else []:
            value = column.get("snapshot_file") if isinstance(column, dict) else None
            if isinstance(value, str) and value and "\x00" not in value:
                found.append((Phrase.SNAPSHOT_FILE, Path(config_relative(value, base_dir))))
    return found


def split_namespace_warnings(config: dict[str, Any], base_dir: Path) -> list[dict[str, str]]:
    """One warning for each namespace that a number column and a text column of two tables share,
    with its code, table and column. Their equal IDs get different masked values. A name that the
    display rule refuses is left out.

    A CSV source is text, but a table handed to `mask()` or a DuckDB relation in its place can
    hold the same IDs as numbers. The engine judges the types; nothing is converted here."""
    from decoy_engine.plan import namespace_type_splits
    from decoy_engine.reasons.plan import NAMESPACE_KEY_TYPES_DIFFER
    from decoy_engine.safe_output import SafeText

    found = []
    for number, text in namespace_type_splits(
        config, sources=pipeline_source_facts(config, base_dir)
    ):
        message = SafeText.literal_template(
            "column {number_column} of table {number_table} holds numbers and column "
            "{text_column} of table {text_table} holds text. They share a namespace, but equal "
            "IDs get different masked values. If they are one ID, supply both as text.",
            texts={
                "number_table": name_text(number[0]),
                "number_column": name_text(number[1]),
                "text_table": name_text(text[0]),
                "text_column": name_text(text[1]),
            },
        )
        where = {
            member: str(name_text(name))
            for member, name in zip(("table", "column"), number, strict=True)
            if not name_refused(name)
        }
        found.append({"code": str(NAMESPACE_KEY_TYPES_DIFFER), "message": str(message), **where})
    return found


def source_inputs(
    config_dict: dict,
    base_dir: Path,
    inputs: tuple[Path, ...] = (),
    secret_ref: str | None = None,
) -> tuple[tuple[Label, Path], ...]:
    """Every local file a run reads: file sources, snapshot files, the key file of a `file:`
    mask secret (`secret_ref` is the flag) and the `inputs` paths, as `(label, path)`.

    Source paths come from the CLI's one resolver (`resolved_source_config`), over the engine's
    `FILE_SOURCE_PATH_FIELDS`, so a relative path joins `base_dir` as a run reads it. A remote
    path (`://`) is skipped. `inputs` are paths the placement already resolved, such as the
    `--duckdb-source` databases.
    """
    from decoy_engine import FILE_SOURCE_PATH_FIELDS

    found: list[tuple[Label, Path]] = []
    declared = config_dict.get("sources")
    if isinstance(declared, dict):
        resolved = resolved_source_config(config_dict, base_dir)["sources"]
        for name, spec in declared.items():
            if not (isinstance(spec, dict) and spec.get("type") == "file"):
                continue
            for field in FILE_SOURCE_PATH_FIELDS:
                value = spec.get(field)
                if isinstance(value, str) and value and "://" not in value and "\x00" not in value:
                    found.append((Loc.of("sources", name, field), Path(resolved[name][field])))
    found.extend(_snapshot_files(config_dict, base_dir))
    if (key := secret_file(config_dict, secret_ref)) is not None:
        found.append((Phrase.KEY_FILE, key))
    found.extend((Phrase.DUCKDB_SOURCE, path) for path in inputs)
    return tuple(found)


def protected_inputs(
    config: Path,
    config_dict: dict,
    inputs: tuple[Path, ...] = (),
    secret_ref: str | None = None,
) -> tuple[tuple[Label, Path], ...]:
    """The pipeline file and what the run reads (`source_inputs`), that no output may be written
    onto."""
    return (
        (Phrase.PIPELINE_FILE, Path(config)),
        *source_inputs(config_dict, Path(config).parent, inputs, secret_ref),
    )
