"""The operand record: scope, normalized matching and the entry-point wiring."""

from __future__ import annotations

from pathlib import Path

import pytest
from typer.testing import CliRunner

from decoy import operands
from decoy.__main__ import app


def test_outside_a_scope_nothing_is_recorded() -> None:
    operands.record("F31MARKER", operands.Source.COMMAND_LINE)
    assert not operands.active()
    assert not operands.matches("F31MARKER")


def test_scope_records_and_restores() -> None:
    with operands.operand_scope():
        operands.record("F31MARKER", operands.Source.COMMAND_LINE)
        assert operands.matches("F31MARKER")
        with operands.operand_scope():
            assert not operands.matches("F31MARKER")
        assert operands.matches("F31MARKER")
    assert not operands.active()


def test_scope_restores_after_an_exception() -> None:
    with pytest.raises(RuntimeError), operands.operand_scope():
        operands.record("F31MARKER", operands.Source.PROMPT)
        raise RuntimeError("boom")
    assert not operands.active()
    with operands.operand_scope():
        assert not operands.matches("F31MARKER")


def test_matching_folds_case_and_compatibility_forms() -> None:
    with operands.operand_scope():
        operands.record("\uff2631Marker", operands.Source.COMMAND_LINE)  # fullwidth F
        assert operands.matches("f31marker")
        assert not operands.matches("f31marke")


def test_path_operand_matches_name_stem_and_resolved_path(tmp_path: Path) -> None:
    target = tmp_path / "password=F31MARKER.json"
    with operands.operand_scope():
        operands.record(target, operands.Source.COMMAND_LINE)
        assert operands.matches("password=F31MARKER.json")
        assert operands.matches("password=F31MARKER")
        assert operands.matches(str(target.resolve()))


def test_repeated_values_and_non_text_values() -> None:
    with operands.operand_scope():
        operands.record(["a1", "b2"], operands.Source.COMMAND_LINE)
        operands.record(True, operands.Source.COMMAND_LINE)
        operands.record(7, operands.Source.COMMAND_LINE)
        operands.record(None, operands.Source.COMMAND_LINE)
        operands.record("", operands.Source.COMMAND_LINE)
        assert operands.matches("b2")
        assert not operands.matches("")
        assert not operands.matches("True")


def test_back_to_back_invocations_do_not_share_a_record(tmp_path: Path) -> None:
    runner = CliRunner()
    seen: list[bool] = []

    first = runner.invoke(app, ["explain", "F31MARKERONE"])
    assert first.exit_code != 0
    assert not operands.active()
    with operands.operand_scope():
        seen.append(operands.matches("F31MARKERONE"))
    assert seen == [False]


def test_entry_point_records_command_line_operands(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: list[bool] = []
    real = operands.record

    def spy(value: object, source: operands.Source) -> None:
        real(value, source)
        captured.append(operands.active())

    monkeypatch.setattr(operands, "record", spy)
    CliRunner().invoke(app, ["explain", "F31MARKERTWO"])
    assert captured and all(captured)


def test_a_name_token_or_path_slot_withholds_an_operand_match(tmp_path: Path) -> None:
    from decoy_engine.safe_output import WITHHELD

    from decoy._safe_slots import name_slot, path_slot, token_slot

    target = tmp_path / "secretname.csv"
    with operands.operand_scope():
        operands.record("secretname", operands.Source.COMMAND_LINE)
        operands.record(target, operands.Source.COMMAND_LINE)
        assert name_slot("secretname") is WITHHELD
        assert token_slot("SecretName") is WITHHELD
        assert path_slot(target) is WITHHELD
        assert path_slot(str(target)) is WITHHELD
        assert name_slot("othername") is not WITHHELD
        assert path_slot(tmp_path / "other.csv") is not WITHHELD


def test_an_owned_word_shows_although_the_user_typed_it_too() -> None:
    from decoy_engine.safe_output import WITHHELD

    from decoy._safe_slots import name_slot

    with operands.operand_scope():
        operands.record("orders", operands.Source.COMMAND_LINE)
        assert name_slot("orders") is WITHHELD
        assert name_slot(operands.owned("orders")) is not WITHHELD


def test_outside_a_scope_the_slots_do_not_withhold() -> None:
    from decoy_engine.safe_output import WITHHELD

    from decoy._safe_slots import name_slot

    assert name_slot("orders") is not WITHHELD
