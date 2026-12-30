"""End-to-end tests for the S5 `decoy run` capability flags.

The four additive, default-off flags surface existing `run_pipeline` kwargs and
render from `ExecutionResult.quality_metrics`:

  --explain-plan          -> quality_metrics["execution_plan"] (the EXECUTION
                             ROUTE decision: mode/reason/rejections -- NOT the
                             per-column masking rationale `validate compile
                             --explain` gives pre-run).
  --fidelity              -> quality_metrics["fidelity_reports"] (quick inline
                             marginal check; never fails the run).
  --check-output          -> quality_metrics["failed_checks"] + ["quality_summary"]
                             (validator results; warn-only, exit 0).
  --check-output-enforce  -> same, but a non-empty failed_checks exits
                             EXIT_FINDINGS(4). The engine never fails the job
                             (plan P1-2); the CLI does the mapping after the
                             outputs are written.

`--chunked` combined with any of the four is rejected EXIT_USAGE (the chunked
path returns no ExecutionResult -- plan P2-3). A default run (no new flags) is
unchanged (regression net).
"""

import json as _json
from pathlib import Path

import pandas as pd
import pytest
import yaml
from typer.testing import CliRunner

from decoy.__main__ import app
from decoy.cli.exit_codes import EXIT_FINDINGS, EXIT_USAGE
from tests.csv_sources import csv_source

runner = CliRunner()


# --------------------------------------------------------------------------
# Fixtures
# --------------------------------------------------------------------------


@pytest.fixture
def clean_config(tmp_path: Path, mask_secret: str) -> Path:
    """A mask config whose output has no post-validation findings.

    passthrough/faker/redact -- none of these re-emit a source value, so the
    leakage scan does not fire and failed_checks stays empty.
    """
    src = tmp_path / "input.csv"
    pd.DataFrame(
        {
            "customer_id": ["C1", "C2", "C3"],
            "first_name": ["Alice", "Bob", "Carol"],
            "ssn": ["111-22-3333", "444-55-6666", "777-88-9999"],
        }
    ).to_csv(src, index=False)
    cfg = {
        "version": 2,
        "global_settings": {"seed": 42, "mask_secret_ref": mask_secret},
        "sources": {"customers": csv_source(src)},
        "tables": [
            {
                "name": "customers",
                "columns": [
                    {"name": "customer_id", "strategy": "passthrough"},
                    {"name": "first_name", "strategy": "faker", "provider": "person_first_name"},
                    {"name": "ssn", "strategy": "redact"},
                ],
            }
        ],
        "targets": {
            "customers": {"type": "file", "format": "csv", "path": str(tmp_path / "out.csv")}
        },
    }
    p = tmp_path / "clean.yaml"
    p.write_text(yaml.dump(cfg))
    return p


@pytest.fixture
def leaky_config(tmp_path: Path) -> Path:
    """A mask config whose output hard-fails the leakage scan.

    truncate is a substitution strategy; "AAAAA"[:3] == "AAA", a source value,
    so a source value reappears in the output -> the leakage scan hard-fails.
    Mirrors decoy-engine's `_leaky_config` (the leak is real on any engine).
    """
    src = tmp_path / "lin.csv"
    pd.DataFrame({"code": ["AAAAA", "AAA", "BBBBB"]}).to_csv(src, index=False)
    cfg = {
        "version": 2,
        "global_settings": {"seed": 7},
        "sources": {"t": csv_source(src)},
        "tables": [
            {
                "name": "t",
                "columns": [
                    {
                        "name": "code",
                        "strategy": "truncate",
                        "provider": "person_email",
                        "namespace": "ns",
                        "provider_config": {"length": 3},
                    }
                ],
            }
        ],
        "targets": {"t": {"type": "file", "format": "csv", "path": str(tmp_path / "lout.csv")}},
    }
    p = tmp_path / "leaky.yaml"
    p.write_text(yaml.dump(cfg))
    return p


@pytest.fixture
def generate_config(tmp_path: Path) -> Path:
    """A pure-generate config (no sources) for the --explain-plan stamp test."""
    cfg = {
        "version": 2,
        "global_settings": {"seed": 42},
        "sources": {},
        "tables": [
            {
                "name": "emp",
                "row_count": 5,
                "generate_columns": [{"name": "id", "type": "sequence", "start": 1, "step": 1}],
            }
        ],
        "targets": {"emp": {"type": "file", "format": "csv", "path": str(tmp_path / "emp.csv")}},
    }
    p = tmp_path / "gen.yaml"
    p.write_text(yaml.dump(cfg))
    return p


# --------------------------------------------------------------------------
# --explain-plan: the EXECUTION ROUTE decision (not a per-column rationale)
# --------------------------------------------------------------------------


def test_explain_plan_human_renders_execution_plan(clean_config: Path):
    result = runner.invoke(app, ["run", str(clean_config), "--explain-plan"])
    assert result.exit_code == 0, result.output
    # The plan section renders, labeled "Execution plan (not run)" (NOT "plan rationale").
    assert "Execution plan (not run)" in result.stdout
    assert "Route:" in result.stdout
    assert "Reason:" in result.stdout
    # A route or reason the renderer could not read prints as `?`.
    assert "Route: ?" not in result.stdout
    assert "Reason: ?" not in result.stdout
    # It points per-column seekers at the pre-run compile path.
    assert "validate compile --explain" in result.stdout
    # It is NOT the per-column masking rationale `compile --explain` renders:
    # that renderer stamps each column "declared in pipeline config".
    assert "declared in pipeline config" not in result.stdout


def test_explain_plan_json_carries_execution_plan(clean_config: Path, tmp_path: Path):
    result = runner.invoke(app, ["run", str(clean_config), "--json", "--explain-plan"])
    assert result.exit_code == 0, result.output
    payload = _json.loads(result.stdout)
    assert payload["plan_only"] is True
    assert "result" not in payload
    plan = payload["execution_plan"]
    # Route fields present...
    assert plan["route"]
    assert plan["route_reason"]
    assert "chunk_class" in plan
    assert "rejections" in plan
    # ...and it is NOT a per-column rationale payload.
    assert "tables" not in plan
    assert "columns" not in plan
    # A plan stops before the job: the target is not written.
    assert not (tmp_path / "out.csv").exists()


def test_pure_generate_explain_plan_names_a_route(generate_config: Path):
    """A pure-GENERATE plan still names a route and a reason."""
    result = runner.invoke(app, ["run", str(generate_config), "--json", "--explain-plan"])
    assert result.exit_code == 0, result.output
    plan = _json.loads(result.stdout)["execution_plan"]
    assert plan["route"], "execution_plan route is empty for a pure-generate run"
    assert plan["route_reason"], "execution_plan route_reason is empty for a pure-generate run"


# --------------------------------------------------------------------------
# --fidelity: a quick inline check that never fails the run
# --------------------------------------------------------------------------


def test_fidelity_renders_section_and_does_not_fail_on_low_grade(leaky_config: Path):
    """The truncate leak drags marginal fidelity to a low grade; --fidelity
    renders a fidelity section and still exits 0 (report-only)."""
    result = runner.invoke(app, ["run", str(leaky_config), "--fidelity"])
    assert result.exit_code == 0, result.output
    assert "Fidelity" in result.stdout
    # Cross-links the fuller post-hoc grade.
    assert "report fidelity" in result.stdout


def test_fidelity_json_carries_fidelity_reports(clean_config: Path):
    result = runner.invoke(app, ["run", str(clean_config), "--json", "--fidelity"])
    assert result.exit_code == 0, result.output
    payload = _json.loads(result.stdout)
    assert "fidelity_reports" in payload["report"]
    # Per-mask-table block present for the one mask table.
    assert "customers" in (payload["report"]["fidelity_reports"] or {})


# --------------------------------------------------------------------------
# --check-output: validator results, warn-only (exit 0)
# --------------------------------------------------------------------------


def test_check_output_renders_findings_and_exits_zero(leaky_config: Path, tmp_path: Path):
    result = runner.invoke(app, ["run", str(leaky_config), "--check-output"])
    assert result.exit_code == 0, result.output
    assert "Post-validation" in result.stdout
    # Output still written.
    assert (tmp_path / "lout.csv").exists()


def test_check_output_json_carries_validator_results(leaky_config: Path):
    result = runner.invoke(app, ["run", str(leaky_config), "--json", "--check-output"])
    assert result.exit_code == 0, result.output
    payload = _json.loads(result.stdout)
    report = payload["report"]
    assert [c["code"] for c in report["failed_checks"]] == ["leakage"]
    assert report["quality_summary"] is not None
    assert report["check_output_enforce"] is False


def test_check_output_clean_reports_all_passed(clean_config: Path):
    result = runner.invoke(app, ["run", str(clean_config), "--json", "--check-output"])
    assert result.exit_code == 0, result.output
    payload = _json.loads(result.stdout)
    assert payload["report"]["failed_checks"] == []


@pytest.fixture
def dated_config(tmp_path: Path) -> Path:
    """A mask config over a typed Parquet date column: its sampled outputs are `datetime.date`."""
    import datetime as _dt

    import pyarrow as pa
    import pyarrow.parquet as pq

    src = tmp_path / "visits.parquet"
    days = [_dt.date(2021, 3, 1) + _dt.timedelta(days=i) for i in range(40)]
    pq.write_table(pa.table({"visit_date": pa.array(days, type=pa.date32())}), src)
    cfg = {
        "version": 2,
        "global_settings": {"seed": 5},
        "sources": {"visits": {"type": "file", "format": "parquet", "path": str(src)}},
        "tables": [
            {
                "name": "visits",
                "columns": [
                    {
                        "name": "visit_date",
                        "strategy": "date_shift",
                        "namespace": "dates",
                        "provider_config": {
                            "date_format": "%Y-%m-%d",
                            "min_days": -30,
                            "max_days": 30,
                        },
                    }
                ],
            }
        ],
        "targets": {
            "visits": {"type": "file", "format": "parquet", "path": str(tmp_path / "vout.parquet")}
        },
    }
    p = tmp_path / "dated.yaml"
    p.write_text(yaml.dump(cfg))
    return p


@pytest.fixture
def collision_config(tmp_path: Path) -> Path:
    """A deterministic `faker` column over 40 distinct sources and a pool of 5: sources merge."""
    src = tmp_path / "people.csv"
    pd.DataFrame({"email": [f"zqmark{i}@example.com" for i in range(40)]}).to_csv(src, index=False)
    cfg = {
        "version": 2,
        "global_settings": {"seed": 3},
        "sources": {"people": csv_source(src)},
        "tables": [
            {
                "name": "people",
                "columns": [
                    {
                        "name": "email",
                        "strategy": "faker",
                        "provider": "person_email",
                        "deterministic": True,
                        "namespace": "email_ns",
                        "provider_config": {"pool_size": 5},
                    }
                ],
            }
        ],
        "targets": {
            "people": {"type": "file", "format": "csv", "path": str(tmp_path / "pout.csv")}
        },
    }
    p = tmp_path / "collide.yaml"
    p.write_text(yaml.dump(cfg))
    return p


def test_check_output_prints_the_collision_line_without_a_source_value(
    collision_config: Path, mask_secret: str
) -> None:
    """AT-Z8: a merged deterministic `faker` column is named with table.column and counts."""
    result = runner.invoke(
        app,
        ["run", str(collision_config), "--check-output", "--mask-secret", mask_secret],
        env={"COLUMNS": "10000"},
    )
    assert result.exit_code == 0, result.output
    assert "people.email: 40 distinct source values map to" in result.stdout
    assert "zqmark" not in result.stdout


def test_check_output_json_holds_the_collision_code(
    collision_config: Path, mask_secret: str
) -> None:
    args = ["run", str(collision_config), "--json", "--check-output", "--mask-secret", mask_secret]
    result = runner.invoke(app, args)
    assert result.exit_code == 0, result.output
    payload = _json.loads(result.stdout)
    warnings = payload["report"]["quality_summary"]["quality_warnings"]
    found = [w for w in warnings if w["code"] == "cardinality_collisions"]
    assert [w["column"] for w in found] == ["email"]
    assert found[0]["detail"]["source_distinct"] == 40
    assert "zqmark" not in result.stdout


def test_check_output_json_serialises_date_samples(dated_config: Path, mask_secret: str) -> None:
    """A date column's sampled outputs are `datetime.date`; `--json` writes them, not an
    internal error."""
    args = ["run", str(dated_config), "--json", "--check-output", "--mask-secret", mask_secret]
    result = runner.invoke(app, args)
    assert result.exit_code == 0, result.output
    payload = _json.loads(result.stdout)
    sampled = payload["report"]["quality_summary"]["sampled_values"]["visits.visit_date"]
    assert sampled
    assert all(isinstance(v, str) and len(v) == 10 for v in sampled)


def test_check_output_clean_run_prints_no_collision_line(clean_config: Path) -> None:
    result = runner.invoke(app, ["run", str(clean_config), "--check-output"])
    assert result.exit_code == 0, result.output
    assert "distinct source values" not in result.stdout


# --------------------------------------------------------------------------
# --check-output-enforce: EXIT_FINDINGS iff failed_checks is non-empty
# --------------------------------------------------------------------------


def test_check_output_enforce_exits_findings_on_failure(leaky_config: Path, tmp_path: Path):
    result = runner.invoke(app, ["run", str(leaky_config), "--check-output-enforce"])
    assert result.exit_code == EXIT_FINDINGS, result.output
    # Outputs stay written -- the mask succeeded; enforce only changes the code.
    assert (tmp_path / "lout.csv").exists()


@pytest.mark.parametrize(
    ("project_run", "pointer", "resident", "said"),
    [
        (False, True, False, "written"),
        (True, True, False, "withheld"),
        (True, True, True, "withheld"),
        (True, False, False, "withheld"),
        # A resident table of a host without the pointer is in place before the check settles.
        (True, False, True, "written"),
    ],
    ids=["fixed-folder", "run-folder", "resident", "no-pointer", "no-pointer-resident"],
)
def test_check_output_enforce_says_whether_the_output_was_written(
    leaky_config: Path,
    tmp_path: Path,
    monkeypatch,
    project_run: bool,
    pointer: bool,
    resident: bool,
    said: str,
):
    monkeypatch.chdir(tmp_path)
    if not pointer:  # as on a host without the engine's `LATEST` swap: the files are staged
        monkeypatch.setattr("decoy.cli.io._pointer._pointer_supported", lambda: False)
    cfg = yaml.safe_load(leaky_config.read_text())
    if resident:  # the post-scan report needs whole tables, so none is streamed
        cfg["post_scan"] = {"integrity": True}
    if project_run:
        assert runner.invoke(app, ["project", "new", "."]).exit_code == 0
        folder = tmp_path / "pipelines" / "p"
        folder.mkdir(parents=True)
        cfg["targets"]["t"]["path"] = "lout.csv"
        (folder / "pipeline.yaml").write_text(yaml.dump(cfg))
    else:
        leaky_config.write_text(yaml.dump(cfg))
    name = "p" if project_run else str(leaky_config)
    run = ["run", name, "--check-output-enforce"]
    left = not (project_run and said == "withheld")

    shown = runner.invoke(app, run)

    assert shown.exit_code == EXIT_FINDINGS, shown.output
    assert f"outputs were {said}" in " ".join(shown.output.split())
    assert bool(list(tmp_path.rglob("lout.csv"))) is left

    document = runner.invoke(app, [*run, "--json", "--result", "r.json"])

    assert document.exit_code == EXIT_FINDINGS, document.output
    state = "delivered" if said == "written" else "withheld"
    for result in (_json.loads(document.stdout)["result"], _json.loads(Path("r.json").read_text())):
        assert [t["delivery"]["state"] for t in result["tables"]] == [state]


def test_check_output_enforce_exits_zero_when_all_pass(clean_config: Path, tmp_path: Path):
    result = runner.invoke(app, ["run", str(clean_config), "--check-output-enforce"])
    assert result.exit_code == 0, result.output
    assert (tmp_path / "out.csv").exists()


def test_check_output_enforce_json_envelope_on_findings(leaky_config: Path):
    result = runner.invoke(app, ["run", str(leaky_config), "--json", "--check-output-enforce"])
    assert result.exit_code == EXIT_FINDINGS, result.output
    # The success envelope + report still emit before the findings exit.
    payload = _json.loads(result.stdout)
    assert payload["status"] == "findings"
    assert payload["report"]["check_output_enforce"] is True
    assert [c["code"] for c in payload["report"]["failed_checks"]] == ["leakage"]


# --------------------------------------------------------------------------
# --chunked interaction: the reports that read the whole masked output are refused (plan P2-3);
# --explain-plan reads only the route, so it runs (RUN-STREAM S2a)
# --------------------------------------------------------------------------


@pytest.mark.parametrize(
    "flag",
    ["--fidelity", "--check-output", "--check-output-enforce"],
)
def test_chunked_plus_report_flag_rejected_usage(clean_config: Path, flag: str, tmp_path: Path):
    result = runner.invoke(app, ["run", str(clean_config), "--chunked", flag])
    assert result.exit_code == EXIT_USAGE, result.output
    assert "--chunked" in result.stderr
    assert flag in result.stderr
    # Rejected up front -- no masked output written.
    assert not (tmp_path / "out.csv").exists()


def test_chunked_plus_explain_plan_plans_only(clean_config: Path, tmp_path: Path):
    result = runner.invoke(app, ["run", str(clean_config), "--chunked", "--explain-plan"])
    assert result.exit_code == 0, result.output
    assert "Execution plan (not run)" in result.stdout
    assert not (tmp_path / "out.csv").exists()


# --------------------------------------------------------------------------
# Regression net: a default run (no new flags) is unchanged
# --------------------------------------------------------------------------


def test_default_run_has_no_report_section(clean_config: Path, tmp_path: Path):
    result = runner.invoke(app, ["run", str(clean_config), "--json"])
    assert result.exit_code == 0, result.output
    payload = _json.loads(result.stdout)
    assert "report" not in payload
    assert payload["status"] == "ok"
    assert (tmp_path / "out.csv").exists()


def test_default_run_human_unchanged(clean_config: Path):
    result = runner.invoke(app, ["run", str(clean_config)])
    assert result.exit_code == 0, result.output
    # None of the S5 section headers appear without their flags.
    assert "Execution route" not in result.stdout
    assert "Fidelity" not in result.stdout
    assert "Post-validation" not in result.stdout


# --------------------------------------------------------------------------
# The flag spelling (pre-freeze F1): no alias for the old names, one new report key
# --------------------------------------------------------------------------


@pytest.mark.parametrize("old_flag", ["--post-validate", "--post-validate-enforce"])
def test_old_post_validate_spellings_are_unknown_options(leaky_config: Path, old_flag: str):
    """AT-F1b: the retired spellings exit as a usage error and never run the checks."""
    result = runner.invoke(app, ["run", str(leaky_config), old_flag])
    assert result.exit_code == EXIT_USAGE, result.output
    assert "No such option" in result.output


def test_check_output_enforce_json_key_replaces_the_old_report_key(leaky_config: Path):
    """AT-F1e: the report names `check_output_enforce` and no longer `post_validation_enforce`."""
    result = runner.invoke(app, ["run", str(leaky_config), "--json", "--check-output-enforce"])
    report = _json.loads(result.stdout)["report"]
    assert report["check_output_enforce"] is True
    assert "post_validation_enforce" not in report
