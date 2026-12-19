"""R9: the human and JSON reports print typed text exactly as plain text printed, switch on or off.

`validate`, `validate config` and `validate preflight` used to rebuild each record with a plain
message (`plain()`). They now read `.text` and `.hint_text` of the checked record, so the typed
text reaches the sink and the bytes stay as they were.
"""

from __future__ import annotations

import json

import pytest
from decoy_engine.safe_output import SafeText

from decoy._safe_messages import STRICT_PLAIN_TEXT
from decoy.cli.gate._layers import GateFinding
from decoy.cli.preflight._render import _emit_preflight_result
from decoy.cli.preflight._result import _PreflightAccumulator
from decoy.cli.validate import _emit_gate, _emit_result
from decoy.ui.output import setup_output


@pytest.fixture(params=["switch_on", "switch_off"])
def switch(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> str:
    if request.param == "switch_off":
        monkeypatch.delenv(STRICT_PLAIN_TEXT)
    return request.param


def _findings() -> list[GateFinding]:
    return [
        GateFinding(
            "config", "error", "c.bad", SafeText.const("bad field"), hint=SafeText.const("fix it")
        ),
        GateFinding("compile", "warning", "c.warn", SafeText.const("careful")),
    ]


def test_r9_preflight_human_prints_warn_and_fail_lines(switch: str, capsys) -> None:
    acc = _PreflightAccumulator()
    acc.add_warn("w", SafeText.const("slow disk"))
    acc.add_fail("f", SafeText.const("no space"))
    _emit_preflight_result(setup_output(False, False, False), acc, "cfg.yaml", False)
    err = capsys.readouterr().err.splitlines()
    assert err[:2] == ["warning: slow disk", "fail: no space"]


def test_r9_preflight_json_carries_the_plain_message(switch: str, capsys) -> None:
    acc = _PreflightAccumulator()
    acc.add_fail("f", SafeText.const("no space"))
    _emit_preflight_result(setup_output(True, False, False), acc, "cfg.yaml", False)
    checks = json.loads(capsys.readouterr().out)["checks"]
    assert checks == [{"name": "f", "status": "fail", "message": "no space"}]


def test_r9_validate_human_prints_each_finding_and_the_hint(switch: str, capsys) -> None:
    _emit_gate(
        setup_output(False, False, False),
        _findings(),
        "cfg.yaml",
        False,
        ran_layers={"config", "compile"},
        checks_run=(),
    )
    err = capsys.readouterr().err
    assert "fail: bad field" in err and "hint: fix it" in err
    assert "warning: careful" in err


def test_r9_validate_json_has_the_message_and_hint_as_strings(switch: str, capsys) -> None:
    _emit_gate(
        setup_output(True, False, False),
        _findings(),
        "cfg.yaml",
        False,
        ran_layers={"config", "compile"},
        checks_run=(),
    )
    first = json.loads(capsys.readouterr().out)["messages"][0]
    assert (first["message"], first["hint"]) == ("bad field", "fix it")


def test_r9_validate_config_human_and_json(switch: str, capsys) -> None:
    findings = [_findings()[0]]
    _emit_result(setup_output(False, False, False), findings, "cfg.yaml", (), False)
    err = capsys.readouterr().err
    assert "Invalid config: c.bad: bad field" in err and "hint: fix it" in err
    _emit_result(setup_output(True, False, False), findings, "cfg.yaml", (), False)
    doc = json.loads(capsys.readouterr().out)
    assert doc["messages"][0]["message"] == "bad field"
