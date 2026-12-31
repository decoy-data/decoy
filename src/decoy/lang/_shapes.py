"""The `as <shape>` clause: what the data in a column looks like, written on the rule.

    dob, admitted as date("%m/%d/%Y") : date_shift(min_days: -30, max_days: 30) in dates
    age           as integer          : top_code(upper: 89)
    visits        as integer          : passthrough
    units         as text             : passthrough
    income        as decimal(precision: 12, scale: 2) : bucketize(width: 10000)

Four shapes exist in V1. The language owns their spelling and what each one writes; the engine
catalog (`StrategyInfo.shape`) owns which strategy reads which shape. So this module holds no
list of strategies: a strategy takes `as date(...)` when its catalog row says that it reads a
date and names `provider_config.date_format` as the setting, and takes `as integer` when the
row is a number strategy that names `logical_type` and admits `integer`. `as text` declares a
string column, so that a word such as `NA` stays a word: a strategy takes it unless its row names a
setting of its own for reading a text column.

A kept column (`age as integer : passthrough`) is the one case the catalog cannot say: no strategy
reads its value, but the table's `where`, `name = ...` and `sort by` do. It takes the shapes that
declare a type.

`date(...)` lowers to `date_format` and not to an F06 date on purpose: the shifted date is
written back in the text format the column had, which is what a CSV user expects.

Lowering and the converter both read `SHAPES` and `admits`, so what one writes the other reads
back. The pattern is that of a typed column annotation in a schema language (`CAST` in SQL, a
column type in a table definition), kept apart from the treatment so that one `let` serves a CSV
table and a Parquet table.
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from typing import TYPE_CHECKING, Any

from decoy_engine import strategy_catalog

from decoy.lang import _ast as nodes
from decoy.lang._codes import (
    OPTION_SET_BY_STATEMENT,
    SHAPE_ARGUMENTS,
    SHAPE_NOT_READ,
    SHAPE_UNKNOWN,
    SHAPE_WRONG_FAMILY,
)
from decoy.lang._errors import SourceMap, Span, fail
from decoy.lang._hints import remove_as_hint, write_shapes_hint
from decoy.lang._links import KEEP_STRATEGY

DATE_FORMAT = "date_format"
INTEGER_FORMAT = "integer/ascii/v1"
DECIMAL_FORMAT = "decimal/plain/v1"
TEXT_FORMAT = "string/exact/v1"
# The `logical_type` and format id each shape that declares a type writes.
_DECLARED = {
    "integer": ("integer", INTEGER_FORMAT),
    "decimal": ("decimal", DECIMAL_FORMAT),
    "text": ("string", TEXT_FORMAT),
}

if TYPE_CHECKING:
    from decoy_engine.safe_output import SafeText


@dataclass(frozen=True)
class ShapeSpec:
    """One shape: the catalog facts that admit it, the engine fields it writes, and how it is
    spelled and described in an error."""

    family: str  # `StrategyShape.family` of the strategies that read it
    declaration: str  # the setting the catalog names for those strategies
    admitted: str | None  # the catalog's name for it in `admitted`; None for a date format
    spelling: str  # how a hint writes it
    takes: str  # what its arguments are, for the error about a wrong argument list


SHAPES: dict[str, ShapeSpec] = {
    "date": ShapeSpec(
        "date",
        f"provider_config.{DATE_FORMAT}",
        None,
        'as date("...")',
        "one text, the date format",
    ),
    "integer": ShapeSpec("number", "logical_type", "integer", "as integer", "no arguments"),
    "decimal": ShapeSpec(
        "number",
        "logical_type",
        "decimal",
        "as decimal(precision: p, scale: s)",
        "`precision` and `scale`, both whole numbers",
    ),
    "text": ShapeSpec("text", "logical_type", "string", "as text", "no arguments"),
}


@lru_cache(maxsize=1)
def strategy_shapes() -> dict[str, Any]:
    """What the engine catalog says each strategy reads: its `StrategyShape`, or None."""
    return {info.name: info.shape for info in strategy_catalog()}


def admits(name: str, strategy: str) -> bool:
    """Whether a column under `strategy` can be written `as <name>`: the catalog says that the
    strategy reads it, or the column is kept and the shape declares a type for the table's steps."""
    spec, read = SHAPES[name], strategy_shapes().get(strategy)
    if strategy == KEEP_STRATEGY:
        return spec.declaration == "logical_type"
    if name == "text":
        return strategy in strategy_shapes() and (read is None or read.declaration is None)
    return (
        read is not None
        and read.family == spec.family
        and read.declaration == spec.declaration
        and (spec.admitted is None or spec.admitted in read.admitted)
    )


def _arguments(name: str, call: nodes.Call, span: Span) -> dict[str, Any]:
    """The values the shape's arguments give, or a refusal naming what the shape takes."""
    problem = fail(SHAPE_ARGUMENTS, span, shape=name, takes=SHAPES[name].takes)
    plain = [item.value for item in call.positional]
    options = {option.key.text: option.value.value for option in call.options}
    if name == "date":
        if call.options or len(plain) != 1 or not isinstance(plain[0], str):
            raise problem
        return {DATE_FORMAT: plain[0]}
    if name in ("integer", "text"):
        if plain or options:
            raise problem
        return {}
    whole = all(type(options.get(key)) is int for key in ("precision", "scale"))
    if plain or set(options) != {"precision", "scale"} or not whole:
        raise problem
    return {"precision": options["precision"], "scale": options["scale"]}


def _clash(name: str, used: nodes.Call) -> nodes.Option | None:
    """The option of the rule that sets what the shape would write, or None."""
    written = {DATE_FORMAT} if name == "date" else {"logical_type", "parse_format"}
    return next((option for option in used.options if option.key.text in written), None)


def _hint_for(strategy: str) -> SafeText:
    # `as text` is never the fix for a date or a number that is declared wrongly.
    fits = [other for other in SHAPES if other != "text" and admits(other, strategy)]
    return write_shapes_hint(fits)


def lower_shape(
    shape: nodes.Shape,
    strategy: str,
    used: nodes.Call,
    entry: dict[str, Any],
    path: tuple[Any, ...],
    spans: SourceMap,
) -> None:
    """Write the fields the shape stands for into the column `entry` of `strategy`.

    `used` is the strategy call the rule resolved to (a `let` is already followed), so an option
    the shape would repeat is found whichever line wrote it."""
    name = shape.call.name.text
    if name not in SHAPES:
        raise fail(SHAPE_UNKNOWN, shape.span)
    values = _arguments(name, shape.call, shape.span)
    reads_nothing = strategy != KEEP_STRATEGY and strategy_shapes().get(strategy) is None
    if reads_nothing and name != "text":
        raise fail(SHAPE_NOT_READ, shape.span, remove_as_hint(), strategy=strategy)
    if not admits(name, strategy):
        raise fail(
            SHAPE_WRONG_FAMILY, shape.span, _hint_for(strategy), strategy=strategy, shape=name
        )
    clash = _clash(name, used)
    if clash is not None:
        raise fail(OPTION_SET_BY_STATEMENT, clash.key.span, key=clash.key.text)
    if name == "date":
        entry.setdefault("provider_config", {}).update(values)
        spans[(*path, "provider_config", DATE_FORMAT)] = shape.call.positional[0].span
        return
    entry["logical_type"], format_id = _DECLARED[name]
    entry["parse_format"] = {"id": format_id, **values}
    spans[(*path, "logical_type")] = shape.span
    spans[(*path, "parse_format")] = shape.span


# What the converter reads back: the shape a column's config says, and the column without it.
ShapeCall = tuple[str, list[Any], dict[str, Any]]


def split_shape(column: dict[str, Any]) -> tuple[ShapeCall | None, dict[str, Any]]:
    """The `as` clause a column's config can be written with, and the column without the fields
    that clause stands for. A column the clause cannot say exactly is returned as it is: the
    strategy must read the shape (same catalog test as lowering) and the F06 fields must be
    exactly the ones the clause writes, so anything else stays an option."""
    strategy = column.get("strategy")
    if not isinstance(strategy, str):
        return None, column
    config = column.get("provider_config") or {}
    if admits("date", strategy) and isinstance(config.get(DATE_FORMAT), str):
        rest = {key: item for key, item in config.items() if key != DATE_FORMAT}
        kept = {key: item for key, item in column.items() if key != "provider_config"}
        if rest:
            kept["provider_config"] = rest
        return ("date", [config[DATE_FORMAT]], {}), kept
    kind, parse = column.get("logical_type"), column.get("parse_format")
    name = next((n for n, (logical, _) in _DECLARED.items() if logical == kind), None)
    if name is None or not admits(name, strategy) or not isinstance(parse, dict):
        return None, column
    options: dict[str, Any] = {}
    if name in ("integer", "text") and parse == {"id": _DECLARED[name][1]}:
        pass
    elif (
        name == "decimal"
        and set(parse) == {"id", "precision", "scale"}
        and parse["id"] == DECIMAL_FORMAT
        and type(parse["precision"]) is int
        and type(parse["scale"]) is int
    ):
        options = {"precision": parse["precision"], "scale": parse["scale"]}
    else:
        return None, column
    # The engine adds `error_policy: fail` to a declared column that has none, so `as` already
    # says it. A column with any other F06 field (another policy, sentinels, an output format)
    # is a contract `as` does not describe, and the whole contract stays as options.
    if (
        any(column.get(field) is not None for field in ("sentinel_to_null", "output_format"))
        or column.get("error_policy", "fail") != "fail"
    ):
        return None, column
    gone = {"logical_type", "parse_format", "error_policy"}
    kept = {key: item for key, item in column.items() if key not in gone}
    return (name, [], options), kept


__all__ = ["SHAPES", "admits", "lower_shape", "split_shape", "strategy_shapes"]
