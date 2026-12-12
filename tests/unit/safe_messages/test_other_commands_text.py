"""F31 AC1g7: typed text for `show`, the root crash guard, `demo` and the report target.

Each case plants a value-shaped word where the old text carried raw text and checks the exact
text and the missing canary. The planted word has a space: not a bare word, so the display rule
withholds it.
"""

from __future__ import annotations

import json

from typer.testing import CliRunner

from decoy.__main__ import _env_flag_text, app

CANARY = "pw CANARY-F31-G3"
runner = CliRunner()


def test_the_env_flag_text_names_the_variable_and_the_accepted_spellings() -> None:
    assert str(_env_flag_text("DECOY_WORKERS")) == (
        "DECOY_WORKERS must be 1, true, yes, on, 0, false, no, off or empty (any case)"
    )


def test_a_coded_demo_refusal_is_the_engine_text_for_its_code_and_never_the_message() -> None:
    from decoy_engine import PipelineValidationError

    from decoy.cli.demo import _coded_refusal_text

    exc = PipelineValidationError(
        f"source_file.file_not_found: {CANARY}", code="source_file.file_not_found"
    )
    assert CANARY not in str(_coded_refusal_text(exc))


def test_the_env_flag_text_matches_the_engine_wording() -> None:
    from decoy_engine.errors import EnvFlagError

    assert str(_env_flag_text("DECOY_WORKERS")) == str(EnvFlagError("DECOY_WORKERS"))


def test_show_schema_strips_url_credentials_from_the_echoed_name() -> None:
    arg = "https://u:F31_CANARY@example.test/report"
    result = runner.invoke(app, ["show", "schema", arg, "--json"])
    assert result.exit_code == 1
    assert "F31_CANARY" not in result.stdout + result.stderr
    assert json.loads(result.stdout)["status"] == "error"
