"""F31 AC1h S5: a diagnostic hint is typed text, built from literals, with the same wording as before."""

from __future__ import annotations

import pytest
from decoy_engine.safe_output import SafeText, strict_checks

from decoy._safe_messages import SinkMissError
from decoy.lang import LangError, _hints, compile_text
from decoy.lang._codes import SYNTAX_UNEXPECTED
from decoy.lang._errors import Diagnostic, fail
from decoy.lang._grammar import _KEYWORDS, DISPLAY, GRAMMAR
from decoy.lang._shapes import SHAPES, _hint_for, admits

CANARY = "DECOY_CANARY_F31_5H1N"


def test_the_word_table_is_the_keyword_list() -> None:
    """Mutation: add a keyword to the grammar without a constant here."""
    assert set(_hints._words()) == set(_KEYWORDS)
    assert all(str(text) == word for word, text in _hints._words().items())


def test_every_grammar_terminal_reads_as_the_old_display_name() -> None:
    """Mutation: change one display constant."""
    for terminal, shown in DISPLAY.items():
        assert str(_hints._display(terminal)) == shown


def test_every_named_terminal_of_the_grammar_has_a_display_name() -> None:
    """Mutation: a terminal added to the grammar without a display name drops from the hint."""
    from decoy.lang._parse import _parser

    named = {t.name for t in _parser().terminals if not t.name.startswith("__")}
    assert {n for n in named if _hints._display(n) is None} <= {"COMMENT", "WS"}


def test_expected_hint_keeps_the_old_wording() -> None:
    one = _hints.expected_hint(["COMMA"], None)
    assert str(one) == "expected `,`"
    many = _hints.expected_hint(["NAME", "COMMA", "NUMBER"], None)
    assert str(many) == "expected one of: `,`, a name, a number"
    word = _hints.expected_hint(["COMMA"], "from")
    assert str(word) == (
        "expected `,`. `from` is a word of the language; for a column of that name write 'from'"
    )
    assert str(_hints.expected_hint([], "from")).startswith("`from` is a word")
    assert _hints.expected_hint([], None) is None


def test_the_shape_hint_matches_the_spellings_in_the_table() -> None:
    for strategy in ("hash", "date_shift", "fake_name"):
        names = [n for n in SHAPES if n != "text" and admits(n, strategy)]  # text is never a fix
        spelled = " or ".join(f"`{SHAPES[n].spelling}`" for n in names)
        want = f"write {spelled}" if names else "remove `as`"
        assert str(_hint_for(strategy)) == want


def test_a_suggestion_is_a_registry_strategy_name() -> None:
    assert str(_hints.did_you_mean("redact")) == "did you mean `redact`?"


@pytest.mark.plain_sink_text
def test_a_plain_hint_is_a_sink_miss_and_keeps_no_text() -> None:
    with strict_checks(), pytest.raises(SinkMissError):
        Diagnostic("lang.syntax", CANARY, hint=CANARY, text=SafeText.const("x"))  # type: ignore[arg-type]
    plain = Diagnostic("lang.syntax", "x", hint=CANARY, text=SafeText.const("x"))  # type: ignore[arg-type]
    assert CANARY not in str(plain.hint) + repr(plain)


def test_fail_takes_typed_hints_only() -> None:
    d = fail(SYNTAX_UNEXPECTED, None, _hints.remove_as_hint(), found="seed").diagnostics[0]
    assert str(d.hint) == "remove `as`"


def test_a_parse_error_hint_is_typed() -> None:
    with pytest.raises(LangError) as caught:
        compile_text("decoy 1\npipeline {")
    hint = caught.value.diagnostics[0].hint
    assert type(hint) is SafeText
    assert GRAMMAR  # the grammar the hint names


def test_the_syntax_hints_match_the_tables_the_converter_reads() -> None:
    """Mutation: edit a written form in `_lower` or `_safety` and not here."""
    from decoy.lang._lower import BLOCK_SYNTAX, COLUMN_SYNTAX, SETTING_SYNTAX

    for kind, table in (
        ("column", COLUMN_SYNTAX),
        ("block", BLOCK_SYNTAX),
        ("setting", SETTING_SYNTAX),
    ):
        for key, written in table.items():
            assert str(_hints.syntax_hint(kind, key)) == f"use {written}"
    assert set(_hints._syntax()) == {
        f"{kind}:{key}"
        for kind, table in (
            ("column", COLUMN_SYNTAX),
            ("block", BLOCK_SYNTAX),
            ("setting", SETTING_SYNTAX),
        )
        for key in table
    }


def test_the_orphan_and_connector_hints_keep_their_wording() -> None:
    assert str(_hints.fixed_hint("orphans")).startswith(
        "add `orphans preserve` (keep the unmatched"
    )
    assert str(_hints.connectors_hint(["csv", "gcs", "s3"])) == "use one of: csv, gcs, s3"
    assert str(_hints.generators_hint("sequence")) == "write `sequence(...)`"
