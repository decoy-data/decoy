"""The final field check of `emit_error`: keys from `error_context`, typed leaves, owned words."""

from __future__ import annotations

import json

import pytest

from decoy import operands
from decoy._safe_messages import SinkMissError, token_text
from decoy.ui.output import (
    ErrorContext,
    OutputMode,
    emit_error,
    error_context,
    owned_context,
    setup_output,
    verified_result,
)

MARKER = "password=F31MARKER"


def _text(words: str):
    from decoy_engine.safe_output import SafeText

    return SafeText.const(words)


def _emit(capsys, context, **extra):
    state = setup_output(json_=True, quiet=False, verbose=False)
    emit_error(state, "x", _text("failed."), context=context, **extra)
    return json.loads(capsys.readouterr().out)


def test_an_error_context_is_built_only_by_its_function() -> None:
    with pytest.raises(TypeError):
        ErrorContext({"a": 1})
    assert dict(error_context(a=1)) == {"a": 1}


def test_typed_leaves_and_numbers_pass(capsys) -> None:
    body = _emit(capsys, error_context(kind=token_text("usage"), n=3, ok=True, gone=None))
    assert (body["kind"], body["n"], body["ok"], body["gone"]) == ("usage", 3, True, None)


def test_a_plain_string_leaf_is_a_sink_miss_under_strict_checks(capsys) -> None:
    with pytest.raises(SinkMissError):
        _emit(capsys, error_context(config=MARKER))


@pytest.mark.plain_sink_text
def test_a_plain_string_leaf_is_withheld_in_production(capsys) -> None:
    body = _emit(capsys, error_context(config=MARKER))
    assert body["config"] == "<withheld>"
    assert "F31MARKER" not in json.dumps(body)


def test_a_plain_dict_has_no_key_provenance(capsys) -> None:
    with pytest.raises(SinkMissError):
        _emit(capsys, {MARKER: 1})  # type: ignore[arg-type]


@pytest.mark.plain_sink_text
def test_a_plain_dict_entry_is_left_out_in_production(capsys) -> None:
    body = _emit(capsys, {MARKER: 1})  # type: ignore[arg-type]
    assert "F31MARKER" not in json.dumps(body) and set(body) == {"command", "status", "error"}


def test_a_nested_plain_dict_is_a_miss(capsys) -> None:
    with pytest.raises(SinkMissError):
        _emit(capsys, error_context(inner={"k": 1}))


def test_a_nested_error_context_and_a_list_pass(capsys) -> None:
    body = _emit(capsys, error_context(inner=error_context(n=1), items=[token_text("a")]))
    assert body["inner"] == {"n": 1} and body["items"] == ["a"]


def test_a_source_owned_word_shows_and_the_same_typed_word_does_not(capsys) -> None:
    with operands.operand_scope():
        operands.record("scan", operands.Source.COMMAND_LINE)
        body = _emit(capsys, error_context(topic=operands.owned("scan")))
    assert body["topic"] == "scan"
    with pytest.raises(TypeError):
        operands.Owned("scan")


def test_fixed_members_cannot_be_shadowed(capsys) -> None:
    with pytest.raises(ValueError):
        _emit(capsys, error_context(code=1))


def test_verified_result_is_the_only_result_argument(capsys) -> None:
    state = setup_output(json_=True, quiet=False, verbose=False)
    with pytest.raises(TypeError):
        emit_error(state, "x", _text("failed."), result={"result": {}})  # type: ignore[arg-type]
    members = verified_result({"file": "ok.csv"}, {"status": "failed"})
    emit_error(state, "x", _text("failed."), result=members)
    body = json.loads(capsys.readouterr().out)
    assert body["result"] == {"file": "ok.csv"} and body["result_status"] == {"status": "failed"}


def test_a_schema_status_word_equal_to_an_operand_is_kept(capsys) -> None:
    # The result builder omits operand fields at their producer; the writer never rewrites a
    # status word because a file the user named has the same stem (`--result written.json`).
    state = setup_output(json_=True, quiet=False, verbose=False)
    with operands.operand_scope():
        operands.record("written.json", operands.Source.COMMAND_LINE)
        members = verified_result({"status": "failed"}, {"file": "written", "document": "built"})
        emit_error(state, "x", _text("failed."), result=members)
    body = json.loads(capsys.readouterr().out)
    assert body["result_status"] == {"file": "written", "document": "built"}


def test_owned_context_takes_owned_keys_only() -> None:
    with pytest.raises(TypeError):
        owned_context({"rows": 1})  # type: ignore[dict-item]
    assert owned_context({operands.owned("rows"): 1}) == {"rows": 1}


def test_human_mode_checks_the_context_too(capsys) -> None:
    state = setup_output(json_=False, quiet=False, verbose=False)
    assert state.mode is OutputMode.default
    with pytest.raises(SinkMissError):
        emit_error(state, "x", _text("failed."), context=error_context(config=MARKER))
