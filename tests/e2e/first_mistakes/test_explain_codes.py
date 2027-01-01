"""`decoy explain <code>` gives the engine's one-line summary of a registered code."""

from __future__ import annotations

import json

import pytest
from decoy_engine import reasons
from decoy_engine.safe_output import safe_reason_summary
from typer.testing import CliRunner

from decoy.__main__ import app

runner = CliRunner()


@pytest.mark.parametrize("code", ("fpe_unencryptable_domain", "source_file.empty", "missing"))
def test_a_registered_code_is_explained(code: str) -> None:
    specs = reasons.lookup(code)
    if not specs:
        pytest.skip("the engine does not register this loader code")
    result = runner.invoke(app, ["explain", code, "--json"])
    assert result.exit_code == 0, result.output
    document = json.loads(result.stdout)
    assert document["topic"] == code
    for spec in specs:
        assert str(safe_reason_summary(spec.namespace, spec.code)) in document["body"]


def test_a_word_that_is_neither_stays_unknown() -> None:
    result = runner.invoke(app, ["explain", "zz_no_such_thing", "--json"])
    assert result.exit_code == 1
    assert "unknown topic." in result.stdout


@pytest.mark.parametrize(
    "code", ("row_errors_failed", "filter_expression_error", "fpe_unencryptable_domain")
)
def test_explain_prints_the_next_step_a_run_gives(code: str) -> None:
    from decoy._safe_messages import render
    from decoy.cli.run._next_steps import step_for

    step = step_for(code)
    assert step is not None
    result = runner.invoke(app, ["explain", code, "--json"])
    assert render(step) in json.loads(result.stdout)["body"]
