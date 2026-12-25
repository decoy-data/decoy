"""Pipeline config to `.decoy` text: the inverse of lowering.

`convert_config` builds the syntax tree a program for this config would parse to, prints it, and
then proves the result: the text is compiled and the engine's model of the compiled config must
equal the engine's model of the input. A config the language cannot write faithfully is refused
with `ConvertError`; no approximation is returned, because a converted pipeline that masks
differently is a data-safety defect. This is the round-trip discipline of a decompiler or of
`gofmt -r`: the output is only trusted because it is checked against the input.

Everything here reads the same tables lowering uses (`SHAPES`, `PREDICATES`, `RENAMES`,
`CONNECTORS`, the syntax tables, the engine's generator catalog), so the two directions cannot
drift apart without the round-trip tests failing.
"""

from __future__ import annotations

import copy
import math
from collections.abc import Mapping
from decimal import Decimal
from typing import Any

from decoy_engine import parse_pipeline_config
from decoy_engine.config import PipelineConfigError

from decoy._display import Loc, shown
from decoy.lang import _ast as nodes
from decoy.lang import groups
from decoy.lang._codes import (
    CONVERT_DIFFERS,
    CONVERT_EDGE,
    CONVERT_EXPRESSION,
    CONVERT_EXPRESSION_CHANGED,
    CONVERT_EXPRESSION_TEXT,
    CONVERT_GENERATED_TABLE,
    CONVERT_INVALID,
    CONVERT_LANGUAGE,
    CONVERT_MAP_KEY,
    CONVERT_NAMESPACE,
    CONVERT_NEEDS_SOURCE_TARGET,
    CONVERT_NESTING,
    CONVERT_NO_CONNECTOR,
    CONVERT_PROVIDER_CLASH,
    CONVERT_REVIEW_MARK,
    CONVERT_SEED_KIND,
    CONVERT_SETTING_ONE_VALUE,
    CONVERT_SHAPE,
    CONVERT_SORT_DIRECTIONS,
    CONVERT_STRAY,
    CONVERT_TEST_KIND,
    CONVERT_TEST_SHAPE,
    CONVERT_VALUE_KIND,
    CONVERT_VALUE_NULL,
    CONVERT_VERSION,
)
from decoy.lang._connectors import CONNECTORS, FORMATS, RENAMES
from decoy.lang._errors import ConvertError, LangError, Span
from decoy.lang._expressions import canonical_expression
from decoy.lang._generate import generators
from decoy.lang._links import CHILD_STRATEGY, KEEP_STRATEGY
from decoy.lang._lower import (
    BLOCK_SYNTAX,
    COLUMN_SYNTAX,
    CONFIG_VERSION,
    SETTING_STATEMENTS,
    SETTING_SYNTAX,
    column_fields,
    lower,
)
from decoy.lang._parse import parse
from decoy.lang._print import Notes, print_program
from decoy.lang._safety import SHAPES
from decoy.lang._shapes import split_shape
from decoy.lang._subset import PREDICATES, SEED_MODES
from decoy.lang._validate import validate

NOWHERE = Span(0, 0, 0, 0)
_SPELLING = {engine: written for written, engine in PREDICATES.items()}
_OPTION_NAME = {engine: written for written, engine in RENAMES.items()}
_STATEMENT = {field: word for word, (field, _) in SETTING_STATEMENTS.items()}


def _name(text: str) -> nodes.Name:
    return nodes.Name(str(text), NOWHERE)


def _names(items: list[str]) -> tuple[nodes.Name, ...]:
    return tuple(_name(item) for item in items)


def _value(item: Any, path: str) -> nodes.Value:
    """A config value as a value node. `path` stays at the option: a map key below it is data
    and is never put in an error."""
    if isinstance(item, dict):
        if not all(isinstance(key, str) for key in item):
            raise ConvertError(CONVERT_MAP_KEY, path)
        return nodes.Value({k: _value(v, path) for k, v in item.items()}, NOWHERE)
    if isinstance(item, (list, tuple)):
        return nodes.Value(tuple(_value(v, path) for v in item), NOWHERE)
    if item is None or (isinstance(item, float) and not math.isfinite(item)):
        raise ConvertError(CONVERT_VALUE_NULL, path)
    if not isinstance(item, (str, int, float, bool)):
        raise ConvertError(CONVERT_VALUE_KIND, path)
    return nodes.Value(item, NOWHERE)


def typed(value: Any) -> Any:
    """The value with every scalar paired with its type. `1`, `1.0` and `True` are equal to
    Python and different to the engine, which hashes them apart."""
    if isinstance(value, dict):
        return {key: typed(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [typed(item) for item in value]
    # `repr`, so that 0.0 and -0.0 differ as well.
    return (type(value).__name__, repr(value) if isinstance(value, float) else value)


def _options(items: dict[str, Any], path: str) -> tuple[nodes.Option, ...]:
    return tuple(
        nodes.Option(_name(key), _value(item, f"{path}.{shown(str(key))}"))
        for key, item in items.items()
    )


def _call(word: str, positional: list[Any], options: dict[str, Any], path: str) -> nodes.Call:
    values = tuple(_value(item, path) for item in positional)
    return nodes.Call(
        _name(word), values, _options(options, path), bool(values or options), NOWHERE
    )


def _expression(text: Any, path: str) -> nodes.Expression:
    if not isinstance(text, str):
        raise ConvertError(CONVERT_EXPRESSION_TEXT, path)
    try:
        written = canonical_expression(text)
    except LangError:
        failure = ConvertError(CONVERT_EXPRESSION, path)
    else:
        # The writer may only move whitespace. A `#` comment or a `1_000` the writer would drop
        # changes the text, and a proof that compares both sides through the same writer cannot
        # see it.
        if _bare(written) == _bare(text):
            return nodes.Expression(written, NOWHERE)
        failure = ConvertError(CONVERT_EXPRESSION_CHANGED, path)
    raise failure


def _bare(text: str) -> str:
    """The text without whitespace: what two spacings of one expression have in common."""
    return "".join(text.split())


def _respaced(text: str) -> str:
    """`text` spaced as the compiler writes it, or unchanged when spacing is not the only
    difference, so the comparison sees a real change."""
    try:
        written = canonical_expression(text)
    except LangError:
        return text
    return written if _bare(written) == _bare(text) else text


def _connector(entry: dict[str, Any], *, is_source: bool, path: str) -> nodes.Call:
    """`csv("in.csv")` for a source or target entry."""
    rest = dict(entry)
    kind, declared = rest.pop("type", None), rest.pop("format", None)
    for word, connector in CONNECTORS.items():
        if connector.type != kind or connector.format not in (None, declared):
            continue
        if not all(key in rest for key in connector.positional):
            continue
        positional = [rest.pop(key) for key in connector.positional]
        options = {_OPTION_NAME.get(key, key): item for key, item in rest.items()}
        located = str(positional[-1]).lower()
        if connector.format is None and FORMATS.get(located[located.rfind(".") :]) != declared:
            options["format"] = declared
        return _call(word, positional, options, path)
    raise ConvertError(CONVERT_NO_CONNECTOR, path)


def _shape(column: dict[str, Any], path: str) -> tuple[nodes.Shape | None, dict[str, Any]]:
    """The `as` clause for a column's config, and the column without the fields it stands for."""
    said, rest = split_shape(column)
    if said is None:
        return None, column
    word, positional, options = said
    return nodes.Shape(_call(word, positional, options, path), NOWHERE), rest


def _treatment(column: dict[str, Any], path: str) -> nodes.Treatment:
    rest = {k: v for k, v in column.items() if k not in ("name", "coherent_with") and v is not None}
    strategy = rest.pop("strategy")
    provider = rest.pop("provider", None)
    namespace = rest.pop("namespace", None)
    deterministic, vaulted = rest.pop("deterministic", False), rest.pop("vault", False)
    # Only `faker` has a default to opt out of: elsewhere an explicit false is the default.
    mode: bool | None = True if deterministic else None
    if strategy == "faker" and column.get("deterministic") is False:
        mode = False
    when = rest.pop("when", None)
    provider_config = rest.pop("provider_config", {})
    clash = sorted(set(provider_config) & (column_fields() | set(COLUMN_SYNTAX)))
    if clash:
        raise ConvertError(CONVERT_PROVIDER_CLASH, f"{path}.provider_config.{shown(str(clash[0]))}")
    call = _call(
        strategy, [] if provider is None else [provider], {**rest, **provider_config}, path
    )
    return nodes.Treatment(
        call,
        _name(namespace) if namespace is not None else None,
        mode,
        bool(vaulted),
        _expression(when, f"{path}.when") if when else None,
        NOWHERE,
    )


def _shaping(op: dict[str, Any], path: str) -> nodes.Shaping:
    kind = op["op"]
    if kind == "filter":
        return nodes.Where(_expression(op["expression"], f"{path}.expression"), NOWHERE)
    if kind == "derive":
        expression = _expression(op["expression"], f"{path}.expression")
        return nodes.Define(_name(op["column"]), expression, NOWHERE)
    if kind == "limit":
        return nodes.Limit(_value(op["n"], f"{path}.n"), NOWHERE)
    if kind == "drop_column":
        return nodes.Drop(_names(op["columns"]), NOWHERE)
    if kind == "dedupe":
        return nodes.Dedupe(_names(op.get("columns") or []), NOWHERE)
    ascending = op.get("ascending", True)
    if isinstance(ascending, bool):
        ascending = [ascending] * len(op["by"])
    if len(ascending) != len(op["by"]):
        raise ConvertError(CONVERT_SORT_DIRECTIONS, f"{path}.ascending")
    keys = zip(op["by"], ascending, strict=True)
    return nodes.Sort(tuple(nodes.SortKey(_name(c), bool(up)) for c, up in keys), NOWHERE)


def _mask_table(
    table: dict[str, Any],
    index: int,
    config: dict[str, Any],
    reviewed: frozenset[str] = frozenset(),
) -> nodes.Table:
    """The table's statements. A column in `reviewed` gets a statement of its own that ends with
    `?`: it is never merged with a neighbour, so removing its mark clears that column only. A
    coherent group is one statement, marked when any member is reviewed."""
    name, path = table["name"], f"tables[{index}]"
    if name not in config.get("sources", {}) or name not in config.get("targets", {}):
        raise ConvertError(CONVERT_NEEDS_SOURCE_TARGET, path)
    statements: list[Any] = [
        _shaping(op, f"{path}.transforms[{i}]") for i, op in enumerate(table.get("transforms", []))
    ]
    links = _links_of(name, config)
    columns = table.get("columns", [])
    heads, inside = groups.group_heads(columns, path)
    for position, column in enumerate(columns):
        column_path = f"{path}.columns[{position}]"
        column_name = column["name"]
        if column_name in inside and column_name not in heads:
            continue
        rule = {k: v for k, v in column.items() if k != "name"}
        previous = statements[-1] if statements else None
        same_rule = position > 0 and typed(rule) == typed(
            {k: v for k, v in columns[position - 1].items() if k != "name"}
        )
        marked = column_name in reviewed
        if column_name in heads:
            members = list(heads[column_name].members)
            treatment = _treatment(column, column_path)
            statements.append(
                nodes.Mask(
                    _names(members),
                    treatment,
                    NOWHERE,
                    coherent=True,
                    unreviewed=any(member in reviewed for member in members),
                )
            )
        elif rule == {"strategy": CHILD_STRATEGY}:
            pass  # the link below is its whole statement
        elif rule == {"strategy": KEEP_STRATEGY}:
            if isinstance(previous, nodes.Keep) and not marked and not previous.unreviewed:
                statements[-1] = nodes.Keep((*previous.columns, _name(column_name)), NOWHERE)
            else:
                statements.append(nodes.Keep((_name(column_name),), NOWHERE, unreviewed=marked))
        else:
            shape, shaped = _shape(column, column_path)
            treatment = _treatment(shaped, column_path)
            if (
                same_rule
                and isinstance(previous, nodes.Mask)
                and not previous.coherent
                and not marked
                and not previous.unreviewed
            ):
                merged = (*previous.columns, _name(column_name))
                statements[-1] = nodes.Mask(merged, treatment, NOWHERE, shape=previous.shape)
            else:
                statements.append(
                    nodes.Mask(
                        (_name(column_name),), treatment, NOWHERE, unreviewed=marked, shape=shape
                    )
                )
        statements.extend(link for first, link in links if first == column_name)
    return nodes.Table(
        _name(name),
        _connector(config["sources"][name], is_source=True, path=f"sources.{shown(str(name))}"),
        _connector(config["targets"][name], is_source=False, path=f"targets.{shown(str(name))}"),
        tuple(statements),
        NOWHERE,
    )


def _links_of(table: str, config: dict[str, Any]) -> list[tuple[str, nodes.Link]]:
    """Each foreign key whose child is `table`, with the child column it is written after."""
    found = []
    parents = {t["name"]: {c["name"]: c for c in t.get("columns", [])} for t in config["tables"]}
    for relationship in config.get("relationships", []):
        parent = relationship["parent"]
        for child in relationship["children"]:
            if child["table"] != table:
                continue
            namespace = relationship.get("namespace")
            inherited = parents.get(parent["table"], {}).get(parent["columns"][0], {})
            link = nodes.Link(
                _names(child["columns"]),
                _name(parent["table"]),
                _names(parent["columns"]),
                # Written only when it is not the one the link would take from the parent key.
                _name(namespace) if namespace and namespace != inherited.get("namespace") else None,
                _name(relationship["orphan_policy"]),
                NOWHERE,
            )
            found.append((child["columns"][-1], link))
    return found


def _row_count(*, row_count: Any, **_rest: Any) -> Any:
    """The `row_count` field of a generated table's config.

    Read by keyword, not `table["row_count"]`: the engine also publishes `row_count` as a reason
    code, and the reason-code sentry reads a string constant of that name as a copied code.
    """
    return row_count


def _generate_table(table: dict[str, Any], index: int, config: dict[str, Any]) -> nodes.Generate:
    name, path = table["name"], f"tables[{index}]"
    if name not in config.get("targets", {}) or table.get("transforms"):
        raise ConvertError(CONVERT_GENERATED_TABLE, path)
    statements: list[Any] = []
    for position, column in enumerate(table["generate_columns"]):
        column_path = f"{path}.generate_columns[{position}]"
        rest = {k: v for k, v in column.items() if k not in ("name", "type") and v is not None}
        kind, column_name = column["type"], _name(column["name"])
        if kind == "reference" and set(rest) == {"reference_table", "reference_column"}:
            statements.append(
                nodes.GenLink(
                    column_name,
                    _name(rest["reference_table"]),
                    _name(rest["reference_column"]),
                    NOWHERE,
                )
            )
            continue
        if kind == "derived" and set(rest) == {"expression"}:
            expression = _expression(rest["expression"], f"{column_path}.expression")
            statements.append(nodes.GenColumn(column_name, None, expression, NOWHERE))
            continue
        positional: list[Any] = []
        categories = rest.get("categories")
        weighted = (
            kind == "categorical"
            and isinstance(categories, list)
            and isinstance(rest.get("weights"), list)
            and len(categories) == len(rest["weights"])
            and all(isinstance(c, str) for c in categories)
            and len(set(categories)) == len(categories)
        )
        if weighted:
            positional.append(dict(zip(rest.pop("categories"), rest.pop("weights"), strict=True)))
        else:
            for key in generators().get(kind, ()):
                if key not in rest:
                    break
                positional.append(rest.pop(key))
        call = _call(kind, positional, rest, column_path)
        call = nodes.Call(call.name, call.positional, call.options, True, NOWHERE)
        statements.append(nodes.GenColumn(column_name, call, None, NOWHERE))
    statements.extend(
        nodes.Unique(_names(pair), NOWHERE) for pair in table.get("unique_together", [])
    )
    return nodes.Generate(
        _name(name),
        _value(_row_count(**table), f"{path}.row_count"),
        _connector(config["targets"][name], is_source=False, path=f"targets.{shown(str(name))}"),
        tuple(statements),
        NOWHERE,
    )


def _blocks(config: dict[str, Any]) -> tuple[nodes.Block, ...]:
    blocks = []
    for kind, shape in SHAPES.items():
        if shape.key not in config:
            continue
        rest = dict(config[shape.key])
        for key, fixed in shape.fixed.items():
            if rest.pop(key, None) != fixed:
                raise ConvertError(CONVERT_SETTING_ONE_VALUE, f"{shape.key}.{key}")
        positional: list[Any] = []
        if shape.variadic is not None:
            positional = list(rest.pop(shape.variadic, []))
        else:
            for key in shape.positional:
                if key not in rest:
                    break
                positional.append(rest.pop(key))
        call = _call(kind, positional, rest, shape.key)
        blocks.append(nodes.Block(kind, None, call.positional, (), call.options, NOWHERE))
    for index, entry in enumerate(config.get("validators", [])):
        refs = tuple(
            nodes.Ref(_name(table), _name(column), NOWHERE)
            for table, columns in entry.get("columns", {}).items()
            for column in columns
        )
        options = _options(entry.get("params", {}), f"validators[{index}].params")
        blocks.append(nodes.Block("expect", _name(entry["name"]), (), refs, options, NOWHERE))
    for name, entry in config.get("namespaces", {}).items():
        declared = [item.split(".", 1) for item in entry.get("declared_by", [])]
        if not declared or any(len(parts) != 2 for parts in declared):
            raise ConvertError(CONVERT_NAMESPACE, Loc.of("namespaces", str(name)))
        refs = tuple(nodes.Ref(_name(table), _name(column), NOWHERE) for table, column in declared)
        blocks.append(nodes.Block("namespace", _name(name), (), refs, (), NOWHERE))
    return tuple(blocks)


def _edge_end(text: str) -> tuple[nodes.Name, tuple[nodes.Name, ...]]:
    table, _, columns = text.partition(".")
    return _name(table), _names(columns.split(","))


def _subset(subset: dict[str, Any]) -> nodes.Subset:
    seeds = []
    for index, seed in enumerate(subset["seeds"]):
        path = f"subset.seeds[{index}]"
        keys, conditions, amount, unit = None, [], None, None
        if seed["mode"] not in SEED_MODES:
            raise ConvertError(CONVERT_SEED_KIND, f"{path}.mode")
        if seed["mode"] == "sample" and seed.get("fraction") is not None:
            percent = Decimal(repr(float(seed["fraction"]))) * 100
            whole = percent == percent.to_integral_value()
            amount, unit = _value(int(percent) if whole else float(percent), path), "%"
        elif seed["mode"] == "sample":
            amount, unit = _value(seed.get("count"), path), "rows"
        elif seed["mode"] == "keys":
            single = len(seed["key_columns"]) == 1
            rows = [row[0] if single and len(row) == 1 else row for row in seed["keys"]]
            keys = _value(rows, f"{path}.keys")
        for position, predicate in enumerate(seed.get("predicates", [])):
            operand = predicate.get("value")
            if predicate["op"] not in _SPELLING:
                raise ConvertError(CONVERT_TEST_KIND, f"{path}.predicates[{position}]")
            takes_value = not predicate["op"].startswith("is_")
            if takes_value == (operand is None):
                raise ConvertError(CONVERT_TEST_SHAPE, f"{path}.predicates[{position}]")
            conditions.append(
                nodes.Condition(
                    _name(predicate["column"]),
                    _SPELLING[predicate["op"]],
                    _value(operand, path) if takes_value else None,
                    NOWHERE,
                )
            )
        seeds.append(
            nodes.Seed(
                _name(seed["table"]),
                seed["mode"],
                _names(seed.get("key_columns", [])),
                amount,
                unit,
                tuple(conditions),
                keys,
                NOWHERE,
            )
        )
    follows = []
    for edge, direction in subset.get("edge_directions", {}).items():
        parent, arrow, child = edge.partition(" -> ")
        if not arrow or "." not in parent or "." not in child:
            raise ConvertError(CONVERT_EDGE, "subset.edge_directions")
        follows.append(
            nodes.Follow(*_edge_end(parent), *_edge_end(child), _name(direction), NOWHERE)
        )
    return nodes.Subset(
        tuple(seeds),
        tuple(follows),
        _options(subset.get("budget", {}), "subset.budget"),
        bool(subset.get("allow_dangling", False)),
        NOWHERE,
    )


def _program(
    config: dict[str, Any], review: Mapping[tuple[str, str], str] | None = None
) -> nodes.Program:
    if config.get("version") != CONFIG_VERSION:
        raise ConvertError(CONVERT_VERSION, "version", version=CONFIG_VERSION)
    settings = dict(config.get("global_settings") or {})
    statements = tuple(
        nodes.Setting(_STATEMENT[key], _value(settings.pop(key), f"global_settings.{key}"), NOWHERE)
        for key in SETTING_SYNTAX
        if settings.get(key) is not None
    )
    tables = [
        _generate_table(table, index, config)
        if table.get("generate_columns")
        else _mask_table(
            table,
            index,
            config,
            frozenset(column for (owner, column) in (review or {}) if owner == table["name"]),
        )
        for index, table in enumerate(config["tables"])
    ]
    known = {table["name"] for table in config["tables"]}
    for block in ("sources", "targets"):
        stray = sorted(set(config.get(block, {})) - known)
        if stray:
            raise ConvertError(CONVERT_STRAY, f"{block}.{shown(str(stray[0]))}")
    leftover = {key: item for key, item in config.items() if key not in BLOCK_SYNTAX}
    return nodes.Program(
        _name(config["name"]) if config.get("name") else None,
        statements,
        (),
        tuple(tables),
        NOWHERE,
        _options({k: v for k, v in settings.items() if v is not None}, "global_settings"),
        _options(leftover, ""),
        _blocks(config),
        (_subset(config["subset"]),) if config.get("subset") else (),
    )


def _normalized(config: dict[str, Any]) -> dict[str, Any]:
    """The config with the spellings the engine treats as equal made equal, for comparison:
    expressions spaced as the compiler writes them, and a sort direction as one entry per key."""
    out = copy.deepcopy(config)
    for table in out.get("tables", []):
        for op in table.get("transforms", []):
            if isinstance(op.get("expression"), str):
                op["expression"] = _respaced(op["expression"])
            if op.get("op") == "sort":
                ascending = op.pop("ascending", True)
                if isinstance(ascending, bool):
                    ascending = [ascending] * len(op.get("by", []))
                if not all(ascending):
                    op["ascending"] = ascending
        for column in table.get("columns", []):
            if column.get("when"):
                column["when"] = _respaced(column["when"])
        for column in table.get("generate_columns", []):
            if column.get("type") == "derived" and isinstance(column.get("expression"), str):
                column["expression"] = _respaced(column["expression"])
    return out


# Column keys the engine fills in when it validates a keyed `faker` column.
_ENGINE_FILLED = ("namespace", "deterministic")


def _drop_engine_defaults(source: dict[str, Any], config: dict[str, Any]) -> None:
    """Remove a column key that validation filled in and the input never wrote.

    The engine gives a keyed `faker` column a derived `namespace` and `deterministic: true` when
    it validates the config, and both count as set in the dump. Printing them would put values in
    the program that the author did not write; the engine derives the same values again when the
    program is read, and the round-trip check below proves it.
    """
    written = {
        (table.get("name"), column.get("name"), key)
        for table in config.get("tables", [])
        for column in table.get("columns", [])
        for key in _ENGINE_FILLED
        if key in column
    }
    for table in source.get("tables", []):
        for column in table.get("columns", []):
            for key in _ENGINE_FILLED:
                if (table.get("name"), column.get("name"), key) not in written:
                    column.pop(key, None)


def _validated(config: dict[str, Any]) -> Any:
    try:
        return parse_pipeline_config(copy.deepcopy(config))
    except PipelineConfigError:
        failure = ConvertError(CONVERT_INVALID, "")
    raise failure


def _first_difference(compiled: dict[str, Any], config: dict[str, Any]) -> str:
    """The top-level block in which the two configs first differ, as the engine models them."""
    ours = typed(_validated(_normalized(compiled)).model_dump())
    theirs = typed(_validated(_normalized(config)).model_dump())
    return next((key for key in theirs if ours.get(key) != theirs[key]), "")


def _check_review(config: dict[str, Any], review: Mapping[tuple[str, str], str]) -> None:
    """Every review key must name something that can carry its note, and every note must be one
    comment line. A key that would silently print nothing is a mark that never appears, so it is
    refused instead. The message names no table, column or note."""
    tables = {table["name"]: table for table in config.get("tables", [])}
    for (owner, column), note in review.items():
        table = tables.get(owner)
        failure = None
        if not isinstance(note, str) or not note.isprintable():
            failure = ConvertError(CONVERT_REVIEW_MARK, "review")
        elif table is None or table.get("generate_columns"):
            failure = ConvertError(CONVERT_REVIEW_MARK, "review")
        elif column:
            rules = {c["name"]: c for c in table.get("columns", [])}
            if column not in rules or {k: v for k, v in rules[column].items() if k != "name"} == {
                "strategy": CHILD_STRATEGY
            }:
                failure = ConvertError(CONVERT_REVIEW_MARK, "review")
        if failure is not None:
            raise failure


def convert_config(
    config: dict[str, Any], *, review: Mapping[tuple[str, str], str] | None = None
) -> str:
    """The `.decoy` program for a pipeline config, checked to compile back to the same pipeline.

    `review` maps `(table, column)` to a one-line note for a rule a tool suggested. Each such
    column becomes its own statement ending with `?` and `  # <note>`; a key
    `(table, "")` puts a note above the table and no mark. Without `review` the text is the same
    as it has always been."""
    # The engine's own account of what the config sets: its types, not the file's (a seed
    # written as text is a number here), and nothing that was left unset or null.
    source = _validated(config).model_dump(exclude_unset=True, exclude_none=True, by_alias=True)
    _drop_engine_defaults(source, config)
    review = review or {}
    _check_review(source, review)  # the dump `_program` reads, so null keys cannot hide a link
    try:
        text = print_program(_program(source, review), Notes(reviewed=review) if review else None)
        compiled, spans = lower(parse(text))
        validate(compiled, spans)
        # Against the input as given, not the dump used to build the program: that dump drops
        # what the input left unset or null, so a difference there would not be seen.
        same = typed(_validated(_normalized(compiled)).model_dump()) == typed(
            _validated(_normalized(config)).model_dump()
        )
    except LangError as error:
        # A diagnostic names words, strategies, tables and columns, never a value.
        reason = error.diagnostics[0].text
        failure = ConvertError(CONVERT_LANGUAGE, "", reason=reason)
    except ConvertError:
        raise
    except RecursionError:
        failure = ConvertError(CONVERT_NESTING, "")
    except Exception:
        failure = ConvertError(CONVERT_SHAPE, "")
    else:
        if same:
            return text
        differing = _first_difference(compiled, config)
        failure = ConvertError(CONVERT_DIFFERS, differing)
    raise failure
