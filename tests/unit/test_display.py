"""AC1d round 3: one display rule, and each sink applies it in its constructor.

Every sink gets a URL with a user and a password in every field a caller can fill with a key. A
caller that forgets the rule still cannot print the password.
"""

from __future__ import annotations

import pytest

from decoy._display import WITHHELD, shown, shown_list, shown_path
from decoy.cli.gate import GateFinding
from decoy.cli.preflight._result import _CheckResult, _PreflightAccumulator
from decoy.lang._codes import OPTION_REPEATED
from decoy.lang._errors import ConvertError, diagnostic

PW = "DECOY_CANARY_F31_6T1Y"
URL = f"https://user:{PW}@example.com/x.csv"


@pytest.mark.parametrize("word", ["orders", "_t", "order-items", "a1", "T" * 64])
def test_a_bare_word_shows(word: str) -> None:
    assert shown(word) == word


@pytest.mark.parametrize("text", [URL, "a b", "1abc", "", "a.b", "T" * 65, "x@y", "[0]"])
def test_anything_else_is_withheld(text: str) -> None:
    assert shown(text) == WITHHELD


def test_a_newline_cannot_ride_after_a_word() -> None:
    assert shown("orders\n") == WITHHELD


@pytest.mark.parametrize(
    ("location", "expected"),
    [
        ("tables[0].columns[*].name", "tables[0].columns[*].name"),
        (f"sources.{URL}.path", f"sources.{WITHHELD}.{WITHHELD}.csv.path"),
        (f"targets.{URL}", None),
        ("a[x].b", f"a[{WITHHELD}].b"),
        ("", ""),
    ],
)
def test_shown_path_keeps_keys_and_indexes(location: str, expected: str | None) -> None:
    out = shown_path(location)
    assert PW not in out
    if expected is not None:
        assert out == expected


def test_shown_list_checks_each_part() -> None:
    assert shown_list("bucket, key") == "bucket, key"
    assert shown_list(f"bucket, {URL}") == f"bucket, {WITHHELD}"


def test_the_check_constructor_withholds_name_location_and_code() -> None:
    check = _CheckResult(
        name=f"source.{URL}.exists",
        status="fail",
        message="m",
        location=f"sources.{URL}.path",
        code=URL,
    )
    assert PW not in repr(check.to_dict())


@pytest.mark.parametrize("method", ["add_pass", "add_warn", "add_fail"])
def test_every_accumulator_method_goes_through_the_constructor(method: str) -> None:
    acc = _PreflightAccumulator()
    getattr(acc, method)(f"target.{URL}.x", "m", f"targets.{URL}.path", URL)
    assert PW not in repr(acc.to_dicts())


def test_the_gate_finding_constructor_withholds_code_and_location() -> None:
    finding = GateFinding("config", "error", URL, "m", location=f"targets.{URL}.format")
    assert PW not in repr((finding.code, finding.location))
    assert PW not in repr(finding.plain())


def test_the_lang_diagnostic_withholds_a_quoted_word() -> None:
    d = diagnostic(OPTION_REPEATED, None, None, key=URL)
    assert PW not in d.message and WITHHELD in d.message
    assert d.code == "lang.option_repeated"


def test_the_convert_error_withholds_a_quoted_word() -> None:
    from decoy.lang._codes import UNKNOWN_CONNECTOR

    err = ConvertError(UNKNOWN_CONNECTOR, "tables[0]", connector=URL, role="source")
    assert PW not in err.message and PW not in str(err)
