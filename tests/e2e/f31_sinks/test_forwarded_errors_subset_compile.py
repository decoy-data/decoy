"""AC1g6 (subset and compile): the refusals of `decoy subset` and `decoy validate compile` print
typed text only.

Each case plants a canary where the producer reads exception text or an operand, and checks the
exact line, the exit code, and that the canary is absent from stderr and from `--json`.
"""

from __future__ import annotations

import json
from pathlib import Path
from unittest import mock

import pytest
from typer.testing import CliRunner

from decoy.__main__ import app
from tests.e2e.test_subset_command import _sample_subset_config

CANARY = "DECOY_CANARY_F31_7Q4Z"
runner = CliRunner()
OUT_NEEDED = "--output is needed unless --dry-run is given."
EXPECTED_INTERNAL = "SubsetInternalError"


@pytest.fixture
def work(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.chdir(tmp_path)
    return tmp_path


def _both(argv: list[str]):
    return runner.invoke(app, [*argv, "--json"]), runner.invoke(app, argv)


def _clean(*results) -> None:
    for r in results:
        assert CANARY not in r.stdout + r.stderr, r.stderr


def _config(work: Path) -> Path:
    path = work / "pipeline.yaml"
    path.write_text(
        "version: 2\ntables:\n- name: t\n  columns:\n  - {name: code, strategy: redact}\n",
        encoding="utf-8",
    )
    return path


def test_subset_missing_output_prints_its_fixed_text(work: Path) -> None:
    """Mutation: change the exit code of the missing-output refusal."""
    config = _sample_subset_config(work)
    as_json, human = _both(["subset", str(config)])
    assert as_json.exit_code == human.exit_code == 2
    assert json.loads(as_json.stdout)["error"] == OUT_NEEDED
    assert OUT_NEEDED in human.stderr


def test_subset_schema_refusal_without_problems_shows_a_label(work: Path) -> None:
    """Mutation: print `str(exc)` for a schema refusal that holds no problem list."""
    from decoy_engine.config import PipelineConfigError

    boom = PipelineConfigError(f"bad {CANARY}")
    config = _sample_subset_config(work)
    with mock.patch("decoy_engine.parse_pipeline_config", side_effect=boom):
        as_json, human = _both(["subset", str(config), "--dry-run"])
    assert as_json.exit_code == human.exit_code == 1
    _clean(as_json, human)
    assert json.loads(as_json.stdout)["error"] == "PipelineConfigError"


def test_subset_internal_error_shows_typed_text_not_its_message(work: Path) -> None:
    """Mutation: print `exc.message` of `SubsetInternalError` again."""
    from decoy_engine.subset import SubsetInternalError

    boom = SubsetInternalError(code="subset_internal", message=f"invariant {CANARY}")
    config = _sample_subset_config(work)
    with mock.patch("decoy_engine.subset.plan_subset", side_effect=boom):
        as_json, human = _both(["subset", str(config), "--dry-run"])
    assert as_json.exit_code == human.exit_code == 3
    _clean(as_json, human)
    body = json.loads(as_json.stdout)
    assert body["code"] == "subset_internal"
    assert body["error"] == EXPECTED_INTERNAL


def test_subset_unexpected_failure_shows_a_label(work: Path) -> None:
    """Mutation: print `str(exc)` in the unexpected-failure line."""
    config = _sample_subset_config(work)
    with mock.patch("decoy_engine.subset.plan_subset", side_effect=RuntimeError(CANARY)):
        as_json, human = _both(["subset", str(config), "--dry-run"])
    assert as_json.exit_code == human.exit_code == 3
    _clean(as_json, human)
    assert json.loads(as_json.stdout)["error"].startswith("subset failed unexpectedly: ")


def test_compile_delivery_refusal_shows_engine_text_not_the_exception_str(work: Path) -> None:
    """Mutation: print `str(exc)` of the delivery refusal in `compile`."""
    from decoy_engine import PipelineValidationError

    code = "delivery_best_effort_unreleased"
    boom = PipelineValidationError(f"{code}: leaked {CANARY}", code=code)
    with mock.patch("decoy_engine.config.refuse_unreleased_delivery", side_effect=boom):
        as_json, human = _both(["validate", "compile", str(_config(work))])
    assert as_json.exit_code == human.exit_code == 1
    _clean(as_json, human)
    assert json.loads(as_json.stdout)["code"] == code


def test_compile_flag_refusals_have_fixed_text(work: Path) -> None:
    """Mutation: put the `--format` operand back into the message."""
    config = str(_config(work))
    bad = runner.invoke(app, ["validate", "compile", config, "--format", CANARY, "--json"])
    assert bad.exit_code == 1
    _clean(bad)
    assert json.loads(bad.stdout)["error"] == "--format must be one of yaml, json."
    (work / "p.json").write_text("{}", encoding="utf-8")
    both = runner.invoke(
        app, ["validate", "compile", config, "--no-profile", "--profile", "p.json", "--json"]
    )
    assert both.exit_code == 2
    assert json.loads(both.stdout)["error"] == "--no-profile and --profile are mutually exclusive."


def test_compile_unique_column_refusal_names_its_column_through_the_display_rule(
    work: Path,
) -> None:
    """Mutation: print the column name without the display rule."""
    path = work / "u.yaml"
    path.write_text(
        "version: 2\ntables:\n- name: t\n  columns:\n  - name: code\n    strategy: faker\n"
        "    provider: person_name\n    cardinality_mode: unique\n",
        encoding="utf-8",
    )
    result = runner.invoke(app, ["validate", "compile", str(path), "--json"])
    assert result.exit_code == 1
    assert "(offending column: tables.t.columns.code)" in json.loads(result.stdout)["error"]


def test_subset_runtime_refusal_still_writes_when_the_engine_cannot_load(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Mutation: build the `--verbose` hint with `SafeText.const` and no fallback."""
    import sys

    from decoy._safe_messages import fallback_text
    from decoy.cli.subset import _fail_runtime
    from decoy.ui.output import setup_output

    monkeypatch.setitem(sys.modules, "decoy_engine.safe_output", None)
    state = setup_output(False, False, False)
    _fail_runtime(state, "c.yaml", code_="config_unreadable", message=fallback_text("fixed line."))
    assert capsys.readouterr().err.splitlines() == [
        "error: [config_unreadable] fixed line.",
        "  hint: rerun with --verbose for the full traceback.",
    ]
