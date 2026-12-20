"""`validate` and `run` write `messages[]` through one typed projection (`finding_entry`).

The shared fields are equal for every finding shape; only the message cap and the config-only
omissions differ. A code word equal to an operand stem still shows: the gate wrote it.
"""

from __future__ import annotations

import pytest

from decoy import operands
from decoy._display import Loc
from decoy._source_positions import Position
from decoy.cli.gate import ERROR_TEXT_CAP, GateFinding, PreRunCheckError, finding_message
from decoy.ui.output import rendered_context


def _text(words: str):
    from decoy_engine.safe_output import SafeText

    return SafeText.const(words)


def _findings() -> list[GateFinding]:
    return [
        GateFinding("config", "error", "yaml.duplicate_key", _text("a key is repeated."),
                    position=Position(line=3, column=1)),
        GateFinding("compile", "warning", "column_missing", _text("x" * (ERROR_TEXT_CAP + 40)),
                    location=Loc.of("tables", 0, "name"), hint=_text("add the column.")),
        GateFinding("preflight", "error", "source_unreadable", _text("cannot read.")),
    ]  # fmt: skip


def _run_entries(findings: list[GateFinding]) -> list[dict]:
    from decoy.cli.gate._layers import GateResult

    refusal = PreRunCheckError.from_result(GateResult(findings, frozenset(), False))
    return [rendered_context(m) for m in refusal.context_members()["messages"]]


@pytest.mark.parametrize("config_only", [False, True])
def test_run_and_validate_agree_on_every_shared_field(config_only: bool) -> None:
    findings = _findings()
    run = _run_entries(findings)
    for f, ran in zip(findings, run, strict=True):
        shown = finding_message(f, config_only=config_only)
        for field in ("severity", "code", "hint", "position"):
            assert shown.get(field) == ran.get(field), field
        assert shown["message"].startswith(ran["message"].removesuffix("..."))
        if not config_only:
            assert shown["layer"] == ran["layer"] and shown["location"] == ran["location"]
        else:
            assert "layer" not in shown
            assert ("location" in shown) is (f.location is not None)


def test_a_code_equal_to_an_operand_stem_still_shows() -> None:
    finding = _findings()[1]
    with operands.operand_scope():
        operands.record("column_missing.yaml", operands.Source.COMMAND_LINE)
        assert finding_message(finding)["code"] == "column_missing"
        assert _run_entries([_findings()[0], finding])[1]["code"] == "column_missing"
