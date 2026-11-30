"""The one builder of the source facts every CLI compile passes as `sources=`.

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

from collections.abc import Collection, Mapping
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pyarrow as pa

from decoy.cli._sources import parquet_schema, resolved_source_config

if TYPE_CHECKING:
    from decoy_engine.contracts.column_shape import SourceFacts

# What a footer read can raise: I/O errors, a bad magic number (ArrowInvalid is a ValueError),
# other pyarrow errors, and a few metadata paths that raise RuntimeError. Any other exception is
# a defect and propagates.
_UNREADABLE = (OSError, pa.ArrowException, ValueError, RuntimeError)


def _local_parquet_schema(entry: object) -> pa.Schema | None:
    if not isinstance(entry, Mapping):
        return None
    if entry.get("type") != "file" or entry.get("format") != "parquet":
        return None
    path = entry.get("path")
    if not isinstance(path, str) or not path:
        return None
    try:
        return parquet_schema(Path(path))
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

    Paths resolve through `resolved_source_config`, the copy the run itself reads, so the
    facts and the run name the same file."""
    from decoy_engine.contracts.column_shape import build_source_facts

    sources = resolved_source_config(config, base_dir).get("sources")
    caller: dict[str, pa.Schema | None] = {}
    if isinstance(sources, Mapping):
        for table, entry in sources.items():
            if table in staged:
                continue
            schema = _local_parquet_schema(entry)
            if schema is not None:
                caller[table] = schema
    return build_source_facts(caller=caller)
