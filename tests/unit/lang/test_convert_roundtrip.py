"""The converter and the printer write the `as <shape>` clause, and the proof still holds."""

from __future__ import annotations

import re
from typing import Any

import pytest

from decoy.lang import compile_text, convert_config, format_text
from decoy.lang._convert import typed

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


def _date(name: str, **config: Any) -> dict[str, Any]:
    return {
        "name": name,
        "strategy": "date_shift",
        "namespace": "dates",
        "provider_config": {"min_days": -30, "max_days": 30, **config},
    }


def _number(name: str, logical: str, parse_format: dict[str, Any], **extra: Any) -> dict[str, Any]:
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


def test_a_shape_and_the_options_it_does_not_cover_print_together() -> None:
    text = _squashed(
        convert_config(_config([_number("age", "integer", _INTEGER, error_policy="null")]))
    )
    assert 'age as integer : top_code(error_policy: "null", upper: 89)' in text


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
