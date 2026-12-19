"""`emit_error`: the one place a command prints a failure, in every output mode."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from decoy_engine.safe_output import SafeText

from decoy.ui.output import emit_error, setup_output

SCHEMA = json.loads(
    (
        Path(__file__).resolve().parents[2] / "docs" / "schemas" / "decoy-error-v1.schema.json"
    ).read_text(encoding="utf-8")
)


def _t(text: str) -> SafeText:
    return SafeText.const(text)


def _state(mode: str):
    return setup_output(mode == "json", mode == "quiet", False)


@pytest.mark.parametrize("mode", ["default", "quiet"])
def test_human_error_goes_to_stderr_in_every_non_json_mode(capsys, mode: str) -> None:
    emit_error(_state(mode), "fit", _t("could not read the source."), hint=_t("check the path."))

    out, err = capsys.readouterr()
    assert out == ""
    assert err.splitlines() == ["error: could not read the source.", "  hint: check the path."]


def test_human_error_keeps_brackets_literal(capsys) -> None:
    emit_error(_state("default"), "fit", _t("install 'decoy-engine[vault]' first"))

    assert "decoy-engine[vault]" in capsys.readouterr().err


def test_human_error_shows_the_code_before_the_message(capsys) -> None:
    emit_error(_state("default"), "subset", _t("bad config."), code="subset_cli_usage")

    assert capsys.readouterr().err.splitlines() == ["error: [subset_cli_usage] bad config."]


def test_json_error_is_one_stdout_object_and_nothing_on_stderr(capsys) -> None:
    emit_error(
        _state("json"),
        "fit",
        _t("bad input"),
        code="dp_epsilon_invalid",
        hint=_t("use a positive epsilon."),
        context={"source": "a.csv"},
    )

    out, err = capsys.readouterr()
    assert err == ""
    assert len(out.splitlines()) == 1
    assert json.loads(out) == {
        "command": "fit",
        "status": "error",
        "error": "bad input",
        "code": "dp_epsilon_invalid",
        "hint": "use a positive epsilon.",
        "source": "a.csv",
    }


def test_json_error_omits_absent_members(capsys) -> None:
    emit_error(_state("json"), "list", _t("unknown kind"))

    assert json.loads(capsys.readouterr().out) == {
        "command": "list",
        "status": "error",
        "error": "unknown kind",
    }


def test_json_error_validates_against_the_schema(capsys) -> None:
    jsonschema = pytest.importorskip("jsonschema")
    emit_error(_state("json"), "run", _t("boom"), code="a.b_c", context={"outputs": [{"n": 1}]})

    jsonschema.validate(json.loads(capsys.readouterr().out), SCHEMA)


@pytest.mark.parametrize("key", ["command", "status", "error", "code", "hint"])
def test_context_may_not_shadow_a_fixed_member(capsys, key: str) -> None:
    with pytest.raises(ValueError):
        emit_error(_state("json"), "fit", _t("x"), context={key: "y"})

    assert capsys.readouterr() == ("", "")


@pytest.mark.parametrize("bad", ["Bad Code", "ok\n", "", "1abc", "a-b", "A"])
def test_code_must_match_the_schema_pattern(capsys, bad: str) -> None:
    with pytest.raises(ValueError):
        emit_error(_state("json"), "fit", _t("x"), code=bad)

    assert capsys.readouterr() == ("", "")


def test_a_bad_code_is_refused_in_human_mode_too(capsys) -> None:
    with pytest.raises(ValueError):
        emit_error(_state("default"), "fit", _t("x"), code="Bad Code")

    assert capsys.readouterr() == ("", "")


def test_schema_code_pattern_is_the_emitter_rule() -> None:
    assert SCHEMA["properties"]["code"]["pattern"] == "^[a-z][a-z0-9_.]*$"


@pytest.mark.parametrize("mode", ["json", "default", "quiet"])
@pytest.mark.plain_sink_text
def test_a_plain_message_and_hint_are_withheld_in_every_mode(capsys, mode: str) -> None:
    emit_error(_state(mode), "fit", "DECOY_CANARY_MSG", code="a.b", hint="DECOY_CANARY_HINT")  # type: ignore[arg-type]
    out, err = capsys.readouterr()
    assert "DECOY_CANARY" not in out + err
    assert "Operation failed." in out + err


@pytest.mark.parametrize("mode", ["json", "default"])
def test_an_omitted_hint_adds_no_member_for_safe_text(capsys, mode: str) -> None:
    emit_error(_state(mode), "fit", SafeText.const("words."))
    out, err = capsys.readouterr()
    assert "hint" not in out + err


def test_json_error_context_never_carries_an_untyped_credential_url(capsys) -> None:
    """A plain-str member goes through the display rule; the password never reaches stdout."""
    emit_error(
        _state("json"),
        "fit",
        _t("bad input"),
        context={
            "source": "https://u:F31PASSWORD@example.invalid/x",
            "nested": {"urls": ["https://u:F31PASSWORD@example.invalid/y"]},
            "count": 3,
        },
    )

    out = capsys.readouterr().out
    assert "F31PASSWORD" not in out
    assert json.loads(out)["count"] == 3


def test_json_error_context_renders_typed_text(capsys) -> None:
    emit_error(_state("json"), "fit", _t("bad input"), context={"why": _t("fixed words")})

    assert json.loads(capsys.readouterr().out)["why"] == "fixed words"


def test_json_error_context_keeps_colliding_keys_apart_at_every_depth(capsys) -> None:
    """Two keys that display alike both survive, top level and nested, and no password does."""
    emit_error(
        _state("json"),
        "fit",
        _t("bad input"),
        context={
            "https://a:F31PASSWORD@h/x": 1,
            "https://b:F31PASSWORD@h/y": 2,
            "nested": {"https://a:F31PASSWORD@h/x": 3, "https://b:F31PASSWORD@h/y": 4},
        },
    )

    out = capsys.readouterr().out
    assert "F31PASSWORD" not in out
    doc = json.loads(out)
    assert (doc["https://h"], doc["https://h (2)"]) == (1, 2)
    assert doc["nested"] == {"https://h": 3, "https://h (2)": 4}


def test_a_displayed_key_may_not_shadow_a_fixed_member(capsys) -> None:
    with pytest.raises(ValueError, match="fixed members"):
        emit_error(_state("json"), "fit", _t("bad input"), context={"error": "x"})
