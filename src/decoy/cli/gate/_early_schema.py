"""Config refusals that are raised before any source is touched: by `decoy validate` with the other
config findings, and by `decoy run` first."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import cast

from decoy._display import Loc
from decoy.cli.gate._layers import GateFinding, schema_findings
from decoy.cli.gate._loader_text import column_place


def _early_schema_codes() -> tuple[str, ...]:
    from decoy_engine import reasons

    return (
        str(reasons.config.TARGET_SHARED_DESTINATION),
        str(reasons.config.TARGET_TABLE_UNKNOWN),
    )


def early_schema_findings(raw: object) -> list[GateFinding]:
    """The config refusals `decoy run` must raise before any source is touched, else [].

    A setting the CLI does not have yet, and two facts of the schema: two targets the
    declarations prove equal (`target_shared_destination`) and a `targets:` key that names no
    table (`target_table_unknown`). `decoy validate` reports the same codes. Run raises them
    first so both commands give the same first code, and so a `--duckdb-source` stage never
    reads a source for a config that cannot run. Any other schema refusal returns [] and keeps
    the old order: the layout check still runs before a stage reads a source.
    """
    from decoy_engine import ConfigError, PipelineValidationError, parse_pipeline_config
    from decoy_engine.config import PipelineConfigError

    if refused := quarantine_findings(raw):
        return refused
    early = _early_schema_codes()
    try:
        parse_pipeline_config(raw)
    except PipelineConfigError as refusal:
        if any(p.code in early for p in refusal.problems):
            return schema_findings(refusal, raw)
    except (PipelineValidationError, ConfigError):
        pass
    return []


def refuse_unavailable_settings(raw: object, error: type[Exception]) -> None:
    """The same refusal for a caller that raises, before it stages data or reads a source."""
    for finding in quarantine_findings(raw)[:1]:
        raise error(f"{finding.code}: {finding.text}")


def quarantine_findings(raw: object) -> list[GateFinding]:
    """One error for each column that asks to set aside the rows whose value does not fit its
    declared type (`error_policy: quarantine`). The CLI has no store for those rows yet. The
    separate `quarantine:` block is another feature and is not refused."""
    found: list[GateFinding] = []
    for t, table in enumerate(_entries(raw, "tables")):
        for c, column in enumerate(_entries(table, "columns")):
            if isinstance(column, Mapping) and column.get("error_policy") == "quarantine":
                found.append(_refused(raw, t, c))
    return found


def _entries(node: object, key: str) -> Sequence[object]:
    """The list under `key`, as any sequence: `decoy.mask` takes a Python mapping, which may hold
    tuples."""
    entries = node.get(key) if isinstance(node, Mapping) else None
    if isinstance(entries, Sequence) and not isinstance(entries, str | bytes):
        return entries
    return ()


def _refused(raw: object, table: int, column: int) -> GateFinding:
    from decoy_engine import reasons
    from decoy_engine.safe_output import SafeText

    text = SafeText.literal_template(
        "`error_policy: quarantine`{place}: setting rows aside for values that do not fit the "
        "declared type is not available yet. Use `error_policy: fail` to stop the run at such a "
        'value and write nothing, or `error_policy: "null"` to write an empty cell in its place.',
        texts={"place": column_place(["tables", table, "columns", column], raw)},
    )
    return GateFinding(
        "config",
        "error",
        str(reasons.route.PROTECTED_QUARANTINE_UNAVAILABLE),
        cast("SafeText", text),
        Loc.of("tables", table, "columns", column, "error_policy"),
    )
