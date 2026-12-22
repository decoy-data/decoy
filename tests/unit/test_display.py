"""AC1d round 4: one display rule and a structured location, so no sink cuts a joined string.

A key can hold a dot or a comma, so a location is built from its segments. Each sink takes a `Loc`
and refuses a plain string; the language diagnostics check each scalar once and each list element
before the join.
"""

from __future__ import annotations

import json

import pytest
from decoy_engine.safe_output import SafeText

from decoy._display import WITHHELD, Loc, shown, shown_items, shown_namespace
from decoy.cli.gate import GateFinding
from decoy.cli.preflight._result import _CheckResult, _PreflightAccumulator
from decoy.lang._codes import OPTION_REPEATED, UNKNOWN_CONNECTOR
from decoy.lang._errors import ConvertError, diagnostic

PW = "DECOY_CANARY_F31_6T1Y"
DOTTED = f"https://user:prefix.{PW}.suffix@example.org/data"


@pytest.mark.parametrize("word", ["orders", "_t", "order-items", "a1", "T" * 64])
def test_a_bare_word_shows(word: str) -> None:
    assert shown(word) == word


@pytest.mark.parametrize("text", [DOTTED, "a b", "1abc", "", "a.b", "T" * 65, "x@y", "[0]", "a\n"])
def test_anything_else_is_withheld(text: str) -> None:
    assert shown(text) == WITHHELD


def test_loc_of_checks_each_segment_once() -> None:
    loc = Loc.of("sources", DOTTED, "path")
    assert str(loc) == f"sources.{WITHHELD}.path"
    assert PW not in repr((str(loc), loc.lookup_text is None))
    assert loc.raw == ("sources", DOTTED, "path")


def test_loc_of_keeps_an_int_as_an_index() -> None:
    loc = Loc.of("tables", 0, "columns", 2, "name")
    assert str(loc) == "tables[0].columns[2].name"
    assert loc.lookup_text == "tables[0].columns[2].name"


def test_a_key_with_a_dot_is_one_segment() -> None:
    assert str(Loc.of("targets", "a.b", "path")) == f"targets.{WITHHELD}.path"


def test_parse_splits_by_the_declared_names() -> None:
    config = {"sources": {DOTTED: {"path": "x"}}, "tables": [{"name": "orders"}]}
    loc = Loc.parse(f"sources.{DOTTED}.path", config)
    assert loc is not None and str(loc) == f"sources.{WITHHELD}.path"
    assert PW not in str(loc)
    again = Loc.parse("tables[0].columns[*].name", config)
    assert again is not None and str(again) == "tables[0].columns[*].name"


def test_parse_ends_the_path_at_an_undeclared_word_that_is_not_bare() -> None:
    loc = Loc.parse(f"sources.{DOTTED}.path", {})
    assert loc is not None and PW not in str(loc)
    assert Loc.parse(None, {}) is None and Loc.parse("", {}) is None


def test_shown_items_checks_each_element() -> None:
    assert shown_items(["bucket", "key"]) == "bucket, key"
    assert shown_items(["bucket", DOTTED]) == f"bucket, {WITHHELD}"


def test_the_check_constructor_refuses_a_plain_location() -> None:
    with pytest.raises(TypeError):
        _CheckResult(
            name="n", status="fail", message=SafeText.const("m"), location="sources.x.path"
        )  # type: ignore[arg-type]


@pytest.mark.parametrize("method", ["add_pass", "add_warn", "add_fail"])
def test_every_accumulator_method_refuses_a_plain_location(method: str) -> None:
    acc = _PreflightAccumulator()
    with pytest.raises(TypeError):
        getattr(acc, method)("n", SafeText.const("m"), "targets.x.path")
    getattr(acc, method)(
        Loc.of("target", DOTTED, "x"), SafeText.const("m"), Loc.of("targets", DOTTED, "path")
    )
    assert PW not in json.dumps(acc.to_dicts())


def test_the_gate_finding_refuses_a_plain_location() -> None:
    with pytest.raises(TypeError):
        GateFinding("config", "error", "c", SafeText.const("m"), location="targets.x")  # type: ignore[arg-type]


def test_the_gate_finding_never_prints_its_lookup_path() -> None:
    finding = GateFinding(
        "config", "error", "c", SafeText.const("m"), location=Loc.of("targets", DOTTED, "format")
    )
    assert finding.lookup_text == f"targets.{DOTTED}.format"
    for shape in (repr(finding), str(finding.location), finding.text):
        assert PW not in shape


def test_a_scalar_slot_is_never_split() -> None:
    d = diagnostic(UNKNOWN_CONNECTOR, None, None, connector="violet, amber", role="source")
    assert "violet" not in d.message and "amber" not in d.message
    assert WITHHELD in d.message


def test_a_list_slot_checks_each_element() -> None:
    d = diagnostic(OPTION_REPEATED, None, None, key=DOTTED)
    assert PW not in d.message and d.code == "lang.option_repeated"


def test_the_convert_error_text_and_diagnostic_show_the_checked_path() -> None:
    from decoy.lang._codes import CONVERT_NAMESPACE

    err = ConvertError(CONVERT_NAMESPACE, Loc.of("namespaces", DOTTED))
    assert PW not in str(err) and PW not in err.diagnostic.message
    assert shown_namespace(DOTTED) in err.diagnostic.message
    assert err.diagnostic.code == "lang.not_convertible"


# -- F31 combined slice, Codex round 1 ------------------------------------------------------

BEARER = "Bearer abcdef.abcdefghijklmnop"
TOKEN_KEY = "abcdef.abcdefghijklmnop"


def test_name_slot_withholds_a_word_the_location_rule_withholds() -> None:
    """Finding 4: one rule for slots and locations. Mutation: drop the `shown` check."""
    from decoy_engine.safe_output import SafeText

    from decoy._safe_slots import name_slot

    for text in (BEARER, TOKEN_KEY, "a b"):
        slot = name_slot(text)
        rendered = str(SafeText.literal_template("n={n}", names={"n": slot}))
        assert "abcdef" not in rendered and "<withheld>" in rendered
    ok = str(SafeText.literal_template("n={n}", names={"n": name_slot("customers")}))
    assert ok == "n=customers"


def test_name_slot_does_not_raise_under_the_strict_switch() -> None:
    from decoy_engine.safe_output import strict_checks

    from decoy._safe_slots import name_slot

    with strict_checks():
        name_slot(BEARER)


@pytest.mark.parametrize("key", [TOKEN_KEY, f".{TOKEN_KEY}", f"[0]{TOKEN_KEY}"])
def test_parse_consumes_a_declared_key_whole_before_its_punctuation(key: str) -> None:
    """Finding 3 (b). Mutation: skip a leading `.` or `[n]` before the declared-name match."""
    config = {"sources": {key: {"type": "x"}}}
    loc = Loc.parse(f"sources.{key}.type", config)
    assert loc is not None and str(loc) == f"sources.{WITHHELD}.type"
    assert "abcdef" not in str(loc)
    assert loc.raw == ("sources", key, "type")


def test_one_tokenizer_serves_parse_and_the_config_place_walk() -> None:
    """Finding 7: `config_place` builds its `Loc` through `Loc.tokenize`, not a copy of it."""
    import inspect

    from decoy.cli.gate import _place

    assert "Loc.tokenize" in inspect.getsource(_place)
    assert not hasattr(_place, "_loc")


def test_shown_namespace_is_a_fingerprint_of_the_full_text() -> None:
    import hashlib

    from decoy._display import shown_namespace

    for text in ("kind/person_first_name/default/10000/default", "9f2c" * 16, "https://u:pw@h/x"):
        out = shown_namespace(text)
        assert out == "ns#" + hashlib.sha256(text.encode()).hexdigest()[:8]
        assert text not in out
        assert out == shown_namespace(text)
    assert shown_namespace("a") != shown_namespace("ab")


NS_KEY = "abcdef0123456789abcdef0123456789abcdef0123456789abcdef0123456789"


def test_a_namespace_key_shows_as_its_label_and_still_looks_up_by_its_text() -> None:
    label = shown_namespace(NS_KEY)
    loc = Loc.of("namespaces", NS_KEY, "declared_by")
    assert str(loc) == f"namespaces.{label}.declared_by"
    assert NS_KEY not in str(loc) and label.startswith("ns#")
    assert loc.lookup_text == f"namespaces.{NS_KEY}.declared_by"


def test_parse_shows_a_declared_namespace_key_as_its_label() -> None:
    config = {"namespaces": {NS_KEY: {"declared_by": 5}}}
    loc = Loc.parse(f"namespaces.{NS_KEY}.declared_by", config)
    assert loc is not None and NS_KEY not in str(loc)
    assert str(loc) == f"namespaces.{shown_namespace(NS_KEY)}.declared_by"
    assert loc.raw[1] == NS_KEY


def test_only_the_key_right_under_top_level_namespaces_is_a_namespace() -> None:
    assert str(Loc.of("sources", "namespaces", "path")) == "sources.namespaces.path"
    assert str(Loc.of("sources", "namespaces", "orders")) == "sources.namespaces.orders"
    assert str(Loc.of("namespaces")) == "namespaces"


def test_a_list_wildcard_stays_a_wildcard() -> None:
    loc = Loc.parse("tables[0].columns[*].name", {"tables": [{"columns": [{"name": "a"}]}]})
    assert loc is not None and str(loc) == "tables[0].columns[*].name"


def test_two_keys_that_fit_end_the_path_at_the_namespaces_root() -> None:
    config = {"namespaces": {"a": {}, "a.b": {}}}
    loc = Loc.parse("namespaces.a.b.declared_by", config)
    assert loc is not None and str(loc) == "namespaces"


def test_the_root_is_read_from_the_config_root_not_from_any_depth() -> None:
    config = {"namespaces": {"namespaces.tenant": {"declared_by": 5}}}
    loc = Loc.parse("namespaces.namespaces.tenant.declared_by", config)
    assert loc is not None
    assert str(loc) == f"namespaces.{shown_namespace('namespaces.tenant')}.declared_by"


def test_an_integer_key_under_a_mapping_is_a_key_not_an_index() -> None:
    loc = Loc.parse("sources[123456789].path", {"sources": {123456789: {"path": "x"}}})
    assert loc is not None and str(loc) == f"sources.{WITHHELD}.path"
    assert "123456789" not in str(loc)


def test_an_integer_namespace_key_shows_as_its_label() -> None:
    loc = Loc.parse("namespaces[123456789].declared_by", {"namespaces": {123456789: {}}})
    assert loc is not None and "123456789" not in str(loc)
    assert str(loc) == f"namespaces.{shown_namespace('123456789')}.declared_by"


def test_a_star_text_key_under_namespaces_is_a_namespace() -> None:
    assert str(Loc.of("namespaces", "*")) == f"namespaces.{shown_namespace('*')}"


def test_locate_text_of_a_parsed_key_still_names_the_key() -> None:
    loc = Loc.parse("sources.a.path", {"sources": {"a": {"path": "x"}}})
    assert loc is not None and loc.lookup_text == "sources.a.path"


def test_a_dotted_star_is_the_wildcard_unless_the_mapping_holds_that_key() -> None:
    loc = Loc.parse("tables.*.columns.*.name", {"tables": [{"columns": [{"name": "a"}]}]})
    assert loc is not None and str(loc) == "tables[*].columns[*].name"
    keyed = Loc.parse("sources.*.path", {"sources": {"*": {"path": "x"}}})
    assert keyed is not None and str(keyed) == f"sources.{WITHHELD}.path"
