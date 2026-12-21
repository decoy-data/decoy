"""F31 PR-A matrix steps 4 to 6: path spellings, environment sources and scripted prompts.

The marker is a password-shaped file name. Every case checks both streams in strict and
production mode, so a refusal that names the spelling the user typed fails here.
"""

from __future__ import annotations

import contextlib
import json
import sys
from pathlib import Path

import pytest
import typer.testing
from typer.testing import CliRunner

from decoy.__main__ import app
from decoy._safe_messages import STRICT_PLAIN_TEXT
from decoy.cli.exit_codes import EXIT_INPUT

MARKER = "password=F31MARKER"
URL = "https://user:F31MARKER@example.invalid/scan.json"
runner = CliRunner()


@pytest.fixture(params=["strict", "production"])
def work(request, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    home = tmp_path / "home"
    home.mkdir()
    for var in ("HOME", "USERPROFILE"):
        monkeypatch.setenv(var, str(home))
    monkeypatch.setenv("DECOY_DEBUG", "1")
    monkeypatch.delenv("DECOY_PROJECT", raising=False)
    monkeypatch.delenv("DECOY_MASTER_KEY", raising=False)
    if request.param == "production":
        monkeypatch.delenv(STRICT_PLAIN_TEXT, raising=False)
    folder = tmp_path / "work"
    folder.mkdir()
    monkeypatch.chdir(folder)
    return folder


def _clean(*results) -> None:
    for r in results:
        seen = r.stdout + r.stderr
        assert "F31MARKER" not in seen, seen
        assert MARKER not in seen


def _scan_fields(argument: str):
    return runner.invoke(app, ["scan", "fields", argument, "--json"], catch_exceptions=False)


# Step 4: every spelling of the same malformed scan file --------------------------------------


def test_every_spelling_of_a_malformed_scan_file_is_refused_without_it(work: Path) -> None:
    bad = work / f"{MARKER}.json"
    bad.write_text("{", encoding="utf-8")
    (work / "sub").mkdir()
    (work / "alias.json").symlink_to(bad)
    spellings = [bad.name, f"./sub/../{bad.name}", str(bad.resolve()), "alias.json"]
    for argument in spellings:
        result = _scan_fields(argument)
        assert result.exit_code == EXIT_INPUT, (argument, result.stdout)
        _clean(result)
        assert json.loads(result.stdout)["error"] == "could not parse the scan file as JSON."
        assert "alias.json" not in result.stdout + result.stderr or argument == "alias.json"


def test_a_symlink_alias_is_not_echoed_either(work: Path) -> None:
    bad = work / f"{MARKER}.json"
    bad.write_text("{", encoding="utf-8")
    (work / "aliasF31ALIAS.json").symlink_to(bad)
    result = _scan_fields("aliasF31ALIAS.json")
    assert result.exit_code == EXIT_INPUT
    assert "F31ALIAS" not in result.stdout + result.stderr
    _clean(result)


def test_a_literal_tilde_path_and_a_url_reach_the_missing_file_branch(work: Path) -> None:
    for argument in (f"~/{MARKER}.json", URL):
        result = _scan_fields(argument)
        assert result.exit_code == EXIT_INPUT, (argument, result.stdout)
        _clean(result)
        assert "F31MARKER" not in json.loads(result.stdout)["error"]


# Step 6: environment sources ------------------------------------------------------------------


def test_a_bad_decoy_project_value_is_not_echoed(work: Path, monkeypatch) -> None:
    monkeypatch.setenv("DECOY_PROJECT", MARKER)
    result = runner.invoke(app, ["validate", "orders"], catch_exceptions=False)
    assert result.exit_code == EXIT_INPUT
    _clean(result)
    control = runner.invoke(app, ["validate", "orders", "--json"], catch_exceptions=False)
    assert json.loads(control.stdout)["status"] == "error"
    _clean(control)


def _pipeline(folder: Path) -> Path:
    cfg = folder / "pipeline.yaml"
    cfg.write_text(
        "version: 2\nglobal_settings: {seed: 1}\nsources: {}\ntables:\n"
        "  - name: t\n    row_count: 2\n    generate_columns:\n"
        "      - {name: a, type: faker, faker_type: first_name}\n"
        f"targets:\n  t: {{type: file, format: csv, path: {folder / 'o.csv'}}}\n",
        encoding="utf-8",
    )
    return cfg


def test_a_bad_master_key_in_the_environment_is_refused_without_it(work: Path) -> None:
    cfg = _pipeline(work)
    bad = runner.invoke(
        app,
        ["run", str(cfg), "--key-label", "k", "--json"],
        env={"DECOY_MASTER_KEY": MARKER},
        catch_exceptions=False,
    )
    # An environment value is an input the user can fix: exit 1, the same as the existing matrix.
    assert bad.exit_code == 1, bad.stdout
    _clean(bad)
    assert "must be valid hex" in bad.stdout
    good = runner.invoke(
        app,
        ["run", str(cfg), "--key-label", "k", "--json"],
        env={"DECOY_MASTER_KEY": "ab" * 32},
        catch_exceptions=False,
    )
    assert good.exit_code == 0, good.stdout  # replacing the key changes the outcome


def test_a_bad_master_key_on_the_command_line_is_refused_without_it(work: Path) -> None:
    cfg = _pipeline(work)
    for argv in (["--master-key", MARKER], [f"--master-key={MARKER}"]):
        result = runner.invoke(
            app, ["run", str(cfg), "--key-label", "k", "--json", *argv], catch_exceptions=False
        )
        assert result.exit_code == 2, result.stdout
        _clean(result)


# Step 5: scripted prompts ---------------------------------------------------------------------


class _Script:
    """Answers for the low-level visible reader, with no echo of the input."""

    def __init__(self, answers: list[str]) -> None:
        self.answers = list(answers)
        self.asked: list[str] = []

    def __call__(self, prompt: str = "") -> str:
        self.asked.append(prompt)
        return self.answers.pop(0)


class _ScriptedRunner(CliRunner):
    """A runner whose stdin reports a terminal and whose prompt reader gives scripted answers.

    The reader is replaced after the runner installs its own echoing one, at the same boundary,
    so the real prompt, check, retry loop and output streams run. Nothing is filtered afterwards.
    """

    def __init__(self, answers: list[str]) -> None:
        super().__init__()
        self.script = _Script(answers)

    @contextlib.contextmanager
    def isolation(self, *args, **kwargs):
        with super().isolation(*args, **kwargs) as streams:
            old = typer.testing.termui.visible_prompt_func
            typer.testing.termui.visible_prompt_func = self.script
            sys.stdin.isatty = lambda: True  # type: ignore[method-assign]
            try:
                yield streams
            finally:
                typer.testing.termui.visible_prompt_func = old


def test_init_preset_prompt_never_prints_a_rejected_answer(work: Path) -> None:
    scripted = _ScriptedRunner([MARKER, "minimal", "", ""])
    result = scripted.invoke(app, ["init", "--output", "out.yaml"], catch_exceptions=False)
    _clean(result)
    assert "error:" in result.stderr  # the unknown preset is refused in fixed words
    assert len(scripted.script.asked) >= 2


def test_setup_retry_prints_fixed_words_only(work: Path) -> None:
    # Every prompt gets a bad answer first, then the empty answer that takes the default.
    prompts = 3
    answers: list[str] = []
    for _ in range(prompts):
        answers += [MARKER, ""]
    scripted = _ScriptedRunner(answers)
    result = scripted.invoke(app, ["setup"], catch_exceptions=False)
    _clean(result)
    assert result.exit_code == 0, result.output
    # One retry per prompt: each bad answer is followed by the empty one, so none are left over.
    assert len(scripted.script.asked) == 2 * prompts
    assert not scripted.script.answers
