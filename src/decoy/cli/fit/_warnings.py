"""The warnings of an exact `decoy fit`: the engine's about joints, and the options it ignored."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from decoy._safe_messages import name_text, render
from decoy.cli.scanning import separator_in
from decoy.operands import owned


def fit_warning_records(
    snapshot: Mapping[str, Any],
    cell_cap: int | None,
    joint_pairs: Sequence[tuple[str, str]] | None,
    parse_dates: Sequence[str],
) -> list[dict[str, Any]]:
    """Every warning of one fit, as `--json` carries them. Names only, through the name rule."""
    from decoy_engine import snapshot_joint_warnings

    from decoy.ui.summary import warning_record

    records = [
        warning_record(w.code, column=w.column, detail=w.detail)
        for w in snapshot_joint_warnings(snapshot, contingency_top_k=cell_cap)
    ]
    columns = snapshot["columns"]
    if len(columns) == 1 and (found := separator_in(next(iter(columns)))):
        held, others, _ = found
        message = (
            f"the one column name holds {held}. If you expected several columns, the file may "
            f"be separated by {others}: `decoy fit` reads a comma-separated file, so save it "
            "with commas and fit again."
        )
        records.append(warning_record("fit_header_separator", message=message))
    for name in dict.fromkeys(name for pair in joint_pairs or () for name in pair):
        if name not in columns:
            shown = render(name_text(name))
            message = f"--joint names {shown}, which is not a column of the CSV: pair not recorded."
            records.append(warning_record("fit_joint_column_unknown", message=message))
    # A column of the CSV is a name the file gave, so the operand rule does not withhold it.
    for column, entry in columns.items():
        if column in parse_dates and entry["kind"] != "datetime":
            shown = render(name_text(owned(column)))
            message = (
                f"--parse-dates names {shown}: the column could not be read as dates, so it is "
                "not fitted as dates."
            )
            records.append(warning_record("fit_parse_dates_without_dates", message=message))
    return records
