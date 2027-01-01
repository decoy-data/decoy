"""Property: a valid pipeline config converts to a program that compiles back to the same model.

The generator builds masked tables (rules with options of every value type, option keys that are
words of the language, conditions, shaping, one foreign key), a generated table, settings, a
subset seed and three checks. It does not build coherent groups, composite keys or a column with
both a link and a rule; those have enumerated cases in `test_convert.py`. Expressions are
generated already spaced as the compiler writes them, so the comparison is exact; respacing has
its own test there. Hypothesis runs derandomized, so a failure reproduces from the test alone.
"""

from __future__ import annotations

import copy
import re
from typing import Any

import pytest
from decoy_engine import parse_pipeline_config
from decoy_engine.config import PipelineConfigError
from hypothesis import HealthCheck, assume, given, settings
from hypothesis import strategies as st

from decoy.lang import compile_text, convert_config, format_text
from decoy.lang._convert import typed
from decoy.lang._parse import parse
from decoy.lang._print import print_program

# Plain words, words of the language, and names that need quoting.
_NAMES = st.sampled_from(
    [
        "id",
        "email",
        "total",
        "keep",
        "in",
        "when",
        "where",
        "mask",
        "seed",
        "true",
        "First Name",
        "amount_2",
        "desc",
        "x",
        "y",
        "z",
        "Zip-Code",
        "order",
        "limit",
        "null",
        "tier",
    ]
)
_WORDS = st.one_of(_NAMES, st.text('abc XYZ_-./\\"é\n', min_size=1, max_size=8))
_SCALARS = st.one_of(
    st.booleans(),
    st.integers(-(10**9), 10**9),
    st.floats(allow_nan=False, allow_infinity=False, width=32),
    _WORDS,
)
_VALUES = st.recursive(
    _SCALARS,
    lambda inner: st.one_of(
        st.lists(inner, max_size=3), st.dictionaries(_WORDS, inner, max_size=3)
    ),
    max_leaves=6,
)
# Equal to Python and different to the engine: adjacent columns must not be merged over these.
_LOOKALIKES = st.sampled_from([1, True, 1.0, "1", "true", [1], [True]])
_KEYS = st.sampled_from(["note", "seed", "true", "if", "unique", "in", "Odd Key"])
_WHEN = st.sampled_from(["x == 1", "x == 1 and y != 'a'", "x in ['a', 'b']", "not (x < 2)"])
_SHAPING = [
    {"op": "filter", "expression": "x > 1 and y < 9"},
    {"op": "derive", "column": "derived_total", "expression": "x * 2"},
    {"op": "sort", "by": ["x", "y"], "ascending": [True, False]},
    {"op": "sort", "by": ["x"]},
    {"op": "limit", "n": 500},
    {"op": "dedupe"},
    {"op": "dedupe", "columns": ["x"]},
    {"op": "drop_column", "columns": ["never_masked"]},
]


@st.composite
def _rule(draw: st.DrawFn) -> dict:
    kind = draw(st.sampled_from(["redact", "passthrough", "hash", "faker", "fpe", "truncate"]))
    rule: dict = {"strategy": kind}
    if kind in ("hash", "fpe"):
        rule["namespace"] = draw(st.sampled_from(["ids", "other"]))
    if kind == "faker":
        rule["provider"] = draw(st.sampled_from(["person_name", "person_email"]))
        if draw(st.booleans()):
            rule["deterministic"] = True
            rule["namespace"] = "people"
    if kind == "fpe":
        rule["provider_config"] = {"charset": draw(st.sampled_from(["digits", "ALPHANUM"]))}
    if kind == "truncate":
        rule["provider_config"] = {
            "length": draw(st.integers(1, 2)),
            draw(_KEYS): draw(st.one_of(_LOOKALIKES, _VALUES)),
        }
    if kind != "passthrough" and draw(st.booleans()):
        rule["when"] = draw(_WHEN)
    return rule


def _source(draw: st.DrawFn) -> dict:
    if draw(st.booleans()):
        return {"type": "file", "format": "parquet", "path": draw(_WORDS)}
    return {
        "type": "file",
        "format": "csv",
        "path": draw(_WORDS),
        "has_header": True,
        "delimiter": draw(st.sampled_from([",", "|", ";"])),
    }


def _generated(draw: st.DrawFn) -> dict:
    return {
        "name": "generated rows",
        "row_count": draw(st.integers(0, 50)),
        "generate_columns": [
            {"name": "id", "type": "sequence", "start": draw(st.integers(0, 9)), "unique": True},
            {
                "name": "kind",
                "type": "categorical",
                "categories": ["a b", "c"],
                "weights": [0.25, 0.75],
            },
            {"name": "label", "type": "derived", "expression": "concat(kind, '-', id)"},
            {"name": "flag", "type": "constant", "value": draw(_LOOKALIKES)},
        ],
    }


@st.composite
def _configs(draw: st.DrawFn) -> dict:
    names = draw(st.lists(_NAMES, min_size=1, max_size=3, unique=True))
    config: dict = {"version": 2, "global_settings": {"seed": draw(st.integers(0, 2**31))}}
    if draw(st.booleans()):
        config["global_settings"]["post_validation"] = draw(st.booleans())
    config["sources"], config["tables"], config["targets"] = {}, [], {}
    for name in names:
        columns = draw(st.lists(_NAMES, min_size=1, max_size=5, unique=True))
        table: dict = {"name": name, "columns": [{"name": c, **draw(_rule())} for c in columns]}
        shaping = draw(st.lists(st.sampled_from(_SHAPING), max_size=3))
        if shaping:
            table["transforms"] = shaping
        config["tables"].append(table)
        config["sources"][name] = _source(draw)
        config["targets"][name] = {"type": "file", "format": "csv", "path": draw(_WORDS)}
    if len(names) > 1 and draw(st.booleans()):
        parent, child = config["tables"][0], config["tables"][1]
        parent["columns"][0].update({"strategy": "hash", "namespace": "ids"})
        parent["columns"][0].pop("when", None)
        child["columns"][0] = {"name": child["columns"][0]["name"], "strategy": "from_parent"}
        config["relationships"] = [
            {
                "parent": {"table": parent["name"], "columns": [parent["columns"][0]["name"]]},
                "children": [{"table": child["name"], "columns": [child["columns"][0]["name"]]}],
                "orphan_policy": draw(st.sampled_from(["preserve", "remap", "warn", "fail"])),
                "namespace": "ids",
            }
        ]
    if draw(st.booleans()):
        config["tables"].append(_generated(draw))
        config["targets"]["generated rows"] = {
            "type": "file",
            "format": "parquet",
            "path": "g.parquet",
        }
    if draw(st.booleans()):
        first = config["tables"][0]
        seed = {
            "table": first["name"],
            "mode": "sample",
            "key_columns": [first["columns"][0]["name"]],
            "fraction": draw(st.sampled_from([0.01, 0.125, 0.333, 1.0])),
        }
        config["subset"] = {"seeds": [seed]}
    if draw(st.booleans()):
        config["delivery"] = {"mode": draw(st.just("strict"))}
    if draw(st.booleans()):
        config["pre_scan"] = {"detectors": ["regex"]}
    if draw(st.booleans()):
        config["validators"] = [
            {"name": "leak_check", "params": {"min_rows": draw(st.integers(1, 99))}}
        ]
    return config


def _model(config: dict) -> dict:
    return parse_pipeline_config(copy.deepcopy(config)).model_dump()


_SETTINGS = settings(
    max_examples=200, deadline=None, derandomize=True, suppress_health_check=[HealthCheck.too_slow]
)


@_SETTINGS
@given(_configs())
def test_a_valid_config_converts_and_compiles_back_to_the_same_model(config: dict) -> None:
    try:
        wanted = _model(config)
    except PipelineConfigError:
        assume(False)
    compiled = compile_text(convert_config(config)).config
    assert typed(_model(compiled)) == typed(wanted)


@_SETTINGS
@given(_configs())
def test_printing_is_a_fixed_point(config: dict) -> None:
    try:
        _model(config)
    except PipelineConfigError:
        assume(False)
    text = convert_config(config)
    assert print_program(parse(text)) == text


# -- the `as <shape>` clause (COLUMN-SHAPE-RULE C2) -------------------------------------------


_FILE = {"type": "file", "format": "csv", "path": "t.csv", "has_header": True}


def _squashed(text: str) -> str:
    """The text with each run of spaces as one, so a test does not depend on column alignment."""
    return re.sub(r" +", " ", text)


def _config(columns: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "version": 2,
        "global_settings": {"seed": 7},
        "sources": {"t": dict(_FILE)},
        "tables": [{"name": "t", "columns": columns}],
        "targets": {"t": {"type": "file", "format": "csv", "path": "out.csv"}},
    }


def _date(name: str, **config: object) -> dict[str, Any]:
    return {
        "name": name,
        "strategy": "date_shift",
        "namespace": "dates",
        "provider_config": {"min_days": -30, "max_days": 30, **config},
    }


def _number(
    name: str, logical: str, parse_format: dict[str, Any], **extra: object
) -> dict[str, Any]:
    strategy, options = (
        ("top_code", {"upper": 89}) if logical == "integer" else ("bucketize", {"width": 10})
    )
    return {
        "name": name,
        "strategy": strategy,
        "provider_config": options,
        "logical_type": logical,
        "parse_format": parse_format,
        **extra,
    }


_INTEGER = {"id": "integer/ascii/v1"}
_DECIMAL = {"id": "decimal/plain/v1", "precision": 12, "scale": 2}


def test_shapes_print_and_round_trip() -> None:
    config = _config(
        [
            _date("dob", date_format="%m/%d/%Y"),
            _date("admitted", date_format="%m/%d/%Y"),
            _date("born", date_format="%Y-%m-%d"),
            _number("age", "integer", _INTEGER),
            _number("income", "decimal", _DECIMAL),
        ]
    )
    text = _squashed(convert_config(config))
    assert (
        'dob, admitted as date("%m/%d/%Y") : date_shift(min_days: -30, max_days: 30) in dates'
        in text
    )
    assert 'born as date("%Y-%m-%d") : date_shift(min_days: -30, max_days: 30) in dates' in text
    assert "age as integer : top_code(upper: 89)" in text
    assert "income as decimal(precision: 12, scale: 2) : bucketize(width: 10)" in text
    compiled = compile_text(text).config["tables"][0]["columns"]
    expected = config["tables"][0]["columns"]
    assert [typed(sorted_items(c)) for c in compiled] == [typed(sorted_items(c)) for c in expected]


def test_a_kept_column_with_a_type_round_trips() -> None:
    kept = {**_number("age", "integer", _INTEGER), "strategy": "passthrough"}
    kept.pop("provider_config", None)
    config = _config([kept, {"name": "id", "strategy": "passthrough"}])
    text = convert_config(config)
    assert "age as integer : passthrough" in _squashed(text)
    assert "keep id" in text
    assert format_text(text) == text
    assert _model(compile_text(text).config) == _model(config)


def test_a_kept_column_with_a_contract_that_as_cannot_say_keeps_its_options() -> None:
    kept = {**_number("age", "integer", _INTEGER, error_policy="null"), "strategy": "passthrough"}
    kept.pop("provider_config", None)
    config = _config([kept])
    text = convert_config(config)
    assert " as " not in text and "error_policy" in text
    assert _model(compile_text(text).config) == _model(config)


_STRING = {"id": "string/exact/v1"}


def _declared_text(name: str, strategy: str, **extra: object) -> dict[str, Any]:
    return {
        "name": name,
        "strategy": strategy,
        "logical_type": "string",
        "parse_format": dict(_STRING),
        **extra,
    }


def test_a_string_column_is_written_as_text_and_round_trips() -> None:
    config = _config(
        [
            _declared_text("units", "passthrough"),
            _declared_text("plan", "redact", error_policy="fail"),
        ]
    )
    text = convert_config(config)
    assert "units as text : passthrough" in _squashed(text)
    assert "plan as text : redact" in _squashed(text)
    assert format_text(text) == text
    config["tables"][0]["columns"][1].pop("error_policy")  # what the engine adds by itself
    assert _model(compile_text(text).config) == _model(config)


@pytest.mark.parametrize(
    "extra",
    [
        {"sentinel_to_null": {"id": "sentinel/exact/v1", "values": ["NA"]}},
        {"error_policy": "null"},
        {"output_format": {"id": "string/exact/v1"}},
    ],
    ids=["sentinels", "policy", "output"],
)
def test_a_string_contract_that_as_cannot_say_keeps_its_options(extra: dict[str, Any]) -> None:
    config = _config([_declared_text("units", "passthrough", **extra)])
    text = convert_config(config)
    assert " as " not in text
    assert _model(compile_text(text).config) == _model(config)


def sorted_items(column: dict[str, Any]) -> dict[str, Any]:
    """The column with keys in one order, so the comparison is on values and their types."""
    return {key: column[key] for key in sorted(column)}


def test_the_printed_text_is_the_formatted_text() -> None:
    text = convert_config(
        _config([_date("dob", date_format="%Y"), _number("age", "integer", _INTEGER)])
    )
    assert format_text(text) == text


@pytest.mark.parametrize(
    "column",
    [
        # A date format under a strategy that does not read dates stays an option.
        {
            "name": "x",
            "strategy": "hash",
            "namespace": "ids",
            "provider_config": {"date_format": "%Y"},
        },
        # F06 contracts the shape cannot say stay options.
        _number("age", "integer", {"id": "integer/ascii/v1", "bit_width": 16}),
        # Any F06 field beyond the declaration is a contract `as` does not describe.
        _number("age", "integer", _INTEGER, error_policy="null"),
        _number("age", "integer", _INTEGER, output_format={"id": "integer/ascii/v1"}),
        _number(
            "age",
            "integer",
            _INTEGER,
            sentinel_to_null={"id": "sentinel/exact/v1", "values": ["-1"]},
        ),
        _number(
            "n", "decimal", {"id": "decimal/grouped/v1", "precision": 9, "scale": 2, "group": ","}
        ),
        # An F06 date is not the `date(...)` shape.
        {
            "name": "d",
            "strategy": "date_shift",
            "namespace": "dates",
            "logical_type": "date",
            "parse_format": {"id": "date/strptime/v1", "format": "%Y-%m-%d"},
            "provider_config": {"min_days": 1, "max_days": 2},
        },
    ],
)
def test_what_a_shape_cannot_say_stays_an_option(column: dict[str, Any]) -> None:
    text = convert_config(_config([column]))
    assert " as " not in text


def test_an_explicit_fail_policy_is_what_the_engine_adds_so_as_covers_it() -> None:
    text = _squashed(
        convert_config(_config([_number("age", "integer", _INTEGER, error_policy="fail")]))
    )
    assert "age as integer : top_code(upper: 89)" in text


def test_a_coherent_group_keeps_its_date_format_as_an_option() -> None:
    first, second = _date("a", date_format="%Y"), _date("b", date_format="%Y")
    first["coherent_with"], second["coherent_with"] = ["b"], ["a"]
    text = convert_config(_config([first, second]))
    assert " as " not in text
    assert "date_format" in text


def test_columns_with_different_formats_are_not_merged() -> None:
    text = convert_config(_config([_date("a", date_format="%Y"), _date("b", date_format="%d")]))
    assert text.count("date_shift") == 2


def test_a_review_mark_goes_after_the_treatment() -> None:
    config = _config([_date("dob", date_format="%Y-%m-%d")])
    text = _squashed(convert_config(config, review={("t", "dob"): "check the format"}))
    assert 'dob as date("%Y-%m-%d") : date_shift(min_days: -30, max_days: 30) in dates ?' in text


_PROGRAM = """decoy 1

pipeline {{
  seed 1

  mask t from csv("a.csv", header: true) to csv("b.csv") {{
{rules}
  }}
}}
"""


def _program(*rules: str) -> str:
    return _PROGRAM.format(rules="\n".join(f"    {rule}" for rule in rules))


def test_column_named_as_works_unquoted() -> None:
    [first] = compile_text(_program("as : hash in ids")).config["tables"][0]["columns"]
    assert (first["name"], first["strategy"]) == ("as", "hash")
    [second] = compile_text(_program("as as integer : top_code(upper: 89)")).config["tables"][0][
        "columns"
    ]
    assert (second["name"], second["logical_type"]) == ("as", "integer")


@pytest.mark.parametrize("before", ["keep a", "keep a, b", "drop a, b", "dedupe on a, b", "dedupe"])
def test_a_column_named_as_after_a_list_of_names_still_starts_a_rule(before: str) -> None:
    """The word `as` is a keyword only after the names of a rule, so a rule for a column of that
    name directly after another statement keeps the meaning it had before the clause existed."""
    columns = compile_text(_program(before, "as : hash in ids")).config["tables"][0]["columns"]
    assert [c["name"] for c in columns][-1] == "as"


@pytest.mark.parametrize("rule", ["as, b : hash in ids", "as as integer : top_code(upper: 89)"])
def test_a_column_named_as_is_printed_bare_and_reads_back(rule: str) -> None:
    text = _program(rule)
    assert _squashed(format_text(text)) == _squashed(text)
    assert compile_text(format_text(text)).config == compile_text(text).config


def test_formatting_keeps_a_shape_clause() -> None:
    text = _program('a,b   as   date( "%Y" ) : date_shift in dates')
    assert 'a, b as date("%Y") : date_shift in dates' in format_text(text)


@pytest.mark.parametrize(
    "written",
    [
        "age as # why\n integer : top_code(upper: 89)",
        "age as integer # why\n : top_code(upper: 89)",
        'dob as date("%Y") # why\n # and more\n : date_shift in dates',
        "age as 'integer' : top_code(upper: 89)",
    ],
)
def test_a_comment_may_stand_inside_a_shape_clause(written: str) -> None:
    [column] = compile_text(_program(written)).config["tables"][0]["columns"]
    assert column["name"] in ("age", "dob")
    assert ("logical_type" in column) or column["provider_config"]["date_format"] == "%Y"


def test_a_comment_after_a_column_named_as_does_not_start_a_shape() -> None:
    """`# note:` holds a word and a colon; the lookahead must not read them as `name :`."""
    rules = ("keep a, b", "as # note:", ": hash in ids")
    columns = compile_text(_program(*rules)).config["tables"][0]["columns"]
    assert columns[-1]["name"] == "as"


# --- an address group that keeps a column round trips at each width ----------------------------

_CITY_GROUP = "{city, state, zip} : faker(composite_city_state_zip, dtype: %s, keep: [state])"


@pytest.mark.parametrize("width", ["string", "large_string"])
def test_a_keep_group_round_trips_with_one_width_on_every_member(width: str) -> None:
    config = compile_text(_program(_CITY_GROUP % width)).config
    columns = config["tables"][0]["columns"]
    assert [c["dtype"] for c in columns] == [width] * 3
    text = convert_config(config)
    assert _CITY_GROUP % width in " ".join(text.split())
    assert "keep state" not in text
    assert compile_text(text).config == config
