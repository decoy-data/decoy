"""AC1g6 K1: `LangError`, `Diagnostic` and `ConvertError` carry the text they were built with."""

from __future__ import annotations

import pytest
from decoy_engine.safe_output import SafeText, strict_checks

from decoy._safe_messages import (
    SinkMissError,
    joined,
    joined_semicolon,
    message_of,
    name_text,
)
from decoy.lang import LangError, compile_text
from decoy.lang._codes import CONVERT_LANGUAGE, NOT_CONVERTIBLE, SYNTAX_UNEXPECTED
from decoy.lang._errors import ConvertError, Diagnostic, fail, render

CANARY = "DECOY_CANARY_F31_7Q4Z"
FIXED = "Operation failed."


def _untyped() -> Diagnostic:
    return Diagnostic("lang.syntax", CANARY)


def test_k1_a_langerror_keeps_its_typed_text_and_reads_as_before() -> None:
    error = fail(SYNTAX_UNEXPECTED, found="seed")
    assert message_of(error) is not None
    assert str(error) == "unexpected seed" == error.diagnostics[0].message
    assert error.args == ("unexpected seed",)


def test_k1_a_langerror_joins_every_diagnostic_with_a_semicolon_in_order() -> None:
    first = fail(SYNTAX_UNEXPECTED, found="seed").diagnostics[0]
    second = fail(SYNTAX_UNEXPECTED, found="pipeline").diagnostics[0]
    assert str(LangError([first, second])) == "unexpected seed; unexpected pipeline"


def test_k1_an_untyped_diagnostic_is_a_sink_miss_under_strict_checks() -> None:
    with strict_checks(), pytest.raises(SinkMissError):
        _untyped()


def test_k1_an_untyped_diagnostic_keeps_no_text_in_production() -> None:
    diagnostic = _untyped()
    error = LangError([diagnostic])
    everything = (
        diagnostic.message
        + repr(diagnostic)
        + render(diagnostic)
        + str(error)
        + repr(error)
        + repr(error.args)
        + str(error.diagnostics)
    )
    assert CANARY not in everything
    assert diagnostic.message == FIXED
    assert diagnostic.text is not None and str(diagnostic.text) == FIXED


def test_k1_a_message_given_beside_typed_text_is_replaced_by_the_typed_text() -> None:
    typed = fail(SYNTAX_UNEXPECTED, found="seed").diagnostics[0].text
    diagnostic = Diagnostic("lang.syntax", CANARY, text=typed)
    assert diagnostic.message == "unexpected seed"


@pytest.mark.parametrize("code", [CONVERT_LANGUAGE, NOT_CONVERTIBLE])
def test_k1_a_plain_reason_is_a_sink_miss_under_strict_checks(code) -> None:
    with strict_checks(), pytest.raises(SinkMissError):
        ConvertError(code, "", reason=CANARY)


@pytest.mark.plain_sink_text
@pytest.mark.parametrize("code", [CONVERT_LANGUAGE, NOT_CONVERTIBLE])
def test_k1_a_plain_reason_never_reaches_the_text_in_production(code) -> None:
    error = ConvertError(code, "", reason=CANARY)
    everything = str(error) + repr(error) + repr(error.args) + error.diagnostic.message
    assert CANARY not in everything
    assert FIXED in str(error)


def test_k1_a_typed_reason_is_kept() -> None:
    reason = SafeText.const("a fixed reason")
    error = ConvertError(CONVERT_LANGUAGE, "", reason=reason)
    assert str(error) == "the language cannot write this config: a fixed reason"
    assert ConvertError(NOT_CONVERTIBLE, "", reason=reason).diagnostic.message == "a fixed reason"


def test_k1_an_unexpected_end_of_file_is_withheld_not_a_type_error_under_strict_checks() -> None:
    with strict_checks(), pytest.raises(LangError) as caught:
        compile_text("decoy 1\npipeline {")
    assert any("unexpected <withheld>" in d.message for d in caught.value.diagnostics)


def test_a_name_the_display_rule_refuses_is_fixed_text_under_strict_checks() -> None:
    with strict_checks():
        assert str(name_text("end of file")) == "<withheld>"
        assert str(name_text("seed")) == "seed"


def _texts(*words: str) -> list[SafeText]:
    return [SafeText.const(w) for w in words]


def test_the_comma_join_keeps_order_and_separator() -> None:
    assert str(joined(_texts("a", "b", "c"))) == "a, b, c"
    assert str(joined(_texts("a"))) == "a"
    assert str(joined([])) == ""


def test_the_semicolon_join_keeps_order_and_separator() -> None:
    assert str(joined_semicolon(_texts("a", "b", "c"))) == "a; b; c"
    assert str(joined_semicolon(_texts("a"))) == "a"
    assert str(joined_semicolon([])) == ""
