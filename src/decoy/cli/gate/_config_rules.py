"""Gate rules the engine does not make: config-layer refusals that read the config alone, and
one compile-layer warning that reads the compiled plan."""

from __future__ import annotations

import base64
import json
from collections.abc import Mapping
from typing import TYPE_CHECKING, Any, cast

from decoy._display import Loc
from decoy._safe_messages import text_of
from decoy.cli.gate._layers import GateFinding

if TYPE_CHECKING:
    from decoy_engine.plan import Plan
    from decoy_engine.safe_output import SafeText

# Wired by the FK relationship, so it has no handler in `strategy_catalog()`.
_FK_STRATEGY = "from_parent"


def secret_ref_findings(raw: dict[str, Any]) -> list[GateFinding]:
    """The refusal for a malformed `mask_secret_ref`, by the shape rule `decoy run` applies.
    The secret is not read, and the text holds no part of the reference."""
    from decoy_engine.reasons import runtime

    from decoy import _mask_secret

    settings = raw.get("global_settings")
    ref = settings.get("mask_secret_ref") if isinstance(settings, dict) else None
    problem = None if ref is None else _mask_secret.mask_secret_ref_problem(ref)
    if problem is None:
        return []
    unknown = problem == _mask_secret.UNKNOWN_PROVIDER
    return [
        GateFinding(
            "config",
            "error",
            str(runtime.SECRET_PROVIDER_UNKNOWN if unknown else runtime.BAD_SECRET_REF),
            text_of(_mask_secret.MaskSecretFlagError(problem)),
            Loc.of("global_settings", "mask_secret_ref"),
        )
    ]


def _fk_child_columns(config: dict[str, Any]) -> set[tuple[str, str]]:
    return {
        (child["table"], column)
        for relationship in config.get("relationships") or []
        for child in relationship.get("children") or []
        for column in child.get("columns") or []
    }


def unknown_strategy_findings(config: dict[str, Any]) -> list[GateFinding]:
    """One refusal per column whose strategy the engine does not register.

    The schema leaves `strategy` an open string and only execution looks the name up. An FK
    child takes its value from the parent, so the run never looks its name up, nor does this.
    The name is not echoed: it is text the user typed where a value could land."""
    from decoy_engine import strategy_catalog
    from decoy_engine.reasons import config as config_reasons
    from decoy_engine.safe_output import SafeText

    known = {info.name for info in strategy_catalog()} | {_FK_STRATEGY}
    children = _fk_child_columns(config)
    text = cast(
        "SafeText",
        SafeText.const("unknown strategy name. See `decoy list strategies` for the names."),
    )
    return [
        GateFinding(
            "config",
            "error",
            str(config_reasons.MASK_UNKNOWN_STRATEGY),
            text,
            Loc.of("tables", table["name"], "columns", column["name"], "strategy"),
        )
        for table in config.get("tables") or []
        for column in table.get("columns") or []
        if column["strategy"] not in known and (table["name"], column["name"]) not in children
    ]


def withheld_numeric_warnings(plan: Plan) -> list[GateFinding]:
    """One warning per `statistical` column that reads a number column `fit` withheld.

    Such a column keeps one coarse range, so its draw is flat. The snapshot is the copy the
    compile pinned in the plan, so no file is read here."""
    from decoy_engine.safe_output import SafeText

    generation = getattr(plan, "generation", None)
    if generation is None:
        return []
    findings: list[GateFinding] = []
    for pinned in generation.statistical_specs:
        spec = cast("Mapping[str, Any]", pinned.spec)
        document = json.loads(
            base64.b64decode(generation.snapshots[pinned.snapshot_index].payload_b64)
        )
        if (
            spec["kind"] != "numeric"
            or not str(document.get("value_policy", "")).startswith("flagged-redacted")
            or spec["source_column"] not in (document.get("redacted_columns") or [])
        ):
            continue
        findings.append(
            GateFinding(
                "compile",
                "warning",
                "statistical_numeric_range_only",
                cast(
                    "SafeText",
                    SafeText.const(
                        "the snapshot withheld this number column and kept one coarse range, so "
                        "the generated values spread evenly over it. Re-run `decoy fit "
                        "--include-values` to keep the shape (the file then holds real data)."
                    ),
                ),
                Loc.of("tables", pinned.table_name, "generate_columns", pinned.column_name),
            )
        )
    return findings
