"""X-B1/X-B2 acceptance tests: a flag rule refuses at parse time, exit 2, through one table.

AT-XB1 and AT-XB1j: `run --native --no-native` exits 2 before the pipeline is read (the config does
not exist), as a usage line, and as a `decoy-error/v1` document under `--json`.
AT-XB2: every row of `FLAG_RULES` has a generated case that exits 2, with and without `--json`.
AT-XB4: `decoy fmt` keeps exit 2, now from the table.
AT-XB6: `run --all --vault v` exits 2 from the table; a value that did not come from the command
line does not trigger a rule.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path

import pytest
import typer
from typer.core import TyperArgument, TyperCommand, TyperGroup, TyperOption
from typer.testing import CliRunner, Result

from decoy.__main__ import app
from decoy.cli import usage
from decoy.cli.exit_codes import EXIT_USAGE

runner = CliRunner()
MISSING = "does-not-exist.yaml"
_Command = TyperCommand | TyperGroup
_Param = TyperOption | TyperArgument


def _doc(result: Result) -> dict:
    return json.loads(result.stdout)


def _leaves() -> Iterator[tuple[tuple[str, ...], _Command]]:
    """Every leaf command with its typed path (hidden default commands keep their word)."""

    def walk(cmd: _Command, words: tuple[str, ...]) -> Iterator[tuple[tuple[str, ...], _Command]]:
        children = getattr(cmd, "commands", None)
        if not children:
            yield words, cmd
            return
        for name, sub in children.items():
            yield from walk(sub, (*words, name))

    yield from walk(typer.main.get_command(app), ())


def _public(words: tuple[str, ...]) -> str:
    return " ".join(w for w in words if not w.startswith("_"))


def _find(operand: str, command: _Command) -> _Param | None:
    word = operand.partition("=")[0]
    for param in command.params:
        if word in (*param.opts, *param.secondary_opts) or (
            not word.startswith("-") and param.name == word
        ):
            return param
    return None


def _sample(param: _Param, operand: str = "") -> list[str]:
    word = operand.partition("=")[0]
    # The operand's own spelling, so `--no-header` is typed as that and not as `--has-header`.
    own = word if word in (*param.opts, *param.secondary_opts) else max(param.opts, key=len)
    spelling = [] if param.param_type_name == "argument" else [own]
    if "=" in operand:
        return [*spelling, operand.partition("=")[2]]
    if getattr(param, "is_flag", False):
        return spelling
    if param.name == "preserve_date":  # COLUMN=DATE, so the column rule has a column to check
        return [*spelling, "c=2024-01-01"]
    kind = param.type
    choices = getattr(kind, "choices", None)
    if choices:
        return [*spelling, str(next(iter(choices)))]
    low = getattr(kind, "min", None)
    if kind.name in ("integer", "integer range"):
        return [*spelling, str(5 if low is None else max(low, 5))]
    if kind.name in ("float", "float range"):
        return [*spelling, "0.5"]
    return [*spelling, "x"]


def _clashes(flag: str, operands: tuple[str, ...], path: str) -> bool:
    """Whether an exclusive row of `path` pairs `flag` with one of `operands`."""
    return any(
        r.kind == "exclusive"
        and r.path == path
        and flag in r.flags
        and set(r.flags) <= {flag, *operands}
        for r in usage.FLAG_RULES
    )


def _argv(words: tuple[str, ...], command: _Command, rule: usage.FlagRule) -> list[str]:
    # `a requires b` (or needs one of several) is broken by `a` alone, `a unless b` by neither;
    # `a` and `b` that are exclusive are broken by both.
    operands = {
        "requires": rule.flags[:1],
        "requires_any": rule.flags[:1],
        "covered": rule.flags[:1],
        "unless": (),
    }.get(rule.kind, rule.flags)
    given = [(o, _find(o, command)) for o in operands]
    argv = [w for w in words if not w.startswith("_")]
    named = [p for _o, p in given]
    for param in command.params:  # a required parameter the rule does not name still needs a value
        if param.required and param not in named and param.name != "ctx":
            argv += _sample(param)
    for operand, param in given:
        assert param is not None, (words, operand)
        argv += _sample(param, operand)
    # A flag the rule does not name but another row demands with these (`--epsilon` needs
    # `--delta`) is given too, so the case reaches the row it is about.
    for other in usage.FLAG_RULES:
        if other is not rule and other.kind == "requires" and other.path == rule.path:
            if other.flags[0] in operands and other.flags[1] not in operands:
                if _clashes(other.flags[1], operands, rule.path):
                    continue  # the helper flag would trip another row first
                needed = _find(other.flags[1], command)
                assert needed is not None
                argv += _sample(needed, other.flags[1])
    return argv


def _cases() -> list[object]:
    cases = []
    for rule in usage.FLAG_RULES:
        for words, command in _leaves():
            if rule.path not in ("*", _public(words)):
                continue
            if all(_find(o, command) is not None for o in rule.flags):
                cases.append(pytest.param(rule, words, command, id=f"{rule.path}:{rule.flags}"))
    return cases


def test_the_table_has_rows_for_the_run_family() -> None:
    pairs = {(r.path, r.flags) for r in usage.FLAG_RULES}
    assert ("run", ("--native", "--no-native")) in pairs
    assert ("run", ("--all", "--vault")) in pairs
    assert ("*", ("--quiet", "--verbose")) in pairs


@pytest.mark.parametrize(("rule", "words", "command"), _cases())
def test_at_xb2_every_row_exits_2_with_and_without_json(
    rule: usage.FlagRule, words: tuple[str, ...], command: _Command
) -> None:
    argv = _argv(words, command, rule)
    plain = runner.invoke(app, argv)
    assert plain.exit_code == EXIT_USAGE, plain.output
    assert f"[{rule.code}]" in plain.output or f'"code": "{rule.code}"' in plain.output
    # `--quiet` with `--json` is the json_quiet row's own case, so it is not added to a quiet row.
    quiet_row = "--quiet" in rule.flags and "--json" not in rule.flags
    if _find("--json", command) is not None and not quiet_row:
        with_json = argv if "--json" in argv else [*argv, "--json"]
        result = runner.invoke(app, with_json)
        assert result.exit_code == EXIT_USAGE, result.output
        assert _doc(result)["code"] == rule.code
        assert _doc(result)["status"] == "error"


def test_at_xb2_each_row_names_a_real_command_and_real_operands() -> None:
    for rule in usage.FLAG_RULES:
        hits = [c for w, c in _leaves() if rule.path in ("*", _public(w))]
        assert hits, f"{rule.path} is no command"
        if rule.path != "*":
            assert all(_find(o, hits[0]) is not None for o in rule.flags), rule


def test_at_xb1_native_with_no_native_exits_2_before_any_file_is_read() -> None:
    result = runner.invoke(app, ["run", MISSING, "--native", "--no-native"])
    assert result.exit_code == EXIT_USAGE, result.output
    assert "--native" in result.output and "--no-native" in result.output
    assert MISSING not in result.output


def test_at_xb1j_native_with_no_native_prints_the_envelope_and_exits_2() -> None:
    result = runner.invoke(app, ["run", MISSING, "--json", "--native", "--no-native"])
    assert result.exit_code == EXIT_USAGE, result.output
    doc = _doc(result)
    assert doc["code"] == "native_flag_conflict"
    assert doc["command"] == "run"
    assert doc["status"] == "error"


def test_at_xb4_fmt_conflict_still_exits_2_from_the_table(tmp_path: Path) -> None:
    source = tmp_path / "p.decoy"
    source.write_text("x\n", encoding="utf-8")
    result = runner.invoke(app, ["fmt", str(source), "--write", "--check"])
    assert result.exit_code == EXIT_USAGE, result.output
    assert any(r.path == "fmt" and set(r.flags) == {"--write", "--check"} for r in usage.FLAG_RULES)


def test_at_xb6_run_all_with_vault_exits_2_from_the_table() -> None:
    result = runner.invoke(app, ["run", "--all", "--vault", "v.db", "--json"])
    assert result.exit_code == EXIT_USAGE, result.output
    assert _doc(result)["code"].startswith("usage.")


def test_at_xb6_a_value_that_is_not_on_the_command_line_does_not_trigger_a_rule(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    probe = typer.Typer()

    @probe.command()
    def go(
        left: bool = typer.Option(False, "--left", envvar="PROBE_LEFT"),
        right: bool = typer.Option(False, "--right"),
    ) -> None:
        typer.echo("ran")

    rules = (usage.FlagRule("go", "exclusive", ("--left", "--right"), "usage.probe"),)
    command = typer.main.get_command(probe)

    def run(*args: str) -> typer.Context:
        ctx = command.make_context("go", list(args))
        usage.check_flag_rules(ctx, "go", rules)
        return ctx

    monkeypatch.setenv("PROBE_LEFT", "1")
    run("--right")  # the environment value is not on the command line
    monkeypatch.delenv("PROBE_LEFT")
    with pytest.raises(typer.BadParameter.__base__):
        run("--left", "--right")
    ctx = command.make_context("go", ["--left", "--right"], resilient_parsing=True)
    usage.check_flag_rules(ctx, "go", rules)  # completion never refuses


# ---- X-B2: the older handler checks that moved into the table --------------------------------


def _both(*argv: str) -> tuple[Result, Result]:
    return runner.invoke(app, list(argv)), runner.invoke(app, [*argv, "--json"])


@pytest.mark.parametrize(
    ("argv", "code"),
    [
        (["init", "--preset", "minimal", "-o", "-", "--json"], "usage.init_stdout_json"),
        (["init", "--preset", "minimal", "--no-header"], "usage.init_preset_scan_flag"),
        (["init", "--preset", "minimal", "--rows", "0"], "usage.init_preset_scan_flag"),
        (["scan", "diff", "--latest", "a.json", "b.json"], "usage.scan_diff_latest"),
        (["scan", "diff", "--latest", "a.json"], "usage.scan_diff_latest"),
        (["show", "strategy", "hash", "--yaml"], "usage.show_yaml_template"),
        (["show", "schema", "--yaml"], "usage.show_yaml_template"),
        (["scan", "a.csv", "--column-names", "a,b"], "usage.column_names_need_no_header"),
        (
            ["scan", "a.csv", "--has-header", "--column-names", "a,b"],
            "usage.column_names_need_no_header",
        ),
        (["init", "a.csv", "--column-names", "a,b"], "usage.column_names_need_no_header"),
        (["run", MISSING, "--native", "--chunked"], "native_require_not_a_candidate"),
        (
            [
                "fit",
                "--has-header",
                MISSING,
                "--include-values",
                "--preserve-date",
                "born=2024-01-01",
            ],
            "fit_preserve_date_needs_parse_dates",
        ),
        (
            [
                *[
                    "fit",
                    "--has-header",
                    MISSING,
                    "--include-values",
                    "--preserve-date",
                    "born=2024-01-01",
                ],
                *["--parse-dates", "updated"],
            ],
            "fit_preserve_date_needs_parse_dates",
        ),
    ],
)
def test_xb2_a_moved_handler_check_exits_2_from_argv(argv: list[str], code: str) -> None:
    """Each site refuses before a file is read: none of the named files exists."""
    plain = runner.invoke(app, argv)
    assert plain.exit_code == EXIT_USAGE, plain.output
    assert code in plain.output  # a `[code]` line, or the code member under `--json`
    as_json = runner.invoke(app, [*argv, "--json"]) if "--json" not in argv else plain
    assert as_json.exit_code == EXIT_USAGE, as_json.output
    assert _doc(as_json)["code"] == code


def test_xb2_init_stdout_with_json_writes_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    result = runner.invoke(app, ["init", "--preset", "minimal", "-o", "-", "--json"])
    assert result.exit_code == EXIT_USAGE
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize(
    "argv",
    [
        ["show", "template", "hipaa", "--yaml"],
        ["scan", "a.csv", "--no-header", "--column-names", "a,b", "--help"],
        ["init", "--preset", "minimal", "-o", "-"],
    ],
)
def test_xb2_the_allowed_form_of_each_site_is_not_refused(argv: list[str]) -> None:
    result = runner.invoke(app, argv)
    assert result.exit_code == 0, result.output


def test_xb2_a_secondary_option_name_counts_as_given_from_the_command_line() -> None:
    probe = typer.Typer()

    @probe.command()
    def go(
        mode: bool | None = typer.Option(None, "--on/--off"),
        extra: str | None = typer.Option(None, "--extra"),
    ) -> None:
        typer.echo("ran")

    command = typer.main.get_command(probe)

    def refused(rule: usage.FlagRule, *args: str) -> bool:
        ctx = command.make_context("go", list(args))
        try:
            usage.check_flag_rules(ctx, "go", (rule,))
        except typer.BadParameter.__base__:
            return True
        return False

    off = usage.FlagRule("go", "exclusive", ("--off", "--extra"), "usage.probe")
    on = usage.FlagRule("go", "exclusive", ("--on", "--extra"), "usage.probe")
    assert refused(off, "--off", "--extra", "x")
    assert not refused(off, "--on", "--extra", "x")
    assert not refused(off, "--extra", "x")  # a default is not given
    assert refused(on, "--on", "--extra", "x")
    assert not refused(on, "--off", "--extra", "x")


def test_xb2_requires_any_takes_any_number_of_alternatives() -> None:
    probe = typer.Typer()

    @probe.command()
    def go(
        a: str | None = typer.Option(None, "--a"),
        b: str | None = typer.Option(None, "--b"),
        c: str | None = typer.Option(None, "--c"),
        d: str | None = typer.Option(None, "--d"),
        e: str | None = typer.Option(None, "--e"),
    ) -> None:
        typer.echo("ran")

    command = typer.main.get_command(probe)
    five = (usage.FlagRule("go", "requires_any", ("--a", "--b", "--c", "--d", "--e"), "usage.p5"),)
    two = (usage.FlagRule("go", "requires_any", ("--a", "--b", "--c"), "usage.p2"),)

    def check(rules: tuple[usage.FlagRule, ...], *args: str) -> str | None:
        ctx = command.make_context("go", list(args))
        try:
            usage.check_flag_rules(ctx, "go", rules)
        except typer.BadParameter.__base__ as exc:
            return exc.format_message()
        return None

    assert check(five, "--a", "1", "--e", "1") is None
    assert check(five, "--b", "1") is None  # `--a` not given: the rule does not apply
    assert (check(five, "--a", "1") or "").endswith("--a needs one of --b, --c, --d or --e.")
    assert (check(two, "--a", "1") or "").endswith("--a needs one of --b or --c.")
    assert check(two, "--a", "1", "--b", "1") is None


def test_xb2_a_preserved_column_named_in_parse_dates_is_not_refused_by_the_table() -> None:
    """Every `--preserve-date` column is in `--parse-dates` (here beside another one): the table
    lets it through, and the missing file is the command's own exit 1."""
    argv = [
        "fit",
        "--has-header",
        MISSING,
        "--include-values",
        "--preserve-date",
        "born=2024-01-01",
    ]
    argv += ["--parse-dates", "updated", "--parse-dates", "born", "--json"]
    result = runner.invoke(app, argv)
    assert result.exit_code == 1, result.output
    assert _doc(result)["code"] == "layout.input_missing"


def test_xb2_a_malformed_preserve_date_is_left_to_the_command() -> None:
    """A spec with no column has no column to check; its shape is the command's refusal."""
    argv = [
        "fit",
        "--has-header",
        MISSING,
        "--include-values",
        "--preserve-date",
        "endx7",
        "--json",
    ]
    result = runner.invoke(app, argv)
    assert _doc(result)["code"] != "fit_preserve_date_needs_parse_dates"
