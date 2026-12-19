"""X-A3 S1a: a usage error never prints what the user typed, and `--json` gets one document.

Each row checks the intended refusal first (code, exit, channel), then that the marker typed on
the command line is in neither stream.
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd
import pytest
import typer
import yaml

from decoy.__main__ import app
from tests.csv_sources import csv_source
from tests.e2e.operand_echo.conftest import (
    MARK,
    assert_no_echo,
    assert_usage_document,
    assert_usage_line,
    invoke,
    one_document,
)


def test_bad_mode_value_names_the_option_and_not_the_value() -> None:
    result = invoke(["run", f"-vm{MARK}"])
    text = assert_usage_line(result, mentions="--mode")
    assert "mask" in text and "generate" in text


def test_bad_value_with_json_after_it_is_one_json_document() -> None:
    # `--json` is after the failing token, so the saved argv is what makes the mode known.
    document = assert_usage_document(invoke(["run", f"-vm{MARK}", "--json"]))
    assert "--mode" in document["error"]


def test_bad_value_with_json_before_it_is_one_json_document() -> None:
    document = assert_usage_document(invoke(["run", "--json", f"-vm{MARK}"]))
    assert "--mode" in document["error"]


def test_unknown_option_after_json_is_one_json_document() -> None:
    assert_usage_document(invoke(["show", "--json", f"--{MARK}"]))


def test_unknown_option_before_json_is_a_human_line() -> None:
    # Limit (V2): a tokenizer failure keeps only what was read before the bad token.
    result = invoke(["show", "schema", f"--{MARK}", "--json"])
    assert_usage_line(result, mentions="No such option")


def test_root_option_without_its_value_is_a_line_not_a_crash() -> None:
    assert_usage_line(invoke(["--project"]))


def test_extra_argument_after_double_dash_is_a_line_and_stdout_stays_empty() -> None:
    # After `--` the `--json` text is a positional, so the human mode applies.
    assert_usage_line(invoke(["show", "--", "schema", "--json", "extra"]))


def test_extra_arguments_with_json_are_one_document() -> None:
    assert_usage_document(invoke(["show", "--json", "schema", "extra", MARK]))


def test_a_choice_refusal_lists_the_choices_and_does_not_quote_the_value() -> None:
    result = invoke(["ci", "check", "--format", "run"], env={"DECOY_MASK_SECRET": "run"})
    text = assert_usage_line(result, mentions="json")
    assert "sarif" in text and "markdown" in text
    assert "'run'" not in text and '"run"' not in text


def test_unknown_command_is_a_line_that_lists_commands() -> None:
    text = assert_usage_line(invoke([MARK]), mentions="No such command")
    assert "validate" in text


def _no_args_groups() -> list[str]:
    root = typer.main.get_command(app)
    return sorted(
        name
        for name, command in root.commands.items()  # type: ignore[attr-defined]
        if hasattr(command, "commands") and getattr(command, "no_args_is_help", False)
    )


@pytest.mark.parametrize("group", _no_args_groups())
def test_a_group_with_no_arguments_still_prints_its_help(group: str) -> None:
    result = invoke([group])
    assert "Usage:" in result.output
    assert "cli.usage" not in result.output
    assert result.exit_code in (0, 2)


def test_an_unused_decoy_variable_does_not_stop_help() -> None:
    result = invoke(["--help"], env={"DECOY_UNUSED": "https://[broken"})
    assert result.exit_code == 0, result.output
    assert "Usage:" in result.stdout


def _config(source: Path, target: str) -> dict:
    return {
        "version": 2,
        "global_settings": {"seed": 7},
        "sources": {"t1": csv_source(source)},
        "tables": [{"name": "t1", "columns": [{"name": "code", "strategy": "redact"}]}],
        "targets": {"t1": {"type": "file", "format": "csv", "path": target}},
    }


def _pipeline(tmp_path: Path) -> Path:
    source = tmp_path / "in.csv"
    pd.DataFrame({"code": ["a", "b"]}).to_csv(source, index=False)
    path = tmp_path / "pipeline.yaml"
    path.write_text(yaml.dump(_config(source, str(tmp_path / "out.csv"))), encoding="utf-8")
    return path


def test_run_parameter_refusal_with_json_is_one_run_document(tmp_path: Path) -> None:
    config = _pipeline(tmp_path)
    result = invoke(["run", str(config), "--json", "--master-key", "nothex"])
    assert result.exit_code == 2, result.output
    document = one_document(result)
    assert document["status"] == "error"
    assert document["result"]["exit_code"] == 2
    assert document["result"]["failure"]["category"] == "parameter"
    assert "nothex" not in result.stdout and "nothex" not in result.stderr


def test_run_parameter_refusal_without_json_is_one_error_line(tmp_path: Path) -> None:
    config = _pipeline(tmp_path)
    result = invoke(["run", str(config), "--master-key", "nothex"])
    assert result.exit_code == 2, result.output
    assert result.stdout == ""
    assert result.stderr.count("error:") == 1, result.stderr
    assert "Usage:" not in result.stderr
    assert "nothex" not in result.stderr


def test_run_all_is_one_document_when_one_child_fails(tmp_path: Path) -> None:
    root = tmp_path / "proj"
    (root / "decoy.yaml").parent.mkdir()
    (root / "decoy.yaml").write_text("kind: decoy-project/v1\n", encoding="utf-8")
    good_source = root / "data.csv"
    pd.DataFrame({"code": ["a", "b"]}).to_csv(good_source, index=False)
    members = {
        "good": _config(good_source, "good-out.csv"),
        "bad": _config(root / "missing.csv", "bad-out.csv"),
    }
    for name, config in members.items():
        folder = root / "pipelines" / name
        folder.mkdir(parents=True)
        (folder / "pipeline.yaml").write_text(yaml.dump(config), encoding="utf-8")
    result = invoke(["--project", str(root), "run", "--all", "--json", "--no-native"])
    document = one_document(result)  # a second document on stdout fails the parse
    assert result.exit_code == document["exit_code"] != 3, result.output
    # A failed child no longer carries its `config` path, so the rows are told apart by outcome.
    rows = document["pipelines"]
    assert len(rows) == 2
    failed = [r for r in rows if r.get("status") == "error"]
    delivered = [r for r in rows if "output_dir" in r]
    assert len(failed) == 1 and failed[0]["exit_code"] != 3
    assert len(delivered) == 1
    assert_no_echo(result)
