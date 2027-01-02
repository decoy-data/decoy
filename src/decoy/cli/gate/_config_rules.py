"""Gate rules the engine does not make: config-layer refusals that read the config alone, and
one compile-layer warning that reads the compiled plan."""

from __future__ import annotations

import base64
import json
from collections.abc import Mapping, Sequence
from dataclasses import replace
from typing import TYPE_CHECKING, Any, cast

from decoy._display import Loc
from decoy._safe_messages import message_of, name_text, render, text_of
from decoy._text_codes import (
    CLOUD_ENDPOINT_UNSUPPORTED,
    PIPELINE_VALIDATION_ERROR,
    STATISTICAL_NUMERIC_RANGE_ONLY,
)
from decoy.cli.gate._layers import GateFinding, _exception_finding_text, schema_findings
from decoy.cli.gate._place import ConfigPlace

if TYPE_CHECKING:
    from pathlib import Path

    from decoy_engine import ExecutionResult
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


def cloud_endpoint_findings(raw: dict[str, Any], *, targets: bool = True) -> list[GateFinding]:
    """The s3 or gcs source or target that `decoy run` cannot read or write, as a finding.

    The rule and its text are the run's own check, so `decoy validate` cannot disagree.
    """
    from decoy.cli.extras import (
        UnsupportedCloudEndpointError,
        check_cloud_endpoints_supported,
    )

    try:
        check_cloud_endpoints_supported(raw, targets=targets)
    except UnsupportedCloudEndpointError as exc:
        message = cast("SafeText", message_of(exc))
        return [GateFinding("config", "error", CLOUD_ENDPOINT_UNSUPPORTED, message)]
    return []


def overwrite_findings(raw: dict[str, Any], directory: Path) -> list[GateFinding]:
    """The advice for each relative target that a run would overwrite in a fixed `--out-dir`."""
    from decoy_engine.safe_output import SafeText

    from decoy.cli.io import fixed_target_overwrites

    text = SafeText.const("Output target already exists in --out-dir and would be overwritten.")
    return [
        GateFinding(
            "config",
            "warning",
            Loc.of("target", table, "would_overwrite"),
            cast("SafeText", text),
            location,
        )
        for table, location in fixed_target_overwrites(raw, directory.resolve())
    ]


def advisory_findings(config: dict[str, Any]) -> list[GateFinding]:
    """The config-layer warnings about a config that passed every check before this one."""
    from decoy.cli.gate._expect import expect_scope_findings

    return [*expect_scope_findings(config), *derived_passthrough_findings(config)]


def derived_passthrough_findings(config: dict[str, Any]) -> list[GateFinding]:
    """One warning for each new column that is kept by `passthrough` and is made from a column
    that Decoy changes or removes. The engine decides which; `decoy run` shows its own copy."""
    from decoy_engine.config import PipelineConfigError
    from decoy_engine.safe_output import SafeText
    from decoy_engine.verification import derived_target_notices

    try:
        notices = derived_target_notices(config)
    except PipelineConfigError as refusal:  # a name that is not text, or reads as a credential
        # One with no problem list would give no finding, and `validate` would say ok.
        return schema_findings(refusal, config)
    findings: list[GateFinding] = []
    for notice in notices:
        at = ConfigPlace(table=notice.detail["table"], column=notice.column).where()
        text = SafeText.literal_template(
            "A column is kept by passthrough and is made from a column that Decoy changes or "
            "removes.{at}",
            texts={"at": cast("SafeText", at)},
        )
        findings.append(GateFinding("config", "warning", notice.code, cast("SafeText", text)))
    return findings


def refused_config_finding(error: BaseException, location: Loc | None = None) -> GateFinding:
    """The config-layer finding for an engine refusal that lists no schema problem."""
    from decoy_engine.safe_output import SafeText

    what = cast("SafeText", SafeText.const("pipeline validation failed"))
    text = _exception_finding_text(what, error)
    return GateFinding("config", "error", PIPELINE_VALIDATION_ERROR, text, location=location)


def shown_notice_names(result: ExecutionResult) -> ExecutionResult:
    """A run's result with the table and column of its derived-column notices as `validate`
    shows them. Every later reader (output, `--json`, result file, evidence) takes these."""
    from decoy_engine.reasons.warning import DERIVED_PASSTHROUGH_OF_HIDDEN

    code = str(DERIVED_PASSTHROUGH_OF_HIDDEN)
    if not any(w.code == code for w in result.warnings):
        return result
    warnings = tuple(
        replace(
            w,
            column=render(name_text(w.column)),
            detail={**w.detail, "table": render(name_text(w.detail["table"]))},
        )
        if w.code == code
        else w
        for w in result.warnings
    )
    return replace(result, warnings=warnings)


def fk_parents(config: Mapping[str, Any]) -> dict[tuple[str, str], list[tuple[str, str]]]:
    """Each FK child column, and the parent columns it is declared against, in config order."""
    parents: dict[tuple[str, str], list[tuple[str, str]]] = {}
    for relationship in config.get("relationships") or []:
        parent = relationship["parent"]
        for child in relationship.get("children") or []:
            for column, source in zip(child["columns"], parent["columns"], strict=False):
                parents.setdefault((child["table"], column), []).append((parent["table"], source))
    return parents


def composite_columns(columns: Sequence[Mapping[str, Any]]) -> set[str]:
    """The columns a composite provider draws, by the engine's `composite_` naming rule. The run
    routes them by provider, so their own `strategy` text is never looked up."""
    drawn: set[str] = set()
    for column in columns:
        if str(column.get("provider") or "").startswith("composite_"):
            drawn.update((column["name"], *(column.get("coherent_with") or ())))
    return drawn


def registered_strategies() -> frozenset[str]:
    """The names in the engine's public `strategy_catalog()`, the ones safe to print."""
    from decoy_engine import strategy_catalog

    return frozenset(info.name for info in strategy_catalog())


def unknown_strategy_findings(config: dict[str, Any]) -> list[GateFinding]:
    """One refusal per column whose strategy the engine does not register.

    The schema leaves `strategy` an open string and only execution looks the name up. An FK
    child takes its value from the parent, and a composite column is drawn by its provider, so
    neither is checked here. The name is not echoed: it is text the user typed where a value could land."""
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
        composite = composite_columns(columns)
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
            and column["name"] not in composite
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
                STATISTICAL_NUMERIC_RANGE_ONLY,
                cast(
                    "SafeText",
                    SafeText.const(
                        "the snapshot withheld this number column and kept one coarse range, so "
                        "the generated values spread evenly over it. Re-run `decoy fit "
                        "--has-header --include-values` to keep the shape (the file then holds real data)."
                    ),
                ),
                Loc.of("tables", pinned.table_name, "generate_columns", pinned.column_name),
            )
        )
    return findings
