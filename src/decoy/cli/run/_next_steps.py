"""The column and the next step for a run that stops on the data.

Names shown are the job's own, and counts. A cell value and a filter's text are never read into
the message.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, cast

from decoy._safe_messages import joined
from decoy._safe_slots import count_slot, name_slot
from decoy.cli.run._error_text import clipped, safe_error_text

if TYPE_CHECKING:
    from decoy._safe_messages import FallbackText, SafeText
    from decoy.cli.run._error_text import Failure

Step = tuple["SafeText", "SafeText"]


def error_and_hint(
    ctx: object,
    exc: BaseException,
    engine_exc: BaseException,
    failure: "Failure",
    capacity_code: str | None,
    out_of_memory: bool,
) -> "tuple[SafeText | FallbackText, SafeText | None]":
    """The run's error text, and the next step where the CLI has one. Engine exceptions can quote
    source rows (pandas, pyarrow), so only text the producer or the CLI fixes is kept."""
    step = next_step(engine_exc, getattr(ctx, "config_dict", None))
    if step:
        return clipped(step[0]), clipped(step[1])
    return safe_error_text(
        exc, failure, capacity_code=capacity_code, out_of_memory=out_of_memory
    ), None


def next_step(exc: BaseException, config: dict[str, Any] | None) -> "Step | None":
    """The error and hint texts for `exc`, or None when the run's own texts stay."""
    from decoy_engine import reasons
    from decoy_engine.errors import RowErrorsFailedError

    tables = [t for t in (config or {}).get("tables") or [] if isinstance(t, dict)]
    if isinstance(exc, RowErrorsFailedError):
        return _row_errors(exc, tables)
    code = str(getattr(exc, "code", ""))
    if code == str(reasons.runtime.FILTER_EXPRESSION_ERROR):
        return _filter(tables)
    if code == str(reasons.runtime.FPE_UNENCRYPTABLE_DOMAIN):
        return _short_value(tables, getattr(exc, "strategy", None))
    return None


def step_for(code: str) -> "SafeText | None":
    """The next step a run gives for `code`, for `decoy explain`; None when it gives none."""
    from decoy_engine import reasons

    if code == str(reasons.decoy.ROW_ERRORS_FAILED):
        return _row_hint(None)
    if code == str(reasons.runtime.FILTER_EXPRESSION_ERROR):
        return _filter_hint()
    if code == str(reasons.runtime.FPE_UNENCRYPTABLE_DOMAIN):
        return _short_value_hint()
    return None


def _row_hint(strategy: str | None) -> "SafeText":
    from decoy_engine.safe_output import SafeText

    if strategy == "date_shift":
        return _typed(
            SafeText.const(
                "Check that `provider_config.date_format` matches the values, or fix those values."
            )
        )
    return _typed(SafeText.const("Fix those values or change the column's rule."))


def _filter_hint() -> "SafeText":
    from decoy_engine.safe_output import SafeText

    return _typed(
        SafeText.const(
            "Check that each column the filter names is in the table. A column from a CSV file "
            "is text: compare it with a quoted word (text order), or declare its type to compare "
            "numbers."
        )
    )


def _short_value_hint() -> "SafeText":
    from decoy_engine.safe_output import SafeText

    return _typed(
        SafeText.const(
            "`fpe` needs at least 6 digits to encrypt, or as many characters of its charset as "
            "give a million combinations. A kept prefix or check digit does not count. Use "
            "`hash` or `redact` for a column with short values."
        )
    )


def _typed(text: object) -> "SafeText":
    return cast("SafeText", text)


def _columns(tables: list[dict[str, Any]]) -> list[tuple[str, dict[str, Any]]]:
    return [
        (str(t.get("name")), c)
        for t in tables
        for c in t.get("columns") or []
        if isinstance(c, dict)
    ]


def _row_errors(exc: BaseException, tables: list[dict[str, Any]]) -> "Step | None":
    from decoy_engine.safe_output import SafeText

    records = getattr(exc, "records", ())
    if not records:
        return None
    table, column = sorted((r.table, r.column) for r in records)[0]
    rows = len({r.row_index for r in records if (r.table, r.column) == (table, column)})
    rule = next((c for t, c in _columns(tables) if t == table and c.get("name") == column), {})
    strategy = rule.get("strategy")
    if not isinstance(strategy, str):
        return None
    names = {"table": name_slot(table), "column": name_slot(column)}
    names["strategy"] = name_slot(strategy)
    counts = {"rows": count_slot(rows)}
    if rows == 1:
        error = SafeText.literal_template(
            "Table '{table}', column '{column}': {rows} row holds a value that `{strategy}` "
            "cannot use.",
            names=names,
            counts=counts,
        )
    else:
        error = SafeText.literal_template(
            "Table '{table}', column '{column}': {rows} rows hold a value that `{strategy}` "
            "cannot use.",
            names=names,
            counts=counts,
        )
    return _typed(error), _row_hint(strategy)


def _filter(tables: list[dict[str, Any]]) -> "Step | None":
    from decoy_engine.safe_output import SafeText

    filtered = [
        str(t.get("name"))
        for t in tables
        if any(isinstance(s, dict) and s.get("op") == "filter" for s in t.get("transforms") or [])
    ]
    if not filtered:
        return None
    if len(filtered) == 1:
        error = SafeText.literal_template(
            "The filter of table '{table}' could not be evaluated.",
            names={"table": name_slot(filtered[0])},
        )
    else:
        listed = joined([_named(name) for name in filtered])
        error = SafeText.literal_template(
            "A filter could not be evaluated. The tables with a filter are {tables}.",
            texts={"tables": listed},
        )
    return _typed(error), _filter_hint()


def _named(name: str) -> "SafeText":
    from decoy_engine.safe_output import SafeText

    return _typed(SafeText.literal_template("{name}", names={"name": name_slot(name)}))


def _short_value(tables: list[dict[str, Any]], strategy: object) -> "Step | None":
    from decoy_engine.safe_output import SafeText

    if strategy != "fpe":
        return None
    # The engine names no column here, so one is named only when the job has one `fpe` rule.
    rules = [
        (table, column) for table, column in _columns(tables) for _ in range(_fpe_rules(column))
    ]
    if len(rules) != 1:
        error = SafeText.const("A value in an `fpe` column is too short to encrypt.")
        return _typed(error), _short_value_hint()
    table, column = rules[0]
    error = SafeText.literal_template(
        "A value in an `fpe` column is too short to encrypt. The `fpe` column is {table}.{column}.",
        names={"table": name_slot(table), "column": name_slot(str(column.get("name")))},
    )
    return _typed(error), _short_value_hint()


def _fpe_rules(node: object) -> int:
    """How many `fpe` rules a column holds, nested ones included."""
    if isinstance(node, dict):
        own = 1 if node.get("strategy") == "fpe" else 0
        return own + sum(_fpe_rules(value) for value in node.values())
    return sum(_fpe_rules(item) for item in node) if isinstance(node, list) else 0
