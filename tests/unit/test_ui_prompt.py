"""The prompt adapter records an answer before the check and never echoes a rejected one."""

from __future__ import annotations

import pytest
import typer
from typer.testing import CliRunner

from decoy import operands
from decoy._safe_messages import fallback_text
from decoy.ui import prompt
from decoy.ui.usage_text import TypedBadParameter

runner = CliRunner()


def test_the_raw_answer_is_recorded_before_the_check_runs() -> None:
    seen: list[bool] = []

    def check(value: str) -> str:
        seen.append(operands.matches(value))
        return value

    app = typer.Typer()

    @app.command()
    def go() -> None:
        with operands.operand_scope():
            prompt.ask("Name", check=check)

    result = runner.invoke(app, input="F31Marker\n")
    assert result.exit_code == 0, result.output
    assert seen == [True]


def _typed(message: str) -> TypedBadParameter:
    return TypedBadParameter(None, fallback=fallback_text("a value is not usable."))


@pytest.mark.parametrize("make", [typer.BadParameter, _typed], ids=["typer", "typed"])
def test_a_rejected_answer_prints_fixed_words_and_asks_again(make) -> None:
    def check(value: str) -> str:
        if value == "bad-F31MARKER":
            raise make(f"{value} is wrong")
        return value

    app = typer.Typer()

    @app.command()
    def go() -> None:
        typer.echo(f"got={prompt.ask('Name', check=check)}")

    result = runner.invoke(app, input="bad-F31MARKER\ngood\n")
    assert result.exit_code == 0
    assert "got=good" in result.stdout
    assert prompt.RETRY_LINE in result.output
    assert "is wrong" not in result.output


@pytest.mark.parametrize("answer", ["x"])
def test_no_check_returns_the_text(answer: str) -> None:
    app = typer.Typer()

    @app.command()
    def go() -> None:
        typer.echo(f"got={prompt.ask('Name')}")

    assert "got=x" in runner.invoke(app, input=f"{answer}\n").stdout
