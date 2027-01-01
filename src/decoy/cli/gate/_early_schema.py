"""Config refusals that are raised before any source is touched: by `decoy validate` with the other
config findings, and by `decoy run` first."""

from __future__ import annotations

from typing import Any

from decoy.cli.gate._layers import GateFinding, schema_findings


def _early_schema_codes() -> tuple[str, ...]:
    from decoy_engine import reasons

    return (
        str(reasons.config.TARGET_SHARED_DESTINATION),
        str(reasons.config.TARGET_TABLE_UNKNOWN),
    )


def early_schema_findings(raw: Any) -> list[GateFinding]:
    """The config refusals `decoy run` must raise before any source is touched, else [].

    Two facts of the schema: two targets the
    declarations prove equal (`target_shared_destination`) and a `targets:` key that names no
    table (`target_table_unknown`). `decoy validate` reports the same codes. Run raises them
    first so both commands give the same first code, and so a `--duckdb-source` stage never
    reads a source for a config that cannot run. Any other schema refusal returns [] and keeps
    the old order: the layout check still runs before a stage reads a source.
    """
    from decoy_engine import ConfigError, PipelineValidationError, parse_pipeline_config
    from decoy_engine.config import PipelineConfigError

    early = _early_schema_codes()
    try:
        parse_pipeline_config(raw)
    except PipelineConfigError as refusal:
        if any(p.code in early for p in refusal.problems):
            return schema_findings(refusal, raw)
    except (PipelineValidationError, ConfigError):
        pass
    return []
