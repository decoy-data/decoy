"""One place decides exit 1 versus exit 2 for a parameter, and this matrix holds it there.

A file or folder the command line names that is missing, the wrong kind or unreadable is an input
problem (exit 1, a `layout.input_*` code, `--json` one error object). A wrong command line is
exit 2. The refusal is built by `decoy.cli.io.path_problem`, raised after parsing by the
`make_context` wrapper in `decoy.__main__` and rendered once by `_GuardedGroup.invoke`.

1. Path matrix: for every path-typed parameter of every leaf command, each case its declared
   intent forbids. Only forbidden cases are generated, so no command body runs.
2. Credential case: URL text never reaches a message.
3. Structure: no path type keeps a check on, every `--json` option is `json_`, every parameter
   with an environment variable is `str` typed.
4. Key matrix: a bad `DECOY_MASTER_KEY` is 1, a bad flag on argv is 2.
"""

from __future__ import annotations

import json
import os
import re
import stat
import sys
from pathlib import Path
from typing import Any

import pytest
from tests.command_tree import commands, json_leaf_commands
from typer.testing import CliRunner

from decoy.__main__ import _PATH_INTENT, app
from decoy.cli.io import parse_pipeline_token
from decoy.cli.io import path_problem as path_problem

runner = CliRunner()
ROOT_USER = hasattr(os, "geteuid") and os.geteuid() == 0
CAN_CHMOD = not ROOT_USER and sys.platform != "win32"

# Parameters the generic filler cannot satisfy by type. One row each, with the reason. A new row
# needs a reason; the matrix itself decides every other command.
OVERRIDES: dict[tuple[str, str], tuple[str, str]] = {}


def _is_path_param(param: Any) -> bool:
    return hasattr(param.type, "dir_okay") or param.callback is parse_pipeline_token


def _intent(param: Any) -> dict[str, bool]:
    if param.callback is parse_pipeline_token:
        return {"exists": True, "file_okay": True, "dir_okay": False, "readable": True}
    saved = getattr(param.type, _PATH_INTENT, None)
    if saved is not None:
        return dict(saved)
    t = param.type
    return {
        "exists": t.exists,
        "file_okay": t.file_okay,
        "dir_okay": t.dir_okay,
        "readable": t.readable,
    }


def _filler(param: Any, base: Path) -> str:
    """A value for a required parameter that the matrix is not testing."""
    if _is_path_param(param):
        intent = _intent(param)
        if intent["file_okay"]:
            ok = base / "ok.txt"
            ok.write_text("x\n", encoding="utf-8")
            return str(ok)
        ok = base / "okdir"
        ok.mkdir(exist_ok=True)
        return str(ok)
    choices = getattr(param.type, "choices", None)
    if choices:
        return str(next(iter(choices)))
    name = getattr(param.type, "name", "")
    return "1" if name in {"integer", "float"} else "x"


def _case_value(kind: str, base: Path) -> str:
    if kind == "missing":
        return str(base / "gone.csv")
    if kind == "dir":
        folder = base / "adir"
        folder.mkdir(exist_ok=True)
        return str(folder)
    if kind == "file":
        afile = base / "afile.csv"
        afile.write_text("x\n", encoding="utf-8")
        return str(afile)
    locked = base / "locked.csv"
    locked.write_text("x\n", encoding="utf-8")
    locked.chmod(0)
    return str(locked)


def _kinds(param: Any) -> list[tuple[str, str]]:
    intent = _intent(param)
    out = []
    if intent["exists"]:
        out.append(("missing", "layout.input_missing"))
    if not intent["dir_okay"]:
        out.append(("dir", "layout.input_wrong_kind"))
    if not intent["file_okay"]:
        out.append(("file", "layout.input_wrong_kind"))
    if intent["readable"] and intent["file_okay"] and CAN_CHMOD:
        out.append(("locked", "layout.input_unreadable"))
    return out


def _leaf_cases() -> list[Any]:
    cases = []
    for cmd in commands():
        if not cmd.path or cmd.is_group:
            continue
        params = [p for p in cmd.command.params if _is_path_param(p)]
        for target in params:
            for kind, code in _kinds(target):
                ident = f"{' '.join(cmd.path)}:{target.name}:{kind}"
                cases.append(pytest.param(cmd.path, target.name, kind, code, id=ident))
    return cases


def _argv(path: tuple[str, ...], target: str, kind: str, base: Path) -> list[str]:
    cmd = next(c for c in commands() if c.path == path)
    argv = list(path)
    positional = []
    for param in cmd.command.params:
        is_target = param.name == target
        if param.name in {"help", "json_", "quiet", "verbose"} or (
            not param.required and not is_target
        ):
            continue
        value = _case_value(kind, base) if is_target else _filler(param, base)
        if param.param_type_name == "option":
            argv += [param.opts[0], value]
        else:
            positional.append(value)
    return [*argv, *positional]


@pytest.mark.parametrize(("path", "target", "kind", "code"), _leaf_cases())
def test_a_forbidden_path_is_an_input_refusal(
    path: tuple[str, ...],
    target: str,
    kind: str,
    code: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.chdir(tmp_path)
    argv = _argv(path, target, kind, tmp_path)
    try:
        result = runner.invoke(app, argv)
        assert result.exit_code == 1, (argv, result.output)
        assert "Usage:" not in result.output
        if " ".join(path) in json_leaf_commands():
            as_json = runner.invoke(app, [*argv, "--json"])
            assert as_json.exit_code == 1, (argv, as_json.output)
            doc = json.loads(as_json.stdout)
            assert (doc["status"], doc["code"]) == ("error", code), doc
        else:
            assert code in result.output
    finally:
        for leftover in tmp_path.iterdir():
            leftover.chmod(stat.S_IRWXU) if leftover.is_file() else None


def test_the_matrix_covers_every_kind_and_a_lot_of_commands() -> None:
    cases = _leaf_cases()
    assert len(cases) >= 30
    assert {c.values[2] for c in cases} >= {"missing", "dir"}


def test_scan_sources_are_checked_by_the_same_rule(tmp_path: Path) -> None:
    """`scan SOURCES` takes strings (so a URL is not mangled); its check is the shared one."""
    for args, kind in (
        ([str(tmp_path / "gone.csv")], "layout.input_missing"),
        ([str(tmp_path)], "layout.input_wrong_kind"),
    ):
        plain = runner.invoke(app, ["scan", *args, "--has-header"])
        assert plain.exit_code == 1, plain.output
        doc = json.loads(runner.invoke(app, ["scan", *args, "--has-header", "--json"]).stdout)
        assert (doc["command"], doc["status"], doc["code"]) == ("scan", "error", kind), doc


MARKER = "MARKER_SECRET_7"
URL = f"https://user:{MARKER}@example.invalid/p.yaml"


@pytest.mark.parametrize("as_json", [False, True])
@pytest.mark.parametrize("argv", [["fit", URL], ["run", URL], ["scan", URL, "--has-header"]])
def test_a_url_credential_never_reaches_a_message(
    argv: list[str], as_json: bool, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    result = runner.invoke(app, [*argv, *(["--json"] if as_json else [])])
    assert result.exit_code == 1, result.output
    assert MARKER not in result.output
    assert MARKER not in (result.stderr or "")


def test_no_path_type_keeps_its_check_and_every_json_option_is_json_underscore() -> None:
    from decoy.__main__ import _record_contexts

    for cmd in commands():
        wrapped = _record_contexts(cmd.command)
        for param in wrapped.params:
            if hasattr(param.type, "dir_okay"):
                t = param.type
                assert (t.exists, t.readable, t.dir_okay, t.file_okay) == (False, False, True, True)
            if "--json" in getattr(param, "opts", ()):
                assert param.name == "json_", (cmd.path, param.name)
            if getattr(param, "envvar", None):
                assert param.type.name == "text", (cmd.path, param.name)


def test_the_overrides_each_carry_a_reason() -> None:
    assert all(reason for _, reason in OVERRIDES.values())


# ---- the key matrix ---------------------------------------------------------------------------

VALID_KEY = "ab" * 32


def _pipeline(tmp_path: Path) -> Path:
    cfg = tmp_path / "pipeline.yaml"
    cfg.write_text(
        "version: 2\nglobal_settings: {seed: 1}\nsources: {}\ntables:\n"
        "  - name: t\n    row_count: 2\n    generate_columns:\n"
        "      - {name: a, type: faker, faker_type: first_name}\n"
        f"targets:\n  t: {{type: file, format: csv, path: {tmp_path / 'o.csv'}}}\n",
        encoding="utf-8",
    )
    return cfg


KEY_ROWS = [
    ("env bad hex", {"DECOY_MASTER_KEY": "zz"}, ["--key-label", "k"], 1, "usage"),
    ("argv bad hex", {}, ["--master-key", "zz", "--key-label", "k"], 2, "parameter"),
    ("env key, empty label", {"DECOY_MASTER_KEY": VALID_KEY}, ["--key-label", ""], 2, "parameter"),
    ("argv key, no label", {}, ["--master-key", VALID_KEY], 2, "parameter"),
    ("env key, no label", {"DECOY_MASTER_KEY": VALID_KEY}, [], 2, "parameter"),
]


@pytest.mark.parametrize(
    ("name", "env", "extra", "code", "category"), KEY_ROWS, ids=[r[0] for r in KEY_ROWS]
)
def test_the_exit_follows_the_parameter_that_failed(
    name: str,
    env: dict[str, str],
    extra: list[str],
    code: int,
    category: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("DECOY_MASTER_KEY", raising=False)
    result = runner.invoke(app, ["run", str(_pipeline(tmp_path)), "--json", *extra], env=env)
    assert result.exit_code == code, result.output
    document = json.loads(result.stdout)["result"]
    assert document["exit_code"] == code
    assert document["failure"]["category"] == category
    assert re.search(r"zz", json.dumps(document)) is None
