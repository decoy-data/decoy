"""The declared file targets of a resident run and the check that every one was produced.

`file_targets` is the one iterator every resident table writer walks. It refuses first, so a
writer that starts on a result with a declared table missing never writes the tables before it.
The message names table names only: no path, no value.
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator, Mapping
from typing import Any

import pyarrow as pa

from decoy._safe_messages import joined, name_text, store_text
from decoy.cli.io._layout import declared_file_path

TARGET_TABLE_MISSING = "target.table_missing"


class TargetTableMissingError(Exception):
    """A declared target names a table the engine did not return.

    Shaped like `LayoutError`: a registry code and a fixed message. Not a `ValueError`, so no
    usage arm catches it by accident; the exit is one explicit row in `exit_code_for` (3).
    """

    def __init__(self, tables: list[str]) -> None:
        from decoy_engine.safe_output import SafeText

        message = "the engine did not return a declared target table: " + ", ".join(tables)
        super().__init__(message)
        store_text(
            self,
            SafeText.literal_template(
                "the engine did not return a declared target table: {tables}",
                texts={"tables": joined([name_text(t) for t in tables])},
            ),
        )
        self.code = TARGET_TABLE_MISSING
        self.message = message
        self.tables = tuple(tables)


def missing_target_tables(
    config_dict: dict, outputs: Mapping[str, pa.Table], written: Iterable[str] = ()
) -> list[str]:
    """The declared file targets in neither `outputs` nor `written` (tables a sink took)."""
    targets = config_dict.get("targets") or {}
    if not isinstance(targets, dict):
        return []
    taken = {*outputs, *written}
    return [
        str(name)
        for name, entry in targets.items()
        if declared_file_path(entry) is not None and name not in taken
    ]


def refuse_missing_targets(
    config_dict: dict, outputs: Mapping[str, pa.Table], written: Iterable[str] = ()
) -> None:
    """Raise `TargetTableMissingError` for a declared table neither `outputs` nor `written` has.

    The one raise site. It runs outside any `except`, so the error has no cause or context.
    """
    missing = missing_target_tables(config_dict, outputs, written)
    if missing:
        raise TargetTableMissingError(missing)


def file_targets(
    config_dict: dict, outputs: Mapping[str, pa.Table]
) -> Iterator[tuple[Any, dict, str, pa.Table]]:
    """Each declared file target: (name, entry, declared path, table).

    Refuses before the first item when a declared table is missing from `outputs`.
    """
    refuse_missing_targets(config_dict, outputs)
    targets = config_dict.get("targets") or {}
    if not isinstance(targets, dict):
        return
    for table_name, entry in targets.items():
        raw_path = declared_file_path(entry)
        if raw_path is not None:
            yield table_name, entry, raw_path, outputs[table_name]
