"""The pre-run gate shared by `decoy validate`, `decoy ci check` and `decoy run`."""

from decoy.cli.gate._config_rules import (
    composite_columns,
    fk_parents,
    registered_strategies,
    shown_notice_names,
    unknown_strategy_findings,
)
from decoy.cli.gate._consent import consent_codes, consent_columns
from decoy.cli.gate._early_schema import (
    early_schema_findings,
    quarantine_findings,
    refuse_unavailable_settings,
)
from decoy.cli.gate._layers import (
    GateFinding,
    GateResult,
    GateRoute,
    gate_exit_code,
    layout_findings,
    parse_pipeline_yaml,
    run_config_gate,
    run_gate,
    run_gate_on_config,
    schema_findings,
)
from decoy.cli.gate._messages import counted_warning, finding_message, is_advice
from decoy.cli.gate._models import model_finding
from decoy.cli.gate._plan_text import aggregate_fix
from decoy.cli.gate._problem_text import (
    compile_warning_text,
    config_failure_text,
    problem_text,
    schema_refusal_text,
)
from decoy.cli.gate._run import (
    ERROR_TEXT_CAP,
    PreRunCheckError,
    cap_error_text,
    capacity_codes,
    check_before_run,
    check_config_before_admit,
    check_endpoints_before_admit,
    check_static_before_acquire,
)
from decoy.cli.gate._source_refusal import (
    declared_columns_refused,
    refusal_summary,
    source_file_refusal,
)
from decoy.cli.gate._source_text import source_line
from decoy.cli.gate._validated import compile_plan, run_config_only_checks, validated_dump

__all__ = [
    "ERROR_TEXT_CAP",
    "GateFinding",
    "GateResult",
    "GateRoute",
    "PreRunCheckError",
    "aggregate_fix",
    "cap_error_text",
    "capacity_codes",
    "check_before_run",
    "check_config_before_admit",
    "check_endpoints_before_admit",
    "check_static_before_acquire",
    "compile_plan",
    "compile_warning_text",
    "composite_columns",
    "config_failure_text",
    "consent_codes",
    "consent_columns",
    "counted_warning",
    "declared_columns_refused",
    "early_schema_findings",
    "finding_message",
    "fk_parents",
    "gate_exit_code",
    "is_advice",
    "layout_findings",
    "model_finding",
    "parse_pipeline_yaml",
    "problem_text",
    "quarantine_findings",
    "refusal_summary",
    "refuse_unavailable_settings",
    "registered_strategies",
    "run_config_gate",
    "run_config_only_checks",
    "run_gate",
    "run_gate_on_config",
    "schema_findings",
    "schema_refusal_text",
    "shown_notice_names",
    "source_file_refusal",
    "source_line",
    "unknown_strategy_findings",
    "validated_dump",
]
