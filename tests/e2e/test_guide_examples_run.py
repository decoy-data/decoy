"""Each `decoy run` a language guide shows works on that page's program, as written.

Compiling a guide program proves the syntax only. The engine can still refuse a run, for example a
`faker` rule with no mask secret, so each published command runs here against the program above it
with synthetic input. The mask secret is unset unless the command's own block sets it.
"""

from __future__ import annotations

import re
import shlex
import uuid
from pathlib import Path

import pytest
from typer.testing import CliRunner

from decoy.__main__ import app
from decoy.lang import compile_text

_GUIDES = Path(__file__).resolve().parents[2] / "docs" / "guides" / "decoy-language"
_WORD = re.compile(r"[A-Za-z_]\w*")
# Words are one space apart; two spaces start the cheat sheet's description of the command.
_RUN = re.compile(r"^decoy run \S+(?: \S+)*", re.MULTILINE)
_SECRET_VARS = ("DECOY_MASK_SECRET", "DECOY_TEST_MASK_SECRET")


def _fences(text: str) -> list[tuple[str, str]]:
    """Every fenced block as (info string, body), read in order so an opening and a closing fence
    are never mixed up."""
    blocks: list[tuple[str, str]] = []
    info: str | None = None
    body: list[str] = []
    for line in text.splitlines():
        if line.startswith("```"):
            if info is None:
                info, body = line[3:].strip(), []
            else:
                blocks.append((info, "\n".join(body) + "\n"))
                info = None
        elif info is not None:
            body.append(line)
    return blocks


def _cases() -> list[tuple[str, str, str, bool]]:
    """(page, program, argument text after `decoy`, whether the block exports a secret).

    A command runs the nearest `decoy` program above it on the page that names no secret itself."""
    cases = []
    for page in sorted(_GUIDES.glob("*.md")):
        program = None
        for info, body in _fences(page.read_text(encoding="utf-8")):
            if info == "decoy" and "secret ref(" not in body:
                program = body
            elif info == "" and program is not None:
                exports = "export DECOY_MASK_SECRET=" in body
                for found in _RUN.finditer(body):
                    cases.append((page.name, program, found.group(0)[len("decoy ") :], exports))
    return cases


_CASES = _cases()


def _input_columns(config: dict) -> list[str]:
    """The columns the source file needs: the table's rules, minus derived ones, plus the names its
    shaping steps read."""
    table = config["tables"][0]
    derived = {t["column"] for t in table.get("transforms", []) if t["op"] == "derive"}
    names = {c["name"] for c in table["columns"]} - derived
    for step in table.get("transforms", []):
        names |= set(step.get("columns", [])) | set(step.get("by", []))
        names |= set(_WORD.findall(step.get("expression", "")))
    return sorted(n for n in names if n not in {"and", "or", "not", "TEST"})


def test_the_guides_show_run_commands() -> None:
    assert {c[0] for c in _CASES} >= {"README.md", "01-first-pipeline.md", "cheat-sheet.md"}


@pytest.mark.parametrize(("page", "program", "args", "exports"), _CASES, ids=lambda x: str(x)[:20])
def test_a_guide_run_command_works_on_the_page_program(
    page: str,
    program: str,
    args: str,
    exports: bool,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for var in _SECRET_VARS:
        monkeypatch.delenv(var, raising=False)
    if exports:
        monkeypatch.setenv("DECOY_MASK_SECRET", uuid.uuid4().hex + uuid.uuid4().hex)
    monkeypatch.chdir(tmp_path)
    config = compile_text(program).config
    source = next(iter(config["sources"].values()))
    columns = _input_columns(config)
    row = ["a@example.invalid" if c == "email" else "30" for c in columns]
    Path(source["path"]).parent.mkdir(parents=True, exist_ok=True)
    Path(source["path"]).write_text(",".join(columns) + "\n" + ",".join(row) + "\n", "utf-8")
    argv = shlex.split(args)
    Path(argv[1]).write_text(program, encoding="utf-8")

    result = CliRunner().invoke(app, argv)

    assert result.exit_code == 0, f"{page}: `decoy {args}` failed:\n{result.output}"
    assert "keyed_strategy_requires_secret" not in result.output
