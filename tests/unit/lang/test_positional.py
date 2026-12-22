"""The word `positional` after a call: the position draw of a `faker` rule (KEY-ONE, AT-C4)."""

from __future__ import annotations

import pytest

from decoy.lang import (
    ConvertError,
    LangError,
    compile_text,
    convert_config,
    format_text,
    lower_text,
)

_BASE = """decoy 1

pipeline demo {
  seed 42

  mask people from csv("in.csv", header: true) to parquet("out.parquet") {
    ssn : redact
  }
}
"""


def _rule(rule: str) -> str:
    return _BASE.replace("ssn : redact", rule)


def _column(rule: str) -> dict:
    """The lowered column, before the engine looks at it: these tests are about the word.

    Engine 0.28.18 refuses `deterministic: false` on a `faker` rule outside a composite group,
    so a plain `faker ... positional` lowers here but does not compile (see the refusal test)."""
    [column] = lower_text(_rule(rule)).config["tables"][0]["columns"]
    return column


_GROUP = "{first_name, last_name, email} : faker(composite_name_email) in n"


def test_positional_lowers_to_deterministic_false() -> None:
    column = _column("name : faker(person_name) in people positional")
    assert column["deterministic"] is False
    assert column["namespace"] == "people"


def test_a_plain_faker_with_positional_is_refused_by_the_engine() -> None:
    with pytest.raises(LangError) as caught:
        compile_text(_rule("name : faker(person_name) in n positional"))
    assert "faker_requires_value_key" in str(caught.value.diagnostics[0].engine_code)


def test_a_composite_group_lowers_the_positional_draw() -> None:
    columns = lower_text(_rule(f"{_GROUP} positional")).config["tables"][0]["columns"]
    assert [c["deterministic"] for c in columns] == [False, False, False]


def test_a_positional_composite_group_is_refused_by_the_engine() -> None:
    """Engine 0.28.19 keys every composite group on its members, so a member with
    `deterministic: false` is refused with `faker_requires_value_key`."""
    with pytest.raises(LangError) as caught:
        compile_text(_rule(f"{_GROUP} positional"))
    codes = [str(d.engine_code) for d in caught.value.diagnostics]
    assert any("faker_requires_value_key" in code for code in codes), codes


def test_positional_comes_before_vaulted_and_when() -> None:
    column = _column("name : faker(person_name) positional vaulted when name != 'x'")
    assert column["deterministic"] is False
    assert column["vault"] is True
    assert column["when"] == "name != 'x'"


def test_no_word_leaves_the_key_out() -> None:
    assert "deterministic" not in _column("name : faker(person_name)")


def test_deterministic_still_lowers_to_true() -> None:
    assert _column("name : faker(person_name) in n deterministic")["deterministic"] is True


@pytest.mark.parametrize(
    "words", ["deterministic positional", "positional deterministic", "positional positional"]
)
def test_two_mode_words_are_refused_with_a_place(words: str) -> None:
    text = _rule(f"name : faker(person_name) in n {words}")
    with pytest.raises(LangError) as caught:
        compile_text(text)
    [problem] = caught.value.diagnostics
    assert problem.code == "lang.syntax"
    assert problem.span is not None


def test_a_let_name_cannot_take_the_word() -> None:
    text = _BASE.replace("mask people", "let who = faker(person_name)\n  mask people").replace(
        "ssn : redact", "ssn : who positional"
    )
    with pytest.raises(LangError) as caught:
        compile_text(text)
    assert caught.value.diagnostics[0].code == "lang.let_modified"


def test_option_cannot_spell_the_word_as_an_option() -> None:
    with pytest.raises(LangError) as caught:
        compile_text(_rule("name : faker(person_name, deterministic: false)"))
    assert caught.value.diagnostics[0].code == "lang.option_not_allowed"


def test_convert_refuses_a_positional_composite_group() -> None:
    """`convert` checks the config with the engine, so the one place `positional` could appear
    (a composite group, since 0.28.19 refuses a plain `faker`) is refused too."""
    config = lower_text(_rule(f"{_GROUP} positional")).config
    with pytest.raises(ConvertError):
        convert_config(config)


def test_convert_prints_deterministic_for_true_and_nothing_for_absent() -> None:
    on = compile_text(_rule("name : faker(person_name) in n deterministic")).config
    assert "deterministic" in convert_config(on)
    assert "positional" not in convert_config(on)
    off = compile_text(_rule("name : faker(person_name)")).config
    assert "positional" not in convert_config(off)


def test_convert_leaves_an_explicit_false_on_another_strategy_alone() -> None:
    config = compile_text(_rule("name : redact")).config
    config["tables"][0]["columns"][0]["deterministic"] = False
    assert "positional" not in convert_config(config)


def test_fmt_round_trips_the_word() -> None:
    text = _rule("name : faker(person_name) in n positional")
    once = format_text(text)
    assert "positional" in once
    assert format_text(once) == once
    assert lower_text(once).config == lower_text(text).config


def test_fmt_round_trips_the_word_on_a_composite_group() -> None:
    text = _rule(f"{_GROUP} positional")
    once = format_text(text)
    assert "positional" in once
    assert format_text(once) == once
    assert lower_text(once).config == lower_text(text).config


def test_a_column_may_still_be_called_positional_when_quoted() -> None:
    config = compile_text(_rule("'positional' : redact")).config
    assert config["tables"][0]["columns"][0]["name"] == "positional"


def _names(*rules: str) -> list[str]:
    config = lower_text(_rule("\n    ".join(rules))).config
    return [column["name"] for column in config["tables"][0]["columns"]]


@pytest.mark.parametrize(
    "rules",
    [
        ("keep a, b", "positional : redact"),
        ("a : redact", "positional : redact"),
        ("a : faker(person_name)", "positional : redact"),
        ("a : faker(person_name) in n", "positional : redact"),
        ("a : faker(person_name) in n deterministic", "positional : redact"),
        ("a : faker(person_name) positional", "positional : redact"),
        ("keep a", "positional, b : redact"),
        ("a : faker(person_name)", "positional as integer : top_code(upper: 89)"),
        ("a : faker(person_name)", "{positional, b} : faker(composite_name_email)"),
    ],
)
def test_an_unquoted_column_named_positional_still_starts_a_statement(
    rules: tuple[str, ...],
) -> None:
    assert "positional" in _names(*rules)


@pytest.mark.parametrize(
    "rules",
    [
        ("keep a, b", "positional : redact"),
        ("a : redact", "positional : redact"),
        ("a : faker(person_name)", "positional : redact"),
        ("a : faker(person_name) in n", "positional : redact"),
        ("a : faker(person_name) in n deterministic", "positional : redact"),
        ("keep a", "positional, b : redact"),
        ("a : faker(person_name)", "positional as integer : top_code(upper: 89)"),
    ],
)
def test_a_column_named_positional_compiles_after_a_valid_rule(rules: tuple[str, ...]) -> None:
    config = compile_text(_rule("\n    ".join(rules))).config
    assert "positional" in [c["name"] for c in config["tables"][0]["columns"]]


def test_the_word_after_a_call_is_not_taken_for_a_column_name() -> None:
    assert _names("a : faker(person_name) positional", "b : redact") == ["a", "b"]
