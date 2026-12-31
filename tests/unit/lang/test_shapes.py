"""`as <shape>` on a mask rule: the parser, the lowering and the errors.

The shape clause says what the data in a column looks like. It lowers to the engine fields the
strategy's catalog row names (`StrategyInfo.shape`), so the language keeps no list of strategies.
"""

from __future__ import annotations

import dataclasses
from collections.abc import Callable, Iterator
from typing import Any

import pytest
from decoy_engine import strategy_catalog

from decoy.lang import LangError, compile_text, lower_text
from decoy.lang import _shapes as shapes
from decoy.lang._errors import Diagnostic

_BASE = """decoy 1

pipeline demo {
  seed 42
  let cap = top_code(upper: 89)
  let moved = date_shift(min_days: -1, max_days: 1, date_format: "%d/%m/%Y") in dates

  mask people from csv("in.csv", header: true) to csv("out.csv") {
    ssn : redact
  }
}
"""
_RULE_LINE = 9  # the line of the rule in `_BASE`
_RULE_COLUMN = 5


def _with_rule(rule: str) -> str:
    return _BASE.replace("ssn : redact", rule)


def _outcome(text: str) -> tuple[list[dict[str, Any]], list[Any]]:
    """The columns of the first table, and the problems; one of the two is empty. A refusal is a
    value here, so a missing feature fails an assertion instead of raising from the helper."""
    try:
        return compile_text(text).config["tables"][0]["columns"], []
    except LangError as error:
        return [], list(error.diagnostics)


def _columns(rule: str) -> list[dict[str, Any]]:
    columns, problems = _outcome(_with_rule(rule))
    assert [(p.code, p.message) for p in problems] == []
    return columns


def _problems(rule: str) -> list[Any]:
    columns, problems = _outcome(_with_rule(rule))
    assert columns == []
    return problems


def _where(problem: Diagnostic) -> tuple[int, int]:
    return problem.span.line, problem.span.column


# -- lowering ---------------------------------------------------------------------------------


def test_as_date_lowers_to_date_format() -> None:
    rule = 'dob, admitted as date("%m/%d/%Y") : date_shift(min_days: -30, max_days: 30) in dates'
    shaped = {
        "strategy": "date_shift",
        "namespace": "dates",
        "provider_config": {"min_days": -30, "max_days": 30, "date_format": "%m/%d/%Y"},
    }
    assert _columns(rule) == [{"name": "dob", **shaped}, {"name": "admitted", **shaped}]


def test_as_date_lowers_to_date_format_and_not_to_an_f06_date() -> None:
    [column] = _columns('d as date("%Y-%m-%d") : bucket_perturb(bucket: month) in dates')
    assert column["provider_config"]["date_format"] == "%Y-%m-%d"
    assert "logical_type" not in column
    assert "parse_format" not in column


def test_as_integer_lowers_to_f06() -> None:
    [column] = _columns("age as integer : top_code(upper: 89)")
    assert column == {
        "name": "age",
        "strategy": "top_code",
        "provider_config": {"upper": 89},
        "logical_type": "integer",
        "parse_format": {"id": "integer/ascii/v1"},
    }


def test_as_decimal_lowers_to_f06() -> None:
    [column] = _columns("income as decimal(precision: 12, scale: 2) : bucketize(width: 10000)")
    assert column == {
        "name": "income",
        "strategy": "bucketize",
        "provider_config": {"width": 10000},
        "logical_type": "decimal",
        "parse_format": {"id": "decimal/plain/v1", "precision": 12, "scale": 2},
    }


def test_as_reaches_a_rule_through_a_let() -> None:
    [column] = _columns("age as integer : cap")
    assert column["strategy"] == "top_code"
    assert column["logical_type"] == "integer"


def test_the_source_map_points_a_lowered_shape_at_its_clause() -> None:
    spans = lower_text(_with_rule("age as integer : top_code(upper: 89)")).source_map
    path = ("tables", 0, "columns", 0)
    clause = (_RULE_LINE, _RULE_COLUMN + len("age "))
    assert (spans[(*path, "logical_type")].line, spans[(*path, "logical_type")].column) == clause
    assert spans[(*path, "parse_format")] == spans[(*path, "logical_type")]


def test_a_rule_without_as_lowers_as_before() -> None:
    [column] = _columns('d : date_shift(date_format: "%Y") in dates')
    assert column["provider_config"] == {"date_format": "%Y"}
    assert "logical_type" not in column


def test_as_takes_the_review_mark_after_the_treatment() -> None:
    lowered = lower_text(_with_rule("age as integer : top_code(upper: 89) ?"))
    assert len(lowered.unreviewed) == 1
    assert lowered.config["tables"][0]["columns"][0]["logical_type"] == "integer"


def test_a_quoted_shape_word_is_the_same_shape() -> None:
    [column] = _columns("age as 'integer' : top_code(upper: 89)")
    assert column["logical_type"] == "integer"


# -- a kept column ----------------------------------------------------------------------------


def test_a_kept_column_takes_a_number_type() -> None:
    [age, score] = _columns(
        "age as integer : passthrough\n    score as decimal(precision: 9, scale: 2) : passthrough"
    )
    assert age == {
        "name": "age",
        "strategy": "passthrough",
        "logical_type": "integer",
        "parse_format": {"id": "integer/ascii/v1"},
    }
    assert score["logical_type"] == "decimal"
    assert score["parse_format"] == {"id": "decimal/plain/v1", "precision": 9, "scale": 2}


def test_a_list_of_kept_columns_takes_the_type_on_each() -> None:
    columns = _columns("age, visits as integer : passthrough")
    assert [(c["name"], c["logical_type"]) for c in columns] == [
        ("age", "integer"),
        ("visits", "integer"),
    ]


def test_a_kept_column_takes_no_date_format() -> None:
    [problem] = _problems('d as date("%Y-%m-%d") : passthrough')
    assert problem.code == "lang.shape_wrong_family"
    assert "as integer" in str(problem.hint) and "as decimal(" in str(problem.hint)


# -- text --------------------------------------------------------------------------------------

_TEXT = {"logical_type": "string", "parse_format": {"id": "string/exact/v1"}}


@pytest.mark.parametrize("rule", ["redact", "passthrough", "hash in ids", "fpe(radix: 10)"])
def test_as_text_declares_a_string_column(rule: str) -> None:
    [column] = _columns(f"units as text : {rule}")
    assert {key: column[key] for key in _TEXT} == _TEXT


def test_as_text_on_kept_columns_in_a_list() -> None:
    columns = _columns("units, plan as text : passthrough")
    assert [c["logical_type"] for c in columns] == ["string", "string"]


def test_as_text_takes_the_words_for_no_value() -> None:
    words = '{id: "sentinel/exact/v1", values: ["NA"]}'
    [column] = _columns(f"units as text : passthrough(sentinel_to_null: {words})")
    assert column["sentinel_to_null"] == {"id": "sentinel/exact/v1", "values": ["NA"]}
    assert column["logical_type"] == "string"


@pytest.mark.parametrize(
    ("rule", "hint"),
    [
        ("date_shift(min_days: 1, max_days: 2) in dates", 'as date("...")'),
        ("top_code(upper: 5)", "as integer"),
        ("bucketize(width: 5)", "as decimal("),
    ],
)
def test_a_strategy_that_reads_a_date_or_a_number_takes_no_text(rule: str, hint: str) -> None:
    [problem] = _problems(f"n as text : {rule}")
    assert problem.code == "lang.shape_wrong_family"
    assert hint in str(problem.hint) and "as text" not in str(problem.hint)
    assert _where(problem) == (_RULE_LINE, _RULE_COLUMN + len("n "))


@pytest.mark.parametrize("written", ["as text(918273)", 'as text(id: "Sentinel7f3a")'])
def test_as_text_takes_no_arguments(written: str) -> None:
    [problem] = _problems(f"n {written} : redact")
    assert problem.code == "lang.shape_unknown"
    said = f"{problem.message} {problem.hint}"
    assert "takes no arguments" in said
    assert "918273" not in said and "Sentinel7f3a" not in said


def test_as_text_and_a_logical_type_option_are_repeated() -> None:
    [problem] = _problems("n as text : redact(logical_type: string)")
    assert problem.code == "lang.option_repeated"


# -- the language errors ----------------------------------------------------------------------


def test_as_on_hash_is_shape_not_read() -> None:
    [problem] = _problems("ssn as integer : hash in ids")
    assert problem.code == "lang.shape_not_read"
    assert "hash" in problem.message
    assert problem.hint is not None
    assert "remove `as`" in str(problem.hint)
    assert _where(problem) == (_RULE_LINE, _RULE_COLUMN + len("ssn "))


def test_as_integer_on_date_shift_is_wrong_family() -> None:
    [problem] = _problems("d as integer : date_shift(min_days: 1, max_days: 2) in dates")
    assert problem.code == "lang.shape_wrong_family"
    assert "date_shift" in problem.message
    assert problem.hint is not None
    assert "as date(" in str(problem.hint)
    assert _where(problem) == (_RULE_LINE, _RULE_COLUMN + len("d "))


def test_as_decimal_on_top_code_is_wrong_family() -> None:
    [problem] = _problems("n as decimal(precision: 9, scale: 2) : top_code(upper: 5)")
    assert problem.code == "lang.shape_wrong_family"
    assert problem.hint is not None
    assert "as integer" in str(problem.hint)
    assert _where(problem) == (_RULE_LINE, _RULE_COLUMN + len("n "))


def test_as_on_a_strategy_that_needs_no_declaration_is_wrong_family() -> None:
    [problem] = _problems("n as integer : fpe(radix: 10)")
    assert problem.code == "lang.shape_wrong_family"
    assert problem.hint is not None
    assert "remove `as`" in str(problem.hint)


def test_the_rule_is_checked_after_a_let_is_resolved() -> None:
    [problem] = _problems("d as integer : moved")
    assert problem.code == "lang.shape_wrong_family"


def test_as_and_option_repeated() -> None:
    rule = 'd as date("%Y") : date_shift(min_days: 1, max_days: 2, date_format: "%d") in dates'
    [problem] = _problems(rule)
    assert problem.code == "lang.option_repeated"
    assert "date_format" in problem.message
    assert _where(problem) == (_RULE_LINE, _RULE_COLUMN + rule.index("date_format"))


def test_as_and_option_repeated_through_a_let() -> None:
    [problem] = _problems('d as date("%Y") : moved')
    assert problem.code == "lang.option_repeated"


def test_as_integer_and_a_logical_type_option_are_repeated() -> None:
    [problem] = _problems("n as integer : top_code(upper: 5, logical_type: integer)")
    assert problem.code == "lang.option_repeated"
    assert "logical_type" in problem.message


@pytest.mark.parametrize("written", ["as words", "as 'Integer'", "as dates('%Y')", "as number"])
def test_a_word_that_is_not_a_shape_is_shape_unknown(written: str) -> None:
    [problem] = _problems(f"n {written} : top_code(upper: 5)")
    assert problem.code == "lang.shape_unknown"
    assert _where(problem) == (_RULE_LINE, _RULE_COLUMN + len("n "))


@pytest.mark.parametrize(
    "written",
    [
        "as date",
        'as date("%Y", "%m")',
        'as date(format: "%Y")',
        "as date(5)",
        "as date(true)",
        "as integer(5)",
        "as integer(width: 5)",
        "as decimal",
        "as decimal(precision: 5)",
        "as decimal(scale: 2)",
        "as decimal(precision: 5, scale: 2, extra: 1)",
        "as decimal(precision: 5.5, scale: 2)",
        'as decimal(precision: "5", scale: 2)',
        "as decimal(precision: true, scale: 2)",
        "as decimal(5, 2)",
    ],
)
def test_a_shape_with_the_wrong_arguments_is_shape_unknown(written: str) -> None:
    strategy = "date_shift in dates" if "date" in written else "bucketize(width: 5)"
    [problem] = _problems(f"n {written} : {strategy}")
    assert problem.code == "lang.shape_unknown"
    assert _where(problem) == (_RULE_LINE, _RULE_COLUMN + len("n "))


def test_an_error_names_no_value_from_the_program() -> None:
    [problem] = _problems("n as 'secret_word_1' : top_code(upper: 5)")
    assert "secret_word_1" not in problem.message + str(problem.hint or "")
    [problem] = _problems("n as decimal(precision: secret_word_3, scale: 1) : bucketize(width: 5)")
    assert "secret_word_3" not in problem.message + str(problem.hint or "")


def test_every_problem_in_a_table_is_reported() -> None:
    problems = _problems("a as integer : hash in ids\n    b as words : redact")
    assert [p.code for p in problems] == ["lang.shape_not_read", "lang.shape_unknown"]


# -- the grammar ------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "rule",
    [
        "{a, b} as integer : top_code(upper: 5)",
        "keep a as integer",
        "a as integer <- people.id",
        "a as integer, b : top_code(upper: 5)",
        "a as integer as integer : top_code(upper: 5)",
    ],
)
def test_as_is_only_on_the_names_of_a_mask_rule(rule: str) -> None:
    [problem] = _problems(rule)
    assert problem.code == "lang.syntax"


# -- the catalog is the only source of what a strategy reads ----------------------------------


@pytest.fixture
def catalog(monkeypatch: pytest.MonkeyPatch) -> Iterator[Callable[..., None]]:
    """Replace the shape of chosen strategies in the catalog the language reads."""
    real = {info.name: info for info in strategy_catalog()}

    def patch(**shape_by_strategy: object) -> None:
        rows = tuple(
            dataclasses.replace(info, shape=shape_by_strategy.get(name, info.shape))
            for name, info in real.items()
        )
        monkeypatch.setattr(shapes, "strategy_catalog", lambda: rows)
        shapes.strategy_shapes.cache_clear()

    yield patch
    monkeypatch.undo()
    shapes.strategy_shapes.cache_clear()


def test_lowering_reads_catalog(catalog: Callable[..., None]) -> None:
    dated = {i.name: i for i in strategy_catalog()}["date_shift"].shape
    assert dated is not None
    # `hash` is given the date shape and `date_shift` loses its shape: the lowering follows.
    catalog(hash=dated, date_shift=None)
    ok = lower_text(_with_rule('c as date("%Y") : hash in ids')).config
    assert ok["tables"][0]["columns"][0]["provider_config"] == {"date_format": "%Y"}
    with pytest.raises(LangError) as caught:
        lower_text(_with_rule('c as date("%Y") : date_shift in dates'))
    assert [d.code for d in caught.value.diagnostics] == ["lang.shape_not_read"]


def test_a_catalog_row_with_another_declaration_is_wrong_family(
    catalog: Callable[..., None],
) -> None:
    dated = {i.name: i for i in strategy_catalog()}["date_shift"].shape
    assert dated is not None
    catalog(date_shift=dataclasses.replace(dated, declaration="provider_config.other"))
    with pytest.raises(LangError) as caught:
        lower_text(_with_rule('c as date("%Y") : date_shift in dates'))
    assert [d.code for d in caught.value.diagnostics] == ["lang.shape_wrong_family"]
