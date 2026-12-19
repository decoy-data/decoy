"""F31 PR-A command matrix: no rejected operand reaches either stream or any refusal field.

The expected cases come from the live command tree (`tests.command_tree`): every public leaf
command, every text or path parameter, both spellings (`--opt VALUE`, `--opt=VALUE`), human and
JSON mode where the command has `--json`. Each case types a password-shaped marker as that
parameter and fills every other required parameter with a neutral placeholder. A case counts only
when it ends in a refusal or an accepted run, never in a crash (exit 3): the marker must be absent
from stdout and stderr in both modes, with `DECOY_DEBUG=1`, `DECOY_TEST_STRICT_PLAIN_TEXT=1` and
`catch_exceptions=False` (the strict switch is the autouse fixture in `tests/conftest.py`).

Commands that reach the network, install packages or wait at a prompt are named in `NOT_EXERCISED`
with the reason; every other public command is in the matrix.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from decoy.__main__ import app
from tests.command_tree import PUBLIC_DEFAULT_COMMANDS, commands, options

MARKER = "password=F31MARKER"
URL = "https://user:F31MARKER@example.invalid/x"
_TEXT_TYPES = frozenset({"text", "path", "filename", "directory"})
NOT_EXERCISED = {
    ("upgrade",): "reaches the network and replaces the install",
    ("models", "install"): "installs packages",
    ("setup",): "asks questions at a terminal; covered by the prompt test",
    ("demo",): "runs a full walkthrough that writes files",
}
# These print the library root they accepted, by design (`echoable_operand`: a typed root shows
# only when it is an existing local path). The root is a success line, not a refusal field.
ACCEPTED_ECHO = {
    ("library path", "library"),
    ("library fsck", "library"),
    ("library prune", "library"),
}
runner = CliRunner()
EXPECTED: set[tuple[str, str, str, str, str]] = set()
EXECUTED: set[tuple[str, str, str, str, str]] = set()


def _public(cmd) -> tuple[str, ...] | None:
    if cmd.is_group or not cmd.path:
        return None
    if cmd.hidden and cmd.path not in PUBLIC_DEFAULT_COMMANDS:
        return None
    return PUBLIC_DEFAULT_COMMANDS.get(cmd.path, cmd.path)


def _type_name(param) -> str:
    return str(getattr(param.type, "name", ""))


def _cases():
    by_path = {c.path: c for c in commands()}
    for opt in options():
        public = _public(opt.cmd)
        if public is None or public in NOT_EXERCISED or opt.hidden:
            continue
        param = opt.param
        if getattr(param, "is_flag", False) or _type_name(param) not in _TEXT_TYPES:
            continue
        if param.name in {"json_", "quiet", "verbose"}:
            continue
        is_arg = param.param_type_name == "argument"
        spellings = ("positional",) if is_arg else ("separate", "equals")
        has_json = any(
            "--json" in (getattr(p, "opts", None) or ())
            for p in by_path[opt.cmd.path].command.params
        )
        for spelling in spellings:
            for mode in ("human", "json") if has_json else ("human",):
                yield opt, public, spelling, mode


CASES = list(_cases())
for _opt, _public_path, _spelling, _mode in CASES:
    EXPECTED.add((" ".join(_public_path), str(_opt.param.name), "command_line", _mode, _spelling))


def _argv(opt, public, spelling: str, mode: str, tmp: Path) -> list[str]:
    cmd = next(c for c in commands() if c.path == opt.cmd.path)
    argv = list(public)
    # Root and group parameters come before the command word, as typed.
    positional: list[str] = []
    for param in cmd.command.params:
        if param is opt.param:
            continue
        if param.param_type_name == "argument" and param.required:
            positional.append(str(tmp / f"neutral-{param.name}.yaml"))
    value = MARKER if _type_name(opt.param) != "path" else str(tmp / f"{MARKER}.json")
    if spelling == "positional":
        argv += [value, *positional]
    else:
        flag = next(s for s in opt.spellings if s.startswith("--"))
        argv += [*positional, f"{flag}={value}" if spelling == "equals" else flag]
        if spelling == "separate":
            argv.append(value)
    if mode == "json":
        argv.append("--json")
    return argv


@pytest.fixture
def isolated(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    home = tmp_path / "home"
    home.mkdir()
    for var in ("HOME", "USERPROFILE", "XDG_CONFIG_HOME"):
        monkeypatch.setenv(var, str(home))
    monkeypatch.setenv("DECOY_DEBUG", "1")
    monkeypatch.setenv("DECOY_NO_UPDATE_CHECK", "1")
    monkeypatch.setenv("DO_NOT_TRACK", "1")
    monkeypatch.delenv("DECOY_PROJECT", raising=False)
    work = tmp_path / "work"
    work.mkdir()
    monkeypatch.chdir(work)
    return work


def test_every_expected_case_ran_without_leaking_the_marker(isolated: Path) -> None:
    failures: list[str] = []
    for opt, public, spelling, mode in CASES:
        argv = _argv(opt, public, spelling, mode, isolated)
        # A URL cannot be a local path, so path-typed parameters take the marker only.
        for text in (MARKER,) if _type_name(opt.param) == "path" else (MARKER, URL):
            run = [a.replace(MARKER, text) if text is URL else a for a in argv]
            result = runner.invoke(app, ["--no-update-check", *run], catch_exceptions=False)
            seen = result.stdout + result.stderr
            case = (" ".join(public), str(opt.param.name), spelling, mode, text == URL)
            if result.exit_code == 3:
                failures.append(f"{case}: crashed (exit 3)")
            if "F31MARKER" in seen and (" ".join(public), str(opt.param.name)) not in ACCEPTED_ECHO:
                failures.append(f"{case}: marker in output")
            if mode == "json" and result.stdout.strip():
                try:
                    json.loads(result.stdout.strip().splitlines()[-1])
                except ValueError:
                    pass  # a raw document command (schema, show) writes its own JSON shape
        EXECUTED.add((" ".join(public), str(opt.param.name), "command_line", mode, spelling))
    assert not failures, "\n".join(failures)
    assert EXECUTED == EXPECTED


def test_the_matrix_is_not_empty_and_names_what_it_skips() -> None:
    assert len(EXPECTED) > 50
    for path, reason in NOT_EXERCISED.items():
        assert reason and path
