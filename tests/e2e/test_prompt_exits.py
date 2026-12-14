"""AT-XA2b, AT-XA2c: Ctrl-C and end of input at a real prompt, through the real app."""

from __future__ import annotations

import pytest
import typer
from typer.testing import CliRunner

from decoy.__main__ import app

runner = CliRunner()
_ARGV = ["--no-update-check", "init", "--preset", "minimal", "--yaml", "-o", "p.yaml"]


@pytest.fixture(autouse=True)
def _debug_cleared(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("DECOY_DEBUG", raising=False)


def test_end_of_input_at_a_prompt_exits_1_with_the_no_input_message(tmp_path, monkeypatch) -> None:
    monkeypatch.chdir(tmp_path)
    result = runner.invoke(app, _ARGV, input="")
    assert result.exit_code == 1
    assert "error: no input at the prompt; pass the value as a flag or run in a terminal" in (
        result.output
    )
    assert "Aborted" not in result.output
    assert "Traceback" not in result.output


def test_ctrl_c_at_a_prompt_exits_130(tmp_path, monkeypatch) -> None:
    monkeypatch.chdir(tmp_path)

    def ctrl_c(*_a: object, **_k: object) -> str:
        # What Click's prompt does when the terminal raises KeyboardInterrupt.
        try:
            raise KeyboardInterrupt
        except KeyboardInterrupt:
            raise typer.Abort() from None

    monkeypatch.setattr("decoy.cli.init.typer.prompt", ctrl_c)
    result = runner.invoke(app, _ARGV)
    assert result.exit_code == 130
    assert "internal error" not in result.output
