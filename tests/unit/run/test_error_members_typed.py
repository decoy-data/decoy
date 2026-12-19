"""`typed()` never lets a key name grant trust: a closed field needs a closed-vocabulary value."""

from __future__ import annotations

from decoy.cli.run._error_members import typed, typed_members


def test_a_nested_kind_that_fails_the_display_rule_is_withheld() -> None:
    # Dots pass the engine identifier rule but fail the display rule (a bare word only).
    marker = "f31.marker.value"
    out = typed_members({"detail": {"kind": marker, "check": marker, "status": marker}})
    shown = {k: str(v) for k, v in out["detail"].items()}
    assert shown == {"kind": "<withheld>", "check": "<withheld>", "status": "<withheld>"}


def test_a_closed_word_in_a_closed_field_is_kept() -> None:
    assert str(typed("error", key="severity")) == "error"
    assert str(typed("capacity", key="layer")) == "capacity"


def test_a_closed_field_with_an_unknown_word_takes_the_name_rule() -> None:
    assert str(typed("not a registered word", key="code")) == "<withheld>"


def test_a_version_word_in_a_nested_user_mapping_stays_withheld() -> None:
    out = typed_members({"detail": {"x_version": "1.2.3", "registry_version": "1.2.3"}})
    assert {k: str(v) for k, v in out["detail"].items()} == {
        "x_version": "<withheld>",
        "registry_version": "<withheld>",
    }


def test_a_version_word_under_a_producer_owned_member_shows() -> None:
    out = typed_members({"reason": {"registry_version": "1.44.0", "x_version": "1.2.3"}})
    assert {k: str(v) for k, v in out["reason"].items()} == {
        "registry_version": "1.44.0",
        "x_version": "<withheld>",
    }
