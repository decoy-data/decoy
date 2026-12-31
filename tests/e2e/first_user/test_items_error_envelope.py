"""One `--json` error object for every command, and errors that survive `--quiet`.

Covers the converted emitters: each prints through `emit_error`, so a failure reads the same
in `--json` (one schema-valid object) and in `--quiet` (human line on stderr, stdout empty).
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from decoy.__main__ import app
from decoy.cli.exit_codes import EXIT_INPUT, EXIT_USAGE
from tests.command_tree import json_leaf_commands

SCHEMA_PATH = (
    Path(__file__).resolve().parents[3] / "docs" / "schemas" / "decoy-error-v1.schema.json"
)
SCHEMA = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
runner = CliRunner()

BAD_YAML, BAD_CSV, BAD_JSON, GOOD_CSV = "bad.yaml", "bad.csv", "bad.json", "ok.csv"
BAD_DECOY = "bad.decoy"

# argv per command that fails on input the CLI accepts at parse time. `{}` paths are the files
# written by the `files` fixture.
BAD_INPUT: dict[str, list[str]] = {
    "run": ["run", BAD_YAML],
    "unmask": ["unmask", BAD_YAML, GOOD_CSV],
    "tokenize": ["tokenize", BAD_YAML, "--vault", "v.db"],
    "detokenize": ["detokenize", BAD_YAML, GOOD_CSV, "--vault", "v.db"],
    "fit": ["fit", "--has-header", BAD_CSV],
    "init": ["init", GOOD_CSV, "--preset", "generate", "--has-header", "-o", "-"],
    "setup": ["setup"],
    "upgrade": ["upgrade"],
    "explain": ["explain", "nonsense-topic"],
    "list": ["list", "nonsense"],
    "show": ["show", "nonsense"],
    "subset": ["subset", BAD_YAML],
    "scan": ["scan", BAD_CSV],
    "validate compile": ["validate", "compile", BAD_YAML],
    "project new": ["project", "new", GOOD_CSV],
    "project show": ["project", "show"],
    "scan fields": ["scan", "fields", BAD_JSON],
    "scan show": ["scan", "show", BAD_JSON, "f"],
    "scan diff": ["scan", "diff", BAD_JSON, BAD_JSON],
    "report show": ["report", "show", BAD_JSON],
    "report render": ["report", "render", BAD_JSON, "-o", "out.html"],
    "report verify": ["report", "verify", BAD_JSON],
    "report fidelity": ["report", "fidelity", BAD_CSV, GOOD_CSV],
    "report integrity": [
        "report",
        "integrity",
        GOOD_CSV,
        "--source",
        GOOD_CSV,
        "--config",
        BAD_YAML,
    ],
    "report diff": ["report", "diff", BAD_JSON, BAD_JSON],
    "report vault": ["report", "vault", GOOD_CSV, "--config", BAD_YAML],
    "library list": ["library", "list", "--since", "not-a-date"],
    "library show": ["library", "show", "deadbeefdeadbeef"],
    "library diff": ["library", "diff", "deadbeefdeadbeef", "feedfacefeedface"],
    "models install": ["models", "install", "ner", "--from", BAD_JSON, "--yes"],
    "models list": ["models", "list", "--model", "Not/A-Model"],
    "fmt": ["fmt", BAD_DECOY],
    "convert": ["convert", BAD_YAML, "-o", "out.decoy"],
}

# Commands with --json that have no bad input to give, or that fail outside this object today.
EXEMPT: dict[str, str] = {
    "schema": "prints a document and has no failing input",
    "doctor": "reports check results, status pass or fail, not an error object",
    "info": "prints environment facts and has no failing input",
    "project list": "lists folders and has no failing input",
    "demo": "its only inputs are range-checked by the parser",
    "validate preflight": "reports a failed check as status fail, a result not an error",
    "validate": "reports config errors in its frozen validation-result document, not the envelope",
    "validate config": (
        "reports config errors in its frozen validation-result document, not the envelope"
    ),
}


@pytest.fixture
def files(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    (tmp_path / BAD_YAML).write_text("a: [unclosed\n", encoding="utf-8")
    (tmp_path / BAD_DECOY).write_text("decoy 1\npipeline {\n", encoding="utf-8")
    (tmp_path / BAD_CSV).write_text("", encoding="utf-8")
    (tmp_path / BAD_JSON).write_text("{nope", encoding="utf-8")
    (tmp_path / GOOD_CSV).write_text("a,b\n1,2\n", encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    return tmp_path


def test_every_json_command_has_a_bad_input_or_a_stated_exemption() -> None:
    assert set(BAD_INPUT) | set(EXEMPT) == json_leaf_commands()
    assert set(BAD_INPUT) & set(EXEMPT) == set()


@pytest.mark.parametrize("name", sorted(BAD_INPUT))
def test_bad_input_gives_one_schema_valid_error_object(files: Path, name: str) -> None:
    jsonschema = pytest.importorskip("jsonschema")

    result = runner.invoke(app, [*BAD_INPUT[name], "--json"])

    assert result.exit_code != 0, result.output
    lines = result.stdout.strip().splitlines()
    assert len(lines) == 1, result.stdout
    payload = json.loads(lines[0])
    jsonschema.validate(payload, SCHEMA)
    assert payload["command"].split()[0] == BAD_INPUT[name][0]


# `init` failures that are not the generate scaffold: every one prints through `emit_error`.
INIT_FAILURES: dict[str, list[str]] = {
    "unknown preset": ["init", "--preset", "nosuch", "-o", "p.yaml"],
    "preset to stdout under json": ["init", "--preset", "minimal", "-o", "-"],
    "missing input": ["init", "missing.csv"],
    "overwrite refused": ["init", "--preset", "minimal", "-o", BAD_YAML],
    "scaffold overwrite refused": ["init", GOOD_CSV, "-o", GOOD_CSV],
}


# The text each row must hit. Without `-o` the project check would pre-empt the intended refusal.
INIT_FAILURE_TEXT = {
    "unknown preset": "unknown preset",
    "preset to stdout under json": "--output and --json are mutually exclusive.",
    "missing input": "does not exist",
    "overwrite refused": "already exists",
    "scaffold overwrite refused": "is one of the input files",
}


@pytest.mark.parametrize("name", sorted(INIT_FAILURES))
def test_init_failure_hits_its_intended_refusal(files: Path, name: str) -> None:
    result = runner.invoke(app, [*INIT_FAILURES[name], "--json"])
    payload = json.loads(result.stdout.strip().splitlines()[0])
    assert INIT_FAILURE_TEXT[name] in payload["error"]
    assert payload.get("code") != "layout.project_not_found"


@pytest.mark.parametrize("name", sorted(INIT_FAILURES))
def test_init_json_failure_is_one_schema_valid_error_object(files: Path, name: str) -> None:
    jsonschema = pytest.importorskip("jsonschema")
    result = runner.invoke(app, [*INIT_FAILURES[name], "--json"])

    assert result.exit_code == (EXIT_USAGE if name in INIT_USAGE_ROWS else EXIT_INPUT), (
        result.output
    )
    lines = result.stdout.strip().splitlines()
    assert len(lines) == 1, result.stdout
    payload = json.loads(lines[0])
    jsonschema.validate(payload, SCHEMA)
    assert payload["command"] == "init"
    if name in INIT_USAGE_ROWS:
        assert payload["code"] == "usage.init_stdout_json"


# The one init failure that is a usage error (exit 2, from the FLAG_RULES table).
INIT_USAGE_ROWS = {"preset to stdout under json"}


# Default mode asks before it overwrites, so only the two refusals that never prompt run there.
HUMAN_MODES = [
    (name, flag)
    for name in sorted(INIT_FAILURES)
    for flag in (None, "--quiet")
    if name != "preset to stdout under json" and (flag or "overwrite" not in name)
]


@pytest.mark.parametrize(("name", "flag"), HUMAN_MODES)
def test_init_failure_reaches_stderr_in_every_human_mode(
    files: Path, name: str, flag: str | None
) -> None:
    result = runner.invoke(app, [*INIT_FAILURES[name], *([flag] if flag else [])])

    assert result.exit_code == EXIT_INPUT, result.output
    assert result.stdout == ""
    assert "error: " in result.stderr


def test_setup_and_upgrade_failures_survive_quiet(files: Path) -> None:
    for argv in (["setup"], ["upgrade"]):
        result = runner.invoke(app, [*argv, "--quiet"])

        assert result.exit_code == EXIT_INPUT, result.output
        assert result.stdout == ""
        assert "error: " in result.stderr


def test_fit_json_keeps_the_code_out_of_the_error_text(files: Path) -> None:
    result = runner.invoke(
        app,
        ["fit", "--has-header", GOOD_CSV, "--joint-max-cells", "36", "--json"],
        catch_exceptions=False,
    )

    assert result.exit_code == EXIT_USAGE
    payload = json.loads(result.stdout)
    assert payload["code"] == "fit_joint_max_cells_needs_joint"
    assert not payload["error"].startswith(payload["code"])
    assert "message" not in payload


# One --quiet failure per converted command: stdout stays empty and the error reaches stderr.
QUIET_CASES: dict[str, list[str]] = {
    "unmask": ["unmask", BAD_YAML, GOOD_CSV],
    "tokenize": ["tokenize", BAD_YAML, "--vault", "v.db"],
    "detokenize": ["detokenize", BAD_YAML, GOOD_CSV, "--vault", "v.db"],
    "fit": ["fit", "--has-header", BAD_CSV],
    "show": ["show", "nonsense"],
    "list": ["list", "nonsense"],
    "subset": ["subset", BAD_YAML],
    "validate compile": ["validate", "compile", BAD_YAML],
    "scan multi": ["scan", GOOD_CSV, GOOD_CSV, "--output", "-"],
    "scan show": ["scan", "show", GOOD_CSV, "field"],
    "scan diff": ["scan", "diff", "-", "-"],
    "init scaffold": ["init", GOOD_CSV, "--preset", "generate", "--has-header", "-o", "-"],
    "report show": ["report", "show", BAD_JSON],
    "report verify": ["report", "verify", BAD_JSON],
    "report diff": ["report", "diff", BAD_JSON, BAD_JSON],
    "report fidelity": ["report", "fidelity", BAD_CSV, GOOD_CSV],
    "report vault": ["report", "vault", GOOD_CSV, "--config", BAD_YAML],
    "models install": ["models", "install", "ner", "--from", BAD_JSON, "--yes"],
    "fmt": ["fmt", BAD_DECOY],
    "convert": ["convert", BAD_YAML],
}
# Converted commands that must have a quiet case above. A new emit_error caller adds its name.
CONVERTED = {
    "unmask", "tokenize", "detokenize", "fit", "show", "subset", "validate compile",
    "scan multi", "scan show", "scan diff", "init scaffold", "report vault",
    "report fidelity", "fmt", "convert",
}  # fmt: skip


def test_every_converted_command_has_a_quiet_case() -> None:
    assert CONVERTED <= set(QUIET_CASES)


@pytest.mark.parametrize("name", sorted(QUIET_CASES))
def test_a_failure_prints_to_stderr_under_quiet(files: Path, name: str) -> None:
    result = runner.invoke(app, [*QUIET_CASES[name], "--quiet"])

    assert result.exit_code != 0, result.output
    assert result.stdout == ""
    assert "error: " in result.stderr


def test_multi_scan_prints_the_hint_under_quiet(files: Path) -> None:
    result = runner.invoke(app, [*QUIET_CASES["scan multi"], "--quiet"])

    assert result.exit_code == EXIT_USAGE
    assert "hint: " in result.stderr


def test_fidelity_read_failure_carries_no_input_bytes(files: Path, monkeypatch) -> None:
    secret = "SECRET-CELL-BYTES"

    def _boom(*_args, **_kwargs):
        raise UnicodeDecodeError("utf-8", secret.encode(), 0, 1, secret)

    monkeypatch.setattr("decoy.cli.report._fidelity.read_report_source", _boom)
    for extra in ([], ["--json"], ["--quiet"]):
        result = runner.invoke(app, ["report", "fidelity", GOOD_CSV, GOOD_CSV, *extra])

        assert result.exit_code == EXIT_INPUT
        assert secret not in result.stdout + result.stderr


def test_fit_withholds_a_bracketed_path(tmp_path: Path, monkeypatch) -> None:
    # F31 S4: fit withholds the path, so the fixed line prints and the
    # bracketed name never reaches stderr, with or without markup.
    monkeypatch.chdir(tmp_path)
    (tmp_path / "bad[vault].csv").write_text("", encoding="utf-8")

    result = runner.invoke(app, ["fit", "--has-header", "bad[vault].csv"])

    assert result.exit_code != 0
    assert result.stderr == (
        "error: [source_file.empty] could not read the source file as a CSV. The source file "
        "holds no data. Give it a header row and rows, or remove the source.\n"
    )


def test_scan_prints_bracketed_text_verbatim(files: Path, monkeypatch) -> None:
    from decoy.cli.scanning import _multi

    def _raise(*args, **kwargs):
        from decoy_engine.safe_output import SafeText

        raise _multi.ScanUsageError(
            SafeText.const("install 'decoy-engine[vault]' first"), SafeText.const("retry.")
        )

    monkeypatch.setattr(_multi, "resolve_sources", _raise)

    result = runner.invoke(app, ["scan", GOOD_CSV, GOOD_CSV])

    assert result.exit_code == EXIT_INPUT
    assert "decoy-engine[vault]" in result.stderr


def test_reference_does_not_echo_the_operand(files: Path) -> None:
    result = runner.invoke(app, ["show", "schema", "a[vault]b"])

    assert result.exit_code == EXIT_INPUT
    assert "a[vault]b" not in result.stdout + result.stderr
    assert "`show schema` takes no NAME" in result.stderr


def test_init_names_an_unsupported_extension_with_fixed_text(files: Path) -> None:
    (files / "data.xlsx").write_bytes(b"not a table")

    result = runner.invoke(app, ["init", "data.xlsx", "--json"])

    assert result.exit_code == EXIT_INPUT, result.output
    assert json.loads(result.stdout)["error"] == (
        "unsupported file extension; expected .csv, .tsv, or .parquet"
    )


def test_scan_errors_print_one_hint_under_quiet(files: Path) -> None:
    for name in ("scan show", "scan diff"):
        result = runner.invoke(app, [*QUIET_CASES[name], "--quiet"])

        assert result.exit_code == EXIT_INPUT
        assert result.stderr.count("hint: ") == 1, result.stderr
