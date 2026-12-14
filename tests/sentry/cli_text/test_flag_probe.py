"""AT-XB7: a behaviour probe of every flag and every flag pair of every leaf command.

`test_flag_rules_choke_point.py` finds conflict wording; it cannot find a refusal that has no
conflict wording. This probe runs the commands. Each leaf command that takes `--json` runs once
with no flag, once per flag, and once per flag pair, in two worlds, and every exit 1 is read.
A pair-only refusal is an exit 1 reason that a flag pair causes and neither flag alone does.

World 0 is an empty folder. A pair-only exit 1 is allowed only for a code that means "this needs
the world": a missing or unreadable input (`NEEDS_THE_WORLD`). Anything else in an empty folder
is a refusal that should have been decided from the command line alone, and that is a
flag-table row (exit 2).

World 1 is a tiny fixture (a CSV and a pipeline that reads it). A pair-only exit 1 is allowed
only with a row in `PAIR_ONLY_EXIT_1`, which carries the reason; a row needs owner sign-off.

The walk is the shared one (`tests.command_tree.commands`); the value filler is the one the
parameter exit matrix uses. Not covered: three or more flags together, a flag's value (each
flag gets one fixed valid value), and a command that needs a network or a terminal (`SKIPPED`).
"""

from __future__ import annotations

import itertools
import json
import os
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from tests.command_tree import Cmd, commands, json_leaf_commands
from tests.sentry.cli_text.test_parameter_exit_matrix import _filler as _matrix_filler
from tests.sentry.cli_text.test_parameter_exit_matrix import _is_path_param
from typer.testing import CliRunner

from decoy.__main__ import app

runner = CliRunner()

# Exit 1 codes that mean "the world is missing something": an input that is not there, the wrong
# kind or unreadable, or no project around. An empty folder is allowed to produce these.
NEEDS_THE_WORLD: frozenset[str] = frozenset(
    {
        "layout.input_missing",
        "layout.input_wrong_kind",
        "layout.input_unreadable",
        "layout.project_not_found",
    }
)

# A leaf command the probe does not run, with the reason. Each reaches the network, installs
# software or needs a terminal.
SKIPPED: dict[str, str] = {
    "upgrade": "installs a release from the network",
    "models install": "downloads a model",
}

# (command path, the two flags, the code): a pair that exits 1 where neither flag alone does. The
# reason says why the refusal cannot be decided from the command line. Needs owner sign-off.
PAIR_ONLY_EXIT_1: dict[tuple[str, frozenset[str], str], str] = {}

# A value of the right shape for an option whose text is parsed, so a case reaches the flag logic
# and not the value check. The column is one the world-1 CSV has.
_SHAPED_VALUES: dict[str, str] = {"preserve_date": "born=2024-01-01"}

_SAMPLE_ROWS = (
    "id,name,email,born\n1,Ada,ada@example.invalid,2024-01-01\n2,Bo,bo@example.invalid,2024-02-01\n"
)
_SKIP_PARAMS = frozenset({"help", "json_", "ctx", "version"})


def _write_world(base: Path) -> None:
    """The tiny fixture: a CSV, and a generate pipeline that writes `out.csv`."""
    (base / "data.csv").write_text(_SAMPLE_ROWS, encoding="utf-8")
    (base / "pipeline.yaml").write_text(
        "version: 2\nglobal_settings: {seed: 1}\nsources: {}\ntables:\n"
        "  - name: t\n    row_count: 2\n    generate_columns:\n"
        "      - {name: a, type: faker, faker_type: first_name}\n"
        "targets:\n  t: {type: file, format: csv, path: out.csv}\n",
        encoding="utf-8",
    )


def _value(param: Any, base: Path, world: int) -> list[str]:
    """The argv words that give `param` one valid value (a flag gives only its spelling)."""
    spelling = [] if param.param_type_name == "argument" else [param.opts[0]]
    if getattr(param, "is_flag", False):
        return spelling
    if param.name in _SHAPED_VALUES:
        return [*spelling, _SHAPED_VALUES[param.name]]
    if world == 0:
        # No file exists: a path is "x", which the shared input check calls missing.
        return [*spelling, "x" if _is_path_param(param) else _matrix_filler(param, base)]
    if _is_path_param(param):
        name = (param.name or "").lower()
        exists = bool(getattr(param.type, "exists", False))
        if param.callback is not None or "config" in name or "pipeline" in name:
            return [*spelling, "pipeline.yaml"]
        if not exists and not getattr(param.type, "file_okay", True):
            return [*spelling, "newdir"]
        return [*spelling, "data.csv" if exists else "new.out"]
    return [*spelling, _matrix_filler(param, base)]


def _arms(cmd: Cmd) -> list[tuple[str, Any, list[str]]]:
    """The optional flags of `cmd`: (spelling, parameter, argv words). A `--on/--off` pair gives
    two arms."""
    arms: list[tuple[str, Any, list[str]]] = []
    for param in cmd.command.params:
        if param.param_type_name != "option" or param.name in _SKIP_PARAMS or param.hidden:
            continue
        arms.append((param.opts[0], param, []))
        arms.extend((off, param, [off]) for off in param.secondary_opts)
    return arms


def _required(cmd: Cmd, base: Path, world: int) -> list[str]:
    """Words for every required parameter, so a case reaches the flag logic."""
    words: list[str] = []
    positional: list[str] = []
    for param in cmd.command.params:
        if param.name in _SKIP_PARAMS or not param.required:
            continue
        given = _value(param, base, world)
        (words if param.param_type_name == "option" else positional).extend(given)
    return [*words, *positional]


def _code(doc: Any, raw: str = "") -> str:
    """The reason code of a `--json` document, or `<none: ...>` with the start of its text."""
    if not isinstance(doc, dict):
        return f"<none: {raw[:70]!r}>"
    if isinstance(doc.get("code"), str):
        return str(doc["code"])
    result = doc.get("result")
    failure = result.get("failure") if isinstance(result, dict) else None
    if isinstance(failure, dict) and isinstance(failure.get("code"), str):
        return str(failure["code"])
    return f"<none: {json.dumps(doc)[:90]}>"


def _run(argv: list[str], case: Path) -> tuple[int, str]:
    """Run one command line in its own copy of the world; (exit code, reason code)."""
    here = Path.cwd()
    os.chdir(case)
    try:
        result = runner.invoke(app, argv, input="")
    finally:
        os.chdir(here)
    try:
        doc = json.loads(result.stdout)
    except ValueError:
        doc = None
    return result.exit_code, _code(doc, result.output)


def probe(cmd: Cmd, world: int, tmp_path: Path) -> Iterator[tuple[tuple[str, ...], int, str]]:
    """Every case of `cmd` in `world`: (the flags given, exit code, reason code)."""
    arms = _arms(cmd)
    filler = tmp_path / "filler"
    filler.mkdir()
    needed = _required(cmd, filler, world)
    words = [w for w in cmd.path if not w.startswith("_")]
    groups: list[tuple[Any, ...]] = [(), *((a,) for a in arms)]
    groups += [
        pair
        for pair in itertools.combinations(arms, 2)
        if pair[0][1] is not pair[1][1]  # two spellings of one parameter are one flag
    ]
    for number, group in enumerate(groups):
        argv = [*words, *needed]
        for spelling, param, extra in group:
            if spelling not in argv:
                argv += extra or _value(param, filler, world)
        case = tmp_path / f"c{number}"
        case.mkdir()
        if world == 1:
            _write_world(case)
        code, reason = _run([*argv, "--json"], case)
        yield tuple(g[0] for g in group), code, reason


def _public(cmd: Cmd) -> str:
    return " ".join(w for w in cmd.path if not w.startswith("_"))


def _leaves() -> list[Cmd]:
    wanted = json_leaf_commands()
    seen: set[str] = set()
    found: list[Cmd] = []
    for cmd in commands():
        name = _public(cmd)
        if cmd.is_group or name not in wanted or name in SKIPPED or name in seen:
            continue
        seen.add(name)
        found.append(cmd)
    return found


_LEAVES = _leaves()
_IDS = [_public(c) for c in _LEAVES]


def _pair_only(cmd: Cmd, world: int, tmp_path: Path) -> dict[str, list[tuple[str, ...]]]:
    """Exit 1 reasons that a flag pair causes and neither flag alone (nor no flag) does."""
    seen = list(probe(cmd, world, tmp_path))
    alone = {reason for flags, code, reason in seen if code == 1 and len(flags) < 2}
    found: dict[str, list[tuple[str, ...]]] = {}
    for flags, code, reason in seen:
        if code == 1 and len(flags) == 2 and reason not in alone:
            found.setdefault(reason, []).append(flags)
    return found


@pytest.mark.parametrize("cmd", _LEAVES, ids=_IDS)
def test_world_0_a_pair_exits_1_only_for_a_missing_input(cmd: Cmd, tmp_path: Path) -> None:
    stray = {
        reason: pairs[:3]
        for reason, pairs in _pair_only(cmd, 0, tmp_path).items()
        if reason not in NEEDS_THE_WORLD
    }
    assert stray == {}, (
        "an empty folder exits 1 for a flag pair, for a reason that is not a missing input: "
        "decide it from the command line (a FLAG_RULES row, exit 2) or list the code in "
        "NEEDS_THE_WORLD"
    )


@pytest.mark.parametrize("cmd", _LEAVES, ids=_IDS)
def test_world_1_a_pair_only_exit_1_has_an_allowlist_row(cmd: Cmd, tmp_path: Path) -> None:
    stray = {
        reason: pairs[:3]
        for reason, pairs in _pair_only(cmd, 1, tmp_path).items()
        if not all((_public(cmd), frozenset(p), reason) in PAIR_ONLY_EXIT_1 for p in pairs)
    }
    assert stray == {}, (
        "a flag pair that alone exits 1: make it a FLAG_RULES row (exit 2), or add a "
        "PAIR_ONLY_EXIT_1 row with a reason (owner sign-off)"
    )


def test_the_allowlist_names_real_commands_and_has_a_reason() -> None:
    names = {_public(c) for c in _LEAVES}
    assert all(name in names and reason for (name, _f, _c), reason in PAIR_ONLY_EXIT_1.items())
    assert set(SKIPPED) <= {" ".join(c.path) for c in commands()}


@pytest.mark.parametrize("world", [0, 1])
def test_the_probe_reaches_a_seeded_pair(world: int, tmp_path: Path) -> None:
    """`run --native --no-native` is a table row: the probe sees exit 2, so it does run the pair."""
    run = next(c for c in _LEAVES if c.path == ("run",))
    cases = {flags: code for flags, code, _reason in probe(run, world, tmp_path)}
    assert cases[("--native", "--no-native")] == 2
