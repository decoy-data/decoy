"""X-A3 S1a: a usage error needs no engine, and a refusal in a command body reaches it too.

A fake `decoy_engine` module sits first on PYTHONPATH and raises on import. The usage boundary
then shows a fixed message through the same `emit_error` call, with code `cli.usage` and exit 2.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from decoy._safe_messages import SinkMissError, fallback_text
from decoy.ui.usage_text import TypedBadParameter
from tests.e2e.operand_echo.conftest import MARK, invoke, one_document

BREAKS = [
    "raise ImportError('simulated unavailable engine')",
    "raise OSError('native lib')",
]


def _decoy(tmp_path: Path, break_with: str, *args: str) -> subprocess.CompletedProcess[str]:
    probe = tmp_path / "probe"
    probe.mkdir(exist_ok=True)
    (probe / "decoy_engine.py").write_text(break_with + "\n", encoding="utf-8")
    env = {
        **os.environ,
        "PYTHONPATH": os.pathsep.join(filter(None, [str(probe), os.environ.get("PYTHONPATH")])),
        "DECOY_HOME": str(tmp_path / "home"),
        "DECOY_DEBUG": "0",
    }
    return subprocess.run(
        [sys.executable, "-m", "decoy", *args],
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )


@pytest.mark.parametrize("break_with", BREAKS)
def test_bad_root_option_is_a_human_usage_line_without_the_engine(
    tmp_path: Path, break_with: str
) -> None:
    result = _decoy(tmp_path, break_with, f"--{MARK}")
    assert result.returncode == 2, result.stderr
    assert "[cli.usage]" in result.stderr, result.stderr
    assert "Traceback" not in result.stderr
    assert MARK not in result.stdout + result.stderr


@pytest.mark.parametrize("break_with", BREAKS)
def test_bad_option_with_json_is_one_usage_document_without_the_engine(
    tmp_path: Path, break_with: str
) -> None:
    result = _decoy(tmp_path, break_with, "--no-update-check", "show", "--json", f"--{MARK}")
    assert result.returncode == 2, result.stderr
    document = json.loads(result.stdout)
    assert (document["status"], document["code"]) == ("error", "cli.usage"), document
    assert result.stderr == ""
    assert MARK not in result.stdout


@pytest.mark.parametrize("break_with", BREAKS)
def test_command_body_refusal_is_a_usage_document_without_the_engine(
    tmp_path: Path, break_with: str
) -> None:
    # `fmt` refuses a non-.decoy file inside its body; the text is built lazily.
    operand = tmp_path / f"{MARK}.txt"
    operand.write_text("x", encoding="utf-8")
    result = _decoy(tmp_path, break_with, "--no-update-check", "fmt", str(operand), "--json")
    assert result.returncode == 2, result.stderr
    document = json.loads(result.stdout)
    assert (document["status"], document["code"]) == ("error", "cli.usage"), document
    assert result.stderr == ""
    assert MARK not in result.stdout


def test_typed_refusal_message_is_real_with_the_engine_and_fixed_without() -> None:
    from decoy_engine.safe_output import SafeText

    good = TypedBadParameter(lambda: SafeText.const("fixed words"))
    assert good.message == "fixed words"

    def down() -> object:
        raise ImportError("engine unavailable")

    broken = TypedBadParameter(down, fallback=fallback_text("fixed fallback"))
    assert broken.message == "fixed fallback"
    # Eager text is not used as text at all: the fallback shows.
    eager = TypedBadParameter(SafeText.const("x"), fallback=fallback_text("fixed fallback"))
    assert eager.message == "fixed fallback"


def test_a_raw_string_fallback_is_refused_on_both_typed_bad_parameter_arms() -> None:
    from decoy_engine.safe_output import SafeText

    with pytest.raises(SinkMissError):
        TypedBadParameter(lambda: SafeText.const("x"), fallback="raw")
    with pytest.raises(SinkMissError):
        TypedBadParameter(SafeText.const("x"), fallback="raw")


def test_parameter_refusal_is_a_typed_bad_parameter() -> None:
    from decoy.cli.run._context import ParameterRefusal

    assert issubclass(ParameterRefusal, TypedBadParameter)
    assert ParameterRefusal(MARK, param="master_key").failed_param == "master_key"


def test_hidden_default_command_has_one_public_name_for_both_refusals(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    # `scan` runs a hidden default command (`_scan`); both envelopes must say `scan`.
    parse_time = one_document(invoke(["scan", "x.csv", "--json", f"--{MARK}"]))

    def refuse(*_a: object, **_k: object) -> None:
        from decoy_engine.safe_output import SafeText

        raise TypedBadParameter(lambda: SafeText.const("a fixed refusal"))

    monkeypatch.setattr("decoy.cli.scan.setup_output", refuse)
    body = one_document(invoke(["scan", str(tmp_path / "x.csv"), "--json"]))
    assert parse_time["command"] == body["command"] == "scan"
    assert parse_time["code"] == body["code"] == "cli.usage"
