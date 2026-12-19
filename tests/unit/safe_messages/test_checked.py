"""AC1a C1 to C5: the one check every text sink calls (`decoy._safe_messages`)."""

from __future__ import annotations

import logging

import pytest
from decoy_engine.safe_output import WITHHELD, SafeText, strict_checks

from decoy import _safe_messages
from decoy._config_file import ConfigFileError
from decoy._safe_messages import (
    SinkMissError,
    checked,
    checked_for_sink,
    label_of,
    legacy_text,
    render,
)

CANARY = "DECOY_CANARY_F31_7Q4Z"
SITE = "test.site"
FIXED = "Operation failed."


class _Str(str):
    """A str subclass: it must not pass as exact plain text."""


@pytest.fixture(autouse=True)
def _fresh_warnings() -> None:
    _safe_messages._warned.clear()


def test_c1_an_exact_safe_text_comes_back_as_the_same_object() -> None:
    text = SafeText.const("fixed text")
    assert checked(text, site=SITE) is text
    assert checked_for_sink(text, site=SITE) is text


MISSES = [WITHHELD, None, 7, _Str("x"), CANARY]


@pytest.mark.parametrize("value", MISSES)
def test_c2_strict_raises_with_the_site_and_never_the_value(value: object) -> None:
    with strict_checks(), pytest.raises(SinkMissError) as caught:
        checked(value, site=SITE)
    assert caught.value.site == SITE
    assert isinstance(caught.value, TypeError)
    assert CANARY not in str(caught.value)


@pytest.mark.parametrize("value", [WITHHELD, None, 7])
def test_c2_sink_check_also_raises_for_a_miss(value: object) -> None:
    with strict_checks(), pytest.raises(SinkMissError):
        checked_for_sink(value, site=SITE)


@pytest.mark.plain_sink_text
@pytest.mark.parametrize("value", MISSES)
def test_c2_production_returns_the_fixed_text_and_hides_the_value(
    value: object, caplog: pytest.LogCaptureFixture, capsys: pytest.CaptureFixture[str]
) -> None:
    caplog.set_level(logging.DEBUG)
    out = checked(value, site=SITE)
    assert str(out) == FIXED
    assert CANARY not in caplog.text
    streams = capsys.readouterr()
    assert CANARY not in streams.out + streams.err


@pytest.mark.plain_sink_text
def test_c2_production_labels_the_exception_when_one_is_given() -> None:
    assert str(checked(CANARY, site=SITE, exc=ValueError(CANARY))) == "ValueError"


@pytest.mark.plain_sink_text
def test_c2_production_logs_once_per_site_and_exception_type(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)
    checked(CANARY, site=SITE)
    checked(WITHHELD, site=SITE)
    assert len(caplog.records) == 1
    assert caplog.records[0].getMessage().count(SITE) == 1
    checked(CANARY, site="other.site")
    checked(CANARY, site=SITE, exc=KeyError(CANARY))
    assert len(caplog.records) == 3
    assert CANARY not in caplog.text


def test_c3_the_switch_makes_a_plain_str_a_sink_miss_and_a_marker_is_one_too() -> None:
    marked = legacy_text("plain text")
    with strict_checks(), pytest.raises(SinkMissError):
        checked_for_sink(marked, site=SITE)
    with pytest.raises(SinkMissError) as caught:
        checked_for_sink("plain text", site=SITE)
    assert caught.value.site == SITE


@pytest.mark.plain_sink_text
def test_c3_production_withholds_an_exact_plain_str_at_the_sink() -> None:
    assert str(checked_for_sink(CANARY, site=SITE)) == FIXED
    assert str(checked_for_sink(legacy_text(CANARY), site=SITE)) == FIXED


def test_c3_a_str_subclass_is_not_a_plain_str() -> None:
    assert str(checked_for_sink(_Str(CANARY), site=SITE)) == FIXED


def test_c4_label_of_names_a_decoy_class_and_a_closed_builtin() -> None:
    assert str(label_of(ConfigFileError("x", "y"))) == "ConfigFileError"
    assert str(label_of(ValueError(CANARY))) == "ValueError"


def test_c4_a_class_outside_the_closed_set_reads_exception() -> None:
    class Outside(Exception):
        pass

    Outside.__module__ = "thirdparty.module"
    assert str(label_of(Outside(CANARY))) == "Exception"


@pytest.mark.plain_sink_text
def test_c5_a_failing_label_gives_the_fixed_text(monkeypatch: pytest.MonkeyPatch) -> None:
    def broken(exc: BaseException) -> SafeText:
        raise RuntimeError(CANARY)

    monkeypatch.setattr(_safe_messages, "label_of", broken)
    assert str(checked(CANARY, site=SITE, exc=ValueError("x"))) == FIXED


def test_render_is_the_plain_text() -> None:
    assert render(SafeText.const("shown")) == "shown"


def test_built_or_none_covers_a_value_error_from_an_engine_dependency() -> None:
    """Mutation: narrow `_TEXT_FAILURES` back to ImportError, OSError and SyntaxError."""
    from decoy._safe_messages import built_or_none

    def boom() -> object:
        raise ValueError("a dependency failed while it loaded")

    assert built_or_none(boom) is None
