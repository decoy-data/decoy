"""Gate rules the engine does not make: config-layer refusals that read the config alone, and
one compile-layer warning that reads the compiled plan."""

from __future__ import annotations

import base64
import json
from collections.abc import Mapping, Sequence
from typing import TYPE_CHECKING, Any, cast

from decoy._display import Loc
from decoy._safe_messages import text_of
from decoy.cli.gate._layers import GateFinding

if TYPE_CHECKING:
    from decoy_engine.plan import Plan
    from decoy_engine.safe_output import SafeText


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


def fk_parents(config: Mapping[str, Any]) -> dict[tuple[str, str], tuple[str, str]]:
    """Each FK child column, and the parent column whose masking it takes."""
    return {
        (child["table"], column): (relationship["parent"]["table"], parent_column)
        for relationship in config.get("relationships") or []
        for child in relationship.get("children") or []
        for column, parent_column in zip(
            child["columns"], relationship["parent"]["columns"], strict=False
        )
    }


def group_heads_by_member(columns: Sequence[Mapping[str, Any]]) -> dict[str, Mapping[str, Any]]:
    """Each column of a coherent group, and the column that declares the group. The run draws a
    group together, so a member's own `strategy` text may never be looked up."""
    return {
        name: head
        for head in reversed(columns)  # the first declaring column wins
        if head.get("coherent_with")
        for name in (head["name"], *head["coherent_with"])
    }


def registered_strategies() -> frozenset[str]:
    """The names in the engine's public `strategy_catalog()`, the ones safe to print."""
    from decoy_engine import strategy_catalog

    return frozenset(info.name for info in strategy_catalog())


def unknown_strategy_findings(config: dict[str, Any]) -> list[GateFinding]:
    """One refusal per column whose strategy the engine does not register.

    The schema leaves `strategy` an open string and only execution looks the name up. An FK
    child takes its value from the parent, and a coherent group is drawn together, so neither is
    checked here. The name is not echoed: it is text the user typed where a value could land."""
    from decoy_engine.reasons import config as config_reasons
    from decoy_engine.safe_output import SafeText

    known = registered_strategies()
    children = fk_parents(config)
    text = cast(
        "SafeText",
        SafeText.const("unknown strategy name. See `decoy list strategies` for the names."),
    )
    findings: list[GateFinding] = []
    for table in config.get("tables") or []:
        columns = table.get("columns") or []
        grouped = group_heads_by_member(columns)
        findings.extend(
            GateFinding(
                "config",
                "error",
                str(config_reasons.MASK_UNKNOWN_STRATEGY),
                text,
                Loc.of("tables", table["name"], "columns", column["name"], "strategy"),
            )
            for column in columns
            if column["strategy"] not in known
            and column["name"] not in grouped
            and (table["name"], column["name"]) not in children
        )
    return findings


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
            or not isinstance(withheld := document.get("redacted_columns"), list)
            or spec["source_column"] not in withheld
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
