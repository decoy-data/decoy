"""`decoy validate preflight` -- local file, source, and schema readiness checks (SP-17).

`preflight` helps catch common problems BEFORE running a pipeline. It performs
local checks that do not require the engine to execute the full pipeline.

What preflight checks (honest framing)
--------------------------------------
1. YAML syntax, schema and profile-free config logic.
2. Project-layout output paths (the same refusals as `decoy validate`).
3. Source file existence and readability.
4. Existing output targets (advisory).
5. Out-of-core-FK capacity and generated-output floor (hard refusals exit EXIT_CAPACITY).
6. Native companion health.

What preflight does NOT check
------------------------------
* Platform preflight conditions such as secrets, RBAC, schedules, and network targets.
* Engine run-time constraints beyond the out-of-core-FK capacity check above
  (provider capacity, null-bearing integer distributions) -- these require a
  profile pass during the run.
* Vault or secret access, network connectivity, or successful engine execution.

OOM checker v1 (docs/plans/2026-07-24-oom-checker-cli-v1.md): the capacity
check is an "OOC-FK engine-gate capacity checker", NOT a whole-job OOM
guarantee. `decoy run` fully loads every source into memory BEFORE it calls
the engine, so an ingestion `MemoryError` or OS OOM-kill happens before this
gate ever runs -- this check does not cover that. A "capacity: OK" here means
only that no hard impossibility was found. The build-floor estimate is
ADVISORY: when the predicted relation-build floor exceeds its cap, the check
reports a WARNING with a recommended size and the job still proceeds
(`--fail-on-warning` turns that warning into a nonzero exit). Two hard
capacity refusals exit EXIT_CAPACITY: a fan-in impossibility (more co-live
DuckDB joiners than the budget can seat), and generate tables whose resident
output cannot fit the machine's memory (`generation_budget_exceeded`, GEN-STRICT
row 24k). A config with a non-file source skips the estimate, so a generate floor
refusal exits 5 only at `decoy run`. A missing or unreadable source file
fails first (exit 1), so the exit 5 needs readable sources.

Do NOT describe the output of this command as "platform parity." Preflight
here is a local file/source/schema readiness gate. The spec (cli-first-
capability-guide.md lines 99-100) is explicit: frame this as FILE / SOURCE /
SCHEMA checks. Platform preflight is a different product.

The same engine primitives (PipelineConfig.model_validate,
run_config_only_checks) are used for steps 1-3; this keeps both commands
in sync on what "structurally valid" means without literally reusing the
validate command's code path.
"""

from __future__ import annotations

# Names the single-file module bound, kept importable from the package. Re-bound with the
# redundant alias so a wildcard import and `from decoy.cli.preflight import X` still work.
from dataclasses import dataclass as dataclass
from dataclasses import field as field
from pathlib import Path as Path
from typing import Any as Any

import typer
from rich.text import Text as Text

from decoy._config_file import ConfigFileError, config_refusal, load_config_mapping
from decoy.cli.exit_codes import EXIT_CAPACITY, EXIT_INPUT, EXIT_WARNINGS, exit_code_for
from decoy.cli.gate import capacity_codes as capacity_codes
from decoy.cli.io import pipeline_argument, resolve_pipeline
from decoy.cli.preflight import _text
from decoy.cli.preflight._capacity import _check_capacity, _check_memory
from decoy.cli.preflight._checks import _check_native, _check_source_files, _check_target_overwrite
from decoy.cli.preflight._render import _emit_preflight_result
from decoy.cli.preflight._result import CAPACITY_CHECK as CAPACITY_CHECK
from decoy.cli.preflight._result import PLAN_UNCOMPILABLE_CHECK as PLAN_UNCOMPILABLE_CHECK
from decoy.cli.preflight._result import _PreflightAccumulator
from decoy.ui.output import OutputMode as OutputMode
from decoy.ui.output import emit_json as emit_json
from decoy.ui.output import setup_output
from decoy.ui.theme import code as code
from decoy.ui.theme import error as error
from decoy.ui.theme import hint as hint
from decoy.ui.theme import success as success
from decoy.ui.theme import warn as warn

# Patches of the four checks belong on `decoy.cli.preflight` (this package): the command below and
# `decoy.cli.gate` both read them from here at call time, so one patch reaches both routes.

_PREFLIGHT_EPILOG = """\
Examples:

  decoy validate preflight pipeline.yaml
    Run local readiness checks: YAML validity, schema, and source file existence.

  decoy validate preflight pipeline.yaml --local
    Same as above (--local is the explicit form; all checks are local by default).

  decoy validate preflight pipeline.yaml --json
    Emit a structured JSON result with per-check findings.

  decoy validate preflight pipeline.yaml --fail-on-warning
    Exit non-zero when advisory warnings fire (e.g. output already exists).

What preflight checks:
  - YAML syntax and schema (same as `decoy validate`)
  - Source file existence and readability
  - Target overwrite risk (advisory warning)
  - Out-of-core-FK memory capacity (v1; build-floor is advisory, a fan-in
    impossibility exits EXIT_CAPACITY -- see: decoy explain exit-codes)
  - Generated tables whose output cannot fit memory (exit EXIT_CAPACITY)
  - Native companion health -- see: decoy explain native

What preflight does NOT check:
  - Platform server-side conditions (secrets, RBAC, schedules, network targets)
  - Engine run-time constraints beyond out-of-core-FK capacity (row counts,
    provider limits)
  - The ingestion peak `decoy run` pays before the engine's capacity gate runs
    (out of the v1 capacity check's scope)
  - Data validity or masking quality
  - Vault or secrets accessibility

See also: decoy validate, decoy run, decoy report verify, decoy explain exit-codes.
"""


# ---------------------------------------------------------------------------
# Main command
# ---------------------------------------------------------------------------


def preflight(
    config: str = pipeline_argument(help="Pipeline file (.yaml or .decoy), or its name, to check."),
    local: bool = typer.Option(
        False,
        "--local",
        help=(
            "Explicit local mode (all checks are local by default; "
            "this flag makes the intent explicit in scripts)."
        ),
    ),
    json_: bool = typer.Option(
        False,
        "--json",
        help="Emit a structured JSON result on stdout.",
    ),
    quiet: bool = typer.Option(
        False,
        "--quiet",
        "-q",
        help="Suppress stdout. Errors still go to stderr; exit code carries the result.",
    ),
    verbose: bool = typer.Option(
        False,
        "--verbose",
        "-v",
        help="Enable debug-level CLI logs on stderr.",
    ),
    fail_on_warning: bool = typer.Option(
        False,
        "--fail-on-warning",
        help="Exit non-zero when any advisory warning fires.",
    ),
) -> None:
    """Local pre-run readiness checks for a pipeline config.

    Checks file existence, file readability, YAML syntax, schema validity,
    and (v1) the engine's out-of-core-FK memory feasibility. The build-floor
    estimate is advisory: an over-budget prediction reports a WARNING with a
    recommended size, not a refusal (`--fail-on-warning` makes it exit
    nonzero). A fan-in impossibility, and generated tables whose output
    cannot fit the machine's memory, exit EXIT_CAPACITY (see `decoy explain
    exit-codes`), distinct from a config problem (EXIT_INPUT). Reports
    findings as pass/warn/fail with structured output available via --json.

    This is a LOCAL check only. It does NOT check platform server-side
    conditions, most engine run-time constraints, data quality, vault
    access, secrets availability, or network connectivity. The capacity
    check does not cover the ingestion peak `decoy run` pays before the
    engine's gate runs. Use `decoy validate` for pure schema-only checks; use
    this command when you want to confirm source files are present and check
    the job's capacity feasibility before starting a run.
    """
    state = setup_output(json_, quiet, verbose)
    config_path = resolve_pipeline(config, state, "validate preflight").yaml
    config_str = str(config)
    acc = _PreflightAccumulator()

    from decoy_engine import (
        ConfigError,
        PipelineConfigError,
        PipelineValidationError,
        PlanCompileError,
    )

    from decoy._display import Loc
    from decoy._safe_messages import failure_text
    from decoy.cli.gate import quarantine_findings, run_config_only_checks, validated_dump
    from decoy.cli.gate._layers import problem_text
    from decoy.cli.gate._place import config_place

    # -- Step 1: YAML parse ---------------------------------------------------
    try:
        raw = load_config_mapping(config_path)
    except (ConfigFileError, OSError) as exc:
        refusal_text, reason = config_refusal(exc).values()  # reason is None for an OSError
        acc.add_fail(name=reason or "config.unreadable", message=refusal_text)
        _emit_preflight_result(state, acc, config_str, fail_on_warning)
        raise typer.Exit(code=exit_code_for(exc))

    acc.add_pass(name="yaml.syntax", message=_text.yaml_valid())

    if refused := quarantine_findings(raw):
        for finding in refused:
            acc.add_fail(
                name="config.policy",
                message=finding.message,
                location=finding.location,
                code=finding.code,
            )
        _emit_preflight_result(state, acc, config_str, fail_on_warning)
        raise typer.Exit(code=EXIT_INPUT)

    # -- Step 2: Schema validation --------------------------------------------
    try:
        validated = validated_dump(raw)
        acc.add_pass(name="schema.valid", message=_text.schema_valid())
    except PipelineConfigError as exc:
        for problem in exc.problems:
            acc.add_fail(
                name="schema.field",
                message=problem_text(problem),
                location=Loc.parse(problem.location, raw),
                code=problem.code,
            )
        _emit_preflight_result(state, acc, config_str, fail_on_warning)
        raise typer.Exit(code=EXIT_INPUT)
    except (PipelineValidationError, ConfigError) as exc:
        acc.add_fail(
            name="schema.validation_error",
            message=failure_text(exc),
            location=config_place(getattr(exc, "path", None), raw).location,
        )
        _emit_preflight_result(state, acc, config_str, fail_on_warning)
        raise typer.Exit(code=EXIT_INPUT)

    # -- Step 3: Profile-free plan-compile checks ----------------------------
    try:
        run_config_only_checks(raw, base_dir=config_path.parent, validated=validated)
        acc.add_pass(name="config.plan_checks", message=_text.plan_checks_passed())
    except PlanCompileError as exc:
        # Rewrite ner_spacy_not_installed to decoy-cli's own [ner] extra;
        # see plan_compile_error_fields's docstring for why every
        # PlanCompileError display site goes through it.
        from decoy.cli.extras import plan_compile_error_fields

        code, message = plan_compile_error_fields(exc, raw)
        acc.add_fail(name=f"config.{code}", message=message)
        _emit_preflight_result(state, acc, config_str, fail_on_warning)
        raise typer.Exit(code=EXIT_INPUT)

    # -- Step 3b: Project-layout checks --------------------------------------
    from decoy.cli.io import layout_failures

    for code, layout_text, location in layout_failures(config_path, raw):
        acc.add_fail(name=code, message=layout_text, location=location, code=code)
    if acc.has_failures:
        _emit_preflight_result(state, acc, config_str, fail_on_warning)
        raise typer.Exit(code=EXIT_INPUT)

    # -- Step 4: Source file checks ------------------------------------------
    _check_source_files(raw, config_path.parent, acc)

    # -- Step 5: Target overwrite advisory -----------------------------------
    _check_target_overwrite(raw, acc, config_path.parent)

    _check_capacity(raw, config_path, acc)  # Step 6: capacity (OOM checker v1), then memory
    _check_memory(raw, config_path.parent, acc)

    # -- Step 7: Native companion health (Phase 3.1) ----
    _check_native(raw, acc)

    # -- Emit and exit --------------------------------------------------------
    _emit_preflight_result(state, acc, config_str, fail_on_warning)

    # T7: INSUFFICIENT capacity exits EXIT_CAPACITY, checked BEFORE the
    # generic has_failures path so it is never masked as a plain EXIT_INPUT
    # config problem -- a distinct, machine-detectable "needs more memory"
    # result up front, before a run starts.
    if acc.capacity_insufficient:
        raise typer.Exit(code=EXIT_CAPACITY)
    if acc.has_failures:
        raise typer.Exit(code=EXIT_INPUT)
    if fail_on_warning and acc.has_warnings:
        raise typer.Exit(code=EXIT_WARNINGS)


PREFLIGHT_EPILOG = _PREFLIGHT_EPILOG
