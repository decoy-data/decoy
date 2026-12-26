"""AT-EXIT-1: the commands without `--json`, `--quiet` or `--verbose` are the documented ones.

`decoy explain output` lists the exceptions. The test reads that list and compares it with the
live command tree, so a new command without a flag, or a flag added to a listed command, fails.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
from tests.command_tree import PUBLIC_DEFAULT_COMMANDS, options
from typer.testing import CliRunner

from decoy.__main__ import app

ROOT = Path(__file__).resolve().parents[3]
FLAGS = ("--json", "--quiet", "--verbose")
MIN_LEAVES = 40


def _leaf_flags() -> dict[str, set[str]]:
    """Every user-facing leaf command (no hidden ones) with the flag spellings it takes."""
    found: dict[str, set[str]] = {}
    for o in options():
        cmd = o.cmd
        if not cmd.path or cmd.is_group:
            continue
        if cmd.hidden and cmd.path not in PUBLIC_DEFAULT_COMMANDS:
            continue
        name = " ".join(PUBLIC_DEFAULT_COMMANDS.get(cmd.path, cmd.path))
        found.setdefault(name, set()).update(o.spellings)
    assert len(found) >= MIN_LEAVES, sorted(found)
    return found


def _documented() -> dict[str, set[str]]:
    result = CliRunner().invoke(app, ["explain", "output", "--json"])
    assert result.exit_code == 0, result.output
    body = json.loads(result.stdout)["body"]
    listed = {
        flag: set(match.group(1).split(", "))
        for flag in FLAGS
        if (match := re.search(rf"^  No {flag}: (.+)$", body, re.MULTILINE))
    }
    return {flag: listed.get(flag, set()) for flag in FLAGS}


@pytest.mark.parametrize("flag", FLAGS)
def test_the_commands_without_a_flag_are_the_documented_exceptions(flag: str) -> None:
    lacking = {name for name, spellings in _leaf_flags().items() if flag not in spellings}
    assert lacking == _documented()[flag]


def test_the_checklist_rows_name_the_exceptions() -> None:
    text = (ROOT / "docs" / "qa" / "cli-v1-checklist.md").read_text(encoding="utf-8")
    rows = {line.split("|")[1].strip(): line for line in text.splitlines() if "| EXIT-0" in line}
    for row, flag in (("EXIT-04", "--json"), ("EXIT-05", "--quiet")):
        for name in _documented()[flag]:
            assert f"`{name}`" in rows[row], (row, name)
