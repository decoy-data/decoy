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
import re
from dataclasses import dataclass
from pathlib import Path
from unittest import mock

import pytest
from tests.command_tree import Cmd, commands, json_leaf_commands
from tests.sentry.cli_text.test_parameter_exit_matrix import _filler as _matrix_filler
from tests.sentry.cli_text.test_parameter_exit_matrix import _is_path_param
from typer.core import TyperArgument, TyperOption
from typer.testing import CliRunner

from decoy.__main__ import app
from decoy.cli import usage
from decoy.ui.usage_text import USAGE_CODE

runner = CliRunner()
_Param = TyperOption | TyperArgument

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


def _value(param: _Param, base: Path, world: int) -> list[str]:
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


def _arms(cmd: Cmd) -> list[tuple[str, _Param, list[str]]]:
    """The optional flags of `cmd`: (spelling, parameter, argv words). A `--on/--off` pair gives
    two arms."""
    arms: list[tuple[str, _Param, list[str]]] = []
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


_HUMAN_CODE = re.compile(r"^error: \[([a-z][a-z0-9_.]*)\]", re.M)


@dataclass(frozen=True)
class _Installed:
    """What the NER installer returns, so `setup` reports a finished install."""

    already_installed: bool = True
    model: str = "probe-model"
    version: str = "0"
    installed: tuple[str, ...] = ()


def _fake_install_ner(**_kwargs: object) -> _Installed:
    return _Installed()


def _code(doc: object, output: str, *, human: bool) -> str:
    """The typed reason of one run: the `code` of a `--json` document, else the code in the
    human `error: [code] ...` line. Without a code the reason is `<none>` under `--json`, and
    the first line of the human output otherwise (a fixed message, so it tells refusals apart)."""
    if isinstance(doc, dict):
        if isinstance(doc.get("code"), str):
            return str(doc["code"])
        result = doc.get("result")
        failure = result.get("failure") if isinstance(result, dict) else None
        if isinstance(failure, dict) and isinstance(failure.get("code"), str):
            return str(failure["code"])
    found = _HUMAN_CODE.search(output)
    if found:
        return found.group(1)
    first = next((line.strip() for line in output.splitlines() if line.strip()), "")
    if human:
        return f"<none: {first[:80]}>" if first else _SILENT
    return "<none>"


def _run(argv: list[str], case: Path, *, human: bool) -> tuple[int, str]:
    """Run one command line in its own copy of the world, with its own `DECOY_HOME` and no real
    NER installer; (exit code, reason code)."""
    home = case / ".probe-home"
    home.mkdir()
    env = {"DECOY_HOME": str(home), "HOME": str(home)}
    here = Path.cwd()
    os.chdir(case)
    try:
        # The installer is the I/O boundary of `setup --ner install`: no network, no real install.
        with mock.patch("decoy.cli.models.install_ner", _fake_install_ner):
            result = runner.invoke(app, argv, input="", env=env)
    finally:
        os.chdir(here)
    try:
        doc = json.loads(result.stdout)
    except ValueError:
        doc = None
    return result.exit_code, _code(doc, result.output, human=human)


Results = dict[tuple[str, ...], tuple[int, str]]
_QUIET = frozenset({"--quiet", "-q"})
_SILENT = "<silent>"  # `--quiet` printed nothing, so the reason is not readable
_HUMAN = "@human"  # key prefix of a case that ran without `--json`


def probe(cmd: Cmd, world: int, tmp_path: Path) -> Results:
    """Every case of `cmd` in `world`: the flags given -> (exit code, reason code).

    `--json` is appended to every case except one that gives `--quiet`: the two are a table row
    (`usage.json_quiet`), and forcing `--json` would hide what the quiet case itself does."""
    arms = _arms(cmd)
    filler = tmp_path / "filler"
    filler.mkdir(parents=True)
    needed = _required(cmd, filler, world)
    words = [w for w in cmd.path if not w.startswith("_")]
    groups: list[tuple[tuple[str, _Param, list[str]], ...]] = [(), *((a,) for a in arms)]
    groups += [
        pair
        for pair in itertools.combinations(arms, 2)
        if pair[0][1] is not pair[1][1]  # two spellings of one parameter are one flag
    ]
    results: Results = {}
    for number, group in enumerate(groups):
        argv = [*words, *needed]
        for spelling, param, extra in group:
            if spelling not in argv:
                argv += extra or _value(param, filler, world)
        case = tmp_path / f"c{number}"
        case.mkdir()
        if world == 1:
            _write_world(case)
        flags = tuple(g[0] for g in group)
        quiet = bool(_QUIET & set(flags))
        results[flags] = _run(argv if quiet else [*argv, "--json"], case, human=quiet)
        # A quiet case is judged against the same flags in the same mode, so the no-flag case and
        # every single flag also run once without `--json`.
        if len(flags) < 2 and not quiet and any(a[0] in _QUIET for a in arms):
            twin = tmp_path / f"h{number}"
            twin.mkdir()
            if world == 1:
                _write_world(twin)
            results[(_HUMAN, *flags)] = _run(argv, twin, human=True)
    return results


def pair_only_exit_1(results: Results) -> dict[str, list[tuple[str, ...]]]:
    """Exit 1 reasons that a pair causes and neither of its own two flags, nor no flag, does.

    A reason that only an unrelated third flag produces does not explain the pair."""
    found: dict[str, list[tuple[str, ...]]] = {}
    for flags, (code, reason) in results.items():
        if code != 1 or len(flags) != 2 or flags[0] == _HUMAN:
            continue
        # A quiet pair is judged in human mode: the quiet flag's own case already is.
        prefix = (_HUMAN,) if _QUIET & set(flags) else ()
        own = [
            results.get(prefix),
            *(results.get((f,) if f in _QUIET else (*prefix, f)) for f in flags),
        ]
        # A silent quiet case has no reason to compare: it is explained by any own case that
        # also exits 1.
        if reason == _SILENT:
            explained = any(r is not None and r[0] == 1 for r in own)
        else:
            explained = any(r is not None and r == (1, reason) for r in own)
        if not explained:
            found.setdefault(reason, []).append(flags)
    return found


def _fires(rule: usage.FlagRule, path: str, given: frozenset[str]) -> bool:
    """Whether `rule` refuses a command line of `path` that gives exactly the flags `given`.
    An operand that is not a flag (an argument) is never counted as given."""
    if rule.path not in ("*", path):
        return False
    on = [o.partition("=")[0] in given for o in rule.flags]
    if rule.kind == "exclusive":
        return all(on)
    if rule.kind == "unless":
        return not any(on[:2])
    if rule.kind == "requires_any":
        return on[0] and not any(on[1:])
    return on[0] and not on[1]  # requires, covered


def unexplained_exit_2(path: str, results: Results) -> dict[str, list[tuple[str, ...]]]:
    """Exit 2 reasons that no `FLAG_RULES` row produces for the flags given.

    A reason the same command also gives with no flag, or with one of the pair's own flags, is a
    usage rule that does not belong to the pair (a missing argument, Click's own usage error)."""
    found: dict[str, list[tuple[str, ...]]] = {}
    for flags, (code, reason) in results.items():
        if code != 2 or not flags or flags[0] == _HUMAN:
            continue
        given = frozenset(flags if _QUIET & set(flags) else (*flags, "--json"))
        table = {r.code for r in usage.FLAG_RULES if _fires(r, path, given)}
        own = [results.get(()), *(results.get((f,)) for f in flags if len(flags) > 1)]
        # Click's own usage error for a flag's value belongs to the flag, not to a pair.
        value_error = len(flags) == 1 and reason == USAGE_CODE
        if reason not in table and not value_error and not any(r == (2, reason) for r in own):
            found.setdefault(reason, []).append(flags)
    return found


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


@pytest.mark.parametrize("cmd", _LEAVES, ids=_IDS)
def test_world_0_a_pair_exits_1_only_for_a_missing_input(cmd: Cmd, tmp_path: Path) -> None:
    stray = {
        reason: pairs[:3]
        for reason, pairs in pair_only_exit_1(probe(cmd, 0, tmp_path)).items()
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
        for reason, pairs in pair_only_exit_1(probe(cmd, 1, tmp_path)).items()
        if not all((_public(cmd), frozenset(p), reason) in PAIR_ONLY_EXIT_1 for p in pairs)
    }
    assert stray == {}, (
        "a flag pair that alone exits 1: make it a FLAG_RULES row (exit 2), or add a "
        "PAIR_ONLY_EXIT_1 row with a reason (owner sign-off)"
    )


@pytest.mark.parametrize("world", [0, 1])
@pytest.mark.parametrize("cmd", _LEAVES, ids=_IDS)
def test_every_exit_2_is_a_reason_a_flag_rule_row_produces(
    cmd: Cmd, world: int, tmp_path: Path
) -> None:
    stray = {
        reason: flags[:3]
        for reason, flags in unexplained_exit_2(_public(cmd), probe(cmd, world, tmp_path)).items()
    }
    assert stray == {}, (
        "a command line exits 2 for a reason no FLAG_RULES row produces for those flags: a "
        "handler refusal that is not in the table"
    )


def test_the_allowlist_names_real_commands_and_has_a_reason() -> None:
    names = {_public(c) for c in _LEAVES}
    assert all(name in names and reason for (name, _f, _c), reason in PAIR_ONLY_EXIT_1.items())
    assert set(SKIPPED) <= {" ".join(c.path) for c in commands()}


@pytest.mark.parametrize("world", [0, 1])
def test_the_probe_reaches_a_seeded_pair(world: int, tmp_path: Path) -> None:
    """`run --native --no-native` is a table row: the probe sees exit 2 with the row's code."""
    run = next(c for c in _LEAVES if c.path == ("run",))
    results = probe(run, world, tmp_path)
    assert results[("--native", "--no-native")] == (2, "native_flag_conflict")
    assert unexplained_exit_2("run", results) == {}


def test_a_quiet_case_runs_without_json_and_reports_its_human_code(tmp_path: Path) -> None:
    """`run --quiet --chunked --evidence-out`-style refusals show under their own flags: the quiet
    pair is not turned into `usage.json_quiet` by a forced `--json`."""
    run = next(c for c in _LEAVES if c.path == ("run",))
    results = probe(run, 1, tmp_path)
    assert results[("--quiet", "--verbose")] == (2, "usage.quiet_verbose")
    assert results[("--quiet", "--chunked")][1] != "usage.json_quiet"


def test_the_runners_decoy_home_is_untouched(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`setup --yes` writes `settings.json` under `DECOY_HOME`: the probe gives each case its own."""
    mine = tmp_path / "mine"
    mine.mkdir()
    (mine / "settings.json").write_text('{"schema_version": 1}\n', encoding="utf-8")
    monkeypatch.setenv("DECOY_HOME", str(mine))
    setup = next(c for c in _LEAVES if c.path == ("setup",))
    results = probe(setup, 1, tmp_path / "run")
    assert results  # the setup cases did run
    assert sorted(p.name for p in mine.iterdir()) == ["settings.json"]
    assert (mine / "settings.json").read_text(encoding="utf-8") == '{"schema_version": 1}\n'
    assert os.environ["DECOY_HOME"] == str(mine)


# ---- seeds: the evaluation must reject what it is built to reject -----------------------------


def test_seed_a_pair_refusal_is_not_hidden_by_an_unrelated_flag() -> None:
    """A+B gives R, only C alone gives R: the reason is not explained by A, B or no flag."""
    results: Results = {
        (): (0, "ok"),
        ("--a",): (0, "ok"),
        ("--b",): (0, "ok"),
        ("--c",): (1, "R"),
        ("--a", "--b"): (1, "R"),
    }
    assert pair_only_exit_1(results) == {"R": [("--a", "--b")]}


def test_seed_a_reason_of_the_pairs_own_flag_explains_it() -> None:
    results: Results = {
        (): (0, "ok"),
        ("--a",): (1, "R"),
        ("--b",): (0, "ok"),
        ("--a", "--b"): (1, "R"),
    }
    assert pair_only_exit_1(results) == {}


def test_seed_a_handler_exit_2_without_a_table_row_is_rejected() -> None:
    """A handler refuses `--a` with `--b` at exit 2 under a neutral code: no row says so."""
    results: Results = {
        (): (0, "ok"),
        ("--a",): (0, "ok"),
        ("--b",): (0, "ok"),
        ("--a", "--b"): (2, "usage.handler_neutral"),
    }
    assert unexplained_exit_2("run", results) == {"usage.handler_neutral": [("--a", "--b")]}


def test_seed_a_table_row_explains_its_own_exit_2() -> None:
    results: Results = {
        (): (0, "ok"),
        ("--native",): (0, "ok"),
        ("--no-native",): (0, "ok"),
        ("--native", "--no-native"): (2, "native_flag_conflict"),
    }
    assert unexplained_exit_2("run", results) == {}
    # The same code for a pair of other flags is not that row's.
    other: Results = {**results, ("--rows", "--vault"): (2, "native_flag_conflict")}
    assert unexplained_exit_2("run", other) == {"native_flag_conflict": [("--rows", "--vault")]}


def test_seed_a_silent_quiet_pair_is_explained_only_by_an_own_exit_1() -> None:
    quiet = ("--a", "--quiet")
    base: Results = {
        (): (0, "ok"),
        (_HUMAN,): (0, "ok"),
        ("--quiet",): (0, "ok"),
        (_HUMAN, "--a"): (0, "ok"),
        quiet: (1, _SILENT),
    }
    assert pair_only_exit_1(base) == {_SILENT: [quiet]}
    assert pair_only_exit_1({**base, (_HUMAN, "--a"): (1, "<none: it failed>")}) == {}
