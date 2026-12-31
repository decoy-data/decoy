"""What the help of `decoy run --result` promises about the file."""

from __future__ import annotations

from typing import Any

import typer

from decoy.__main__ import app


def test_the_result_help_says_when_no_file_stands() -> None:
    group: Any = typer.main.get_command(app)
    [option] = [p for p in group.commands["run"].params if "--result" in getattr(p, "opts", [])]
    text = " ".join(str(option.help).split())
    assert "runs out of memory may leave no file" in text
    assert "refused before it starts replaces only an empty file or an earlier result" in text
    assert "With --sample, an existing file is replaced only if it is an earlier result." in text
