"""Run and report summary renderers: the text `decoy run` and `decoy report fidelity` print.

The run report sections (`--fidelity`, `--check-output`) and the `--explain-plan` plan, the
`report fidelity` renderer, the per-table lines under the run card and the warning lines both
commands share. `warning_records` builds the list the card and `run --json` both read, and
`warning_lines` renders it, so the two surfaces cannot disagree. Warnings name codes, tables,
columns and numbers only, never a cell value.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from functools import cache
from pathlib import Path
from typing import TYPE_CHECKING, Any, Protocol

import typer
from rich.markup import escape

from decoy._display import shown, shown_namespace
from decoy.ui.output import OutputMode, OutputState, emit_error
from decoy.ui.table import make_table
from decoy.ui.theme import accent, code, error, hint, info, success, warn

if TYPE_CHECKING:
    from decoy._safe_messages import SafeText

DRAW_BY_VALUE = "by value"
DRAW_BY_POSITION = "by position"


@cache
def _draw_switch_strategies() -> frozenset[str]:
    """The strategies whose `deterministic` column option picks between the two draws.

    Read from the engine's catalog, so no strategy name is written here."""
    from decoy_engine import strategy_catalog

    return frozenset(
        info.name
        for info in strategy_catalog()
        if any(option.name == "deterministic" for option in info.options)
    )


def column_draw(column: Mapping[str, Any]) -> str | None:
    """How a masked column picks its value: `by value` or `by position`.

    `column` is one column of the validated config dump, where the engine has already resolved
    an omitted `deterministic`. `code_set` in `gen` mode and a drawing `formula` draw by value;
    `code_set` in `mask` mode and a formula that names no draw function give None. `by value` means equal source values give equal output under the
    mask key; `by position` means the draw uses position (row ordinal or distinct-value rank). A strategy
    with no such choice (`hash`, `redact`, ...) has no draw and gives None.
    """
    strategy = column.get("strategy")
    # Two strategies draw by value without a `deterministic` option (engine 0.28.19): `code_set`
    # in `gen` mode, and a `formula` that names a draw function. Neither is a switch.
    config = column.get("provider_config")
    if strategy == "code_set":
        mode = config.get("mode") if isinstance(config, Mapping) else None
        return DRAW_BY_VALUE if mode == "gen" else None
    if strategy == "formula":
        from decoy_engine.expressions import formula_config_draws

        return DRAW_BY_VALUE if formula_config_draws(config) else None
    # Both shuffle modes permute existing values. Neither selects a replacement by value.
    if strategy == "shuffle" or strategy not in _draw_switch_strategies():
        return None
    keyed = column.get("deterministic") is True or column.get("allow_collisions") is True
    return DRAW_BY_VALUE if keyed else DRAW_BY_POSITION


def column_namespace(column: Mapping[str, Any]) -> str | None:
    """The column's namespace as output may show it (a fingerprint), or None when it has none."""
    namespace = column.get("namespace")
    if not namespace:
        return None
    return shown_namespace(str(namespace))


def draw_members(config: Mapping[str, Any]) -> list[dict[str, str]]:
    """The run's `draws` member: one record per drawing column of a validated config dump.

    Each record holds `table`, `column` and `draw`, plus the resolved `namespace` when the
    column has one. Names pass through the display rule, as every other listed name does."""
    records: list[dict[str, str]] = []
    for table in config.get("tables") or []:
        if not isinstance(table, Mapping) or table.get("generate_columns"):
            continue
        for col in table.get("columns") or []:
            draw = column_draw(col) if isinstance(col, Mapping) else None
            if draw is None:
                continue
            record = {
                "table": shown(str(table.get("name", "?"))),
                "column": shown(str(col.get("name", "?"))),
                "draw": draw,
            }
            namespace = column_namespace(col)
            if namespace is not None:
                record["namespace"] = namespace
            records.append(record)
    return records


def draw_fact(members: list[dict[str, str]]) -> str:
    """The run card's `Draws` value: how many columns draw by value and by position."""
    by_value = sum(1 for m in members if m["draw"] == DRAW_BY_VALUE)
    return f"{by_value} {DRAW_BY_VALUE}, {len(members) - by_value} {DRAW_BY_POSITION}"


def render_draw_lines(state, members: list[dict[str, str]]) -> None:
    """One line per drawing column under the run card, so the card names each column's draw."""
    if not members:
        return
    state.console.print()
    for m in members:
        # Names come from the config: print them as plain text, never folded.
        state.console.print(
            f"  {m['table']}.{m['column']}  {m['draw']}",
            markup=False,
            highlight=False,
            soft_wrap=True,
        )


SEED_IGNORED_MESSAGE = (
    "global_settings.seed is not used for generated tables when a master key is set; "
    "the key and --key-label decide them. Masked tables still use the seed."
)
FIDELITY_POINTER = (
    "Generated tables are not scored here. Score them with: decoy report fidelity "
    "<source.csv> <synthetic.csv> --generate"
)


def _score(value: object) -> str:
    return f"{value:.2f}" if isinstance(value, (int, float)) else "n/a"


def _name_scores(value: object) -> list[tuple[str, object]]:
    """Read the engine's joined `name=score, name=score` string (0.28.0) and the older
    `[name, score]` pairs alike."""
    items = [p for p in value.split(", ") if p] if isinstance(value, str) else (value or [])  # type: ignore[attr-defined]
    out: list[tuple[str, object]] = []
    for item in items:
        if isinstance(item, str):
            name, sep, score = item.rpartition("=")
            try:
                out.append((name, float(score)) if sep else (item, None))
            except ValueError:
                out.append((item, None))
        else:
            out.append((str(item[0]), item[1]))
    return out


def _column_names(value: object) -> list[str]:
    """The engine joins a list of names with ", " in a warning's detail (0.28.0)."""
    if isinstance(value, str):
        return [n for n in value.split(", ") if n]
    return [str(c) for c in value or []]  # type: ignore[attr-defined]


def _fidelity_message(table: object, detail: Mapping[str, Any]) -> str:
    threshold = _score(detail.get("threshold"))
    overall = _score(detail.get("overall_score"))
    if detail.get("trigger") == "column":
        below = _name_scores(detail.get("below_columns"))
        if len(below) == 1:
            name, score = below[0]
            return (
                f"table {table}: column {name} scores {_score(score)}, below "
                f"fidelity_warn_threshold {threshold} (overall {overall})"
            )
        named = ", ".join(f"{n} {_score(s)}" for n, s in below)
        return (
            f"table {table}: columns {named} score below "
            f"fidelity_warn_threshold {threshold} (overall {overall})"
        )
    text = f"table {table}: fidelity {overall} is below fidelity_warn_threshold {threshold}"
    worst = _name_scores(detail.get("worst_columns"))
    if worst:
        text += f"; lowest: {worst[0][0]} {_score(worst[0][1])}"
    return text


def _fact(value: object) -> str:
    """A detail value for the human line. A dict or list prints its size, not its contents,
    because some warnings carry per-row maps; `--json` keeps the full detail."""
    if isinstance(value, (dict, list, tuple, set, frozenset)):
        return f"<{len(value)} entries>"
    return str(value)


def _generic_message(code_: str, table: object, column: object, detail: Mapping[str, Any]) -> str:
    where = ", ".join(
        f"{label} {value}" for label, value in (("table", table), ("column", column)) if value
    )
    head = f"{code_} ({where})" if where else code_
    facts = ", ".join(f"{k}={_fact(v)}" for k, v in detail.items() if k not in ("table", "column"))
    return f"{head}: {facts}" if facts else head


def _joint_cap_message(detail: Mapping[str, Any]) -> str:
    """`fit_joint_cells_truncated`: counts and column names only, never a kept or dropped label."""
    pair = " x ".join(_column_names(detail.get("columns")))
    cap_dropped = detail.get("cap_dropped", 0)
    policy_dropped = detail.get("policy_dropped", 0)
    text = (
        f"joint {pair}: {detail.get('cell_count')} combinations, {detail.get('cells_kept')} "
        f"kept; {cap_dropped} dropped by the cell cap"
    )
    if policy_dropped:
        text += f", {policy_dropped} more were left out by the value policy"
    text += (
        f", {detail.get('other_count')} rows in all fall outside the kept ones. A parent value "
        "with no kept combination is generated from the child's overall counts."
    )
    if cap_dropped:
        text += f" Raise --joint-max-cells (at most {_max_cells()}) to keep the {cap_dropped}."
    return text


def _max_cells() -> int:
    from decoy_engine.quality.snapshot import MAX_CONTINGENCY_TOP_K

    return MAX_CONTINGENCY_TOP_K


def _parent_unseen_message(table: object, detail: Mapping[str, Any]) -> str:
    """`generation_condition_parent_unseen`: how many rows fell back, never which parent values."""
    # The engine caps how many distinct parent values it counts; past it the number is a floor.
    count = (
        f"at least {detail.get('parent_values')}"
        if detail.get("parent_values_capped")
        else f"one of {detail.get('parent_values')}"
    )
    return (
        f"table {table}, column {detail.get('column')} (condition_on "
        f"{detail.get('condition_on')}): {detail.get('rows')} of {detail.get('rows_total')} rows "
        f"({detail.get('rows_null_parent')} of them with an empty parent) had {count} "
        "parent values with no fitted combination and drew from the column's overall counts."
    )


def _group_value_empty_message(table: object, column: object, detail: Mapping[str, Any]) -> str:
    """`date_shift_group_value_empty`: how many rows had no group value."""
    rows, group_by = detail.get("rows"), detail.get("group_by")
    subject = "1 row" if rows == 1 else f"{rows} rows"
    verb = "has" if rows == 1 else "have"
    return (
        f"{subject} in table {table} {verb} no value in {group_by}, so column {column} cannot "
        "shift there with a group. A date that does shift there uses its own value. "
        f"Fill in {group_by} and run again."
    )


def _orphan_message(detail: Mapping[str, Any]) -> str:
    """`orphan_fk`: how many child rows have no parent, and what the run did with their keys."""
    rows, note = detail.get("orphan_rows"), detail.get("note")
    subject = "1 row" if rows == 1 else f"{rows} rows"
    verb = "has" if rows == 1 else "have"
    text = (
        f"{subject} in table {detail.get('child_table')} {verb} a {detail.get('child_columns')} "
        f"with no matching {detail.get('parent_columns')} in table {detail.get('parent_table')}"
    )
    return f"{text}: {note}." if note else f"{text}."


def _zip_unreadable_message(table: object, column: object, detail: Mapping[str, Any]) -> str:
    """`geo_generalize_zip_unreadable`: how many cells are not a ZIP code, never which values."""
    rows = detail.get("rows")
    subject = "1 cell" if rows == 1 else f"{rows} cells"
    verb = "is" if rows == 1 else "are"
    return (
        f"{subject} in {table}.{column} {verb} not a 5 or 9 digit ZIP code and came out "
        "empty. To keep them, store the ZIP codes as text with all their digits and run again."
    )


def warning_record(
    code_: str,
    *,
    table: str | None = None,
    column: str | None = None,
    detail: Mapping[str, Any] | None = None,
    message: str | None = None,
) -> dict[str, Any]:
    """One warning as the card and `--json` carry it: code, table, column, message, detail."""
    from decoy_engine.reasons.warning import (
        DATE_SHIFT_GROUP_VALUE_EMPTY,
        FIT_JOINT_CELLS_TRUNCATED,
        GENERATION_CONDITION_PARENT_UNSEEN,
        GENERATION_FIDELITY_BELOW_THRESHOLD,
        GEO_GENERALIZE_ZIP_UNREADABLE,
        ORPHAN_FK,
        SEED_IGNORED_WITH_MASTER_KEY,
        TEXT_MASK_SUB_FLOOR_SPAN_HANDLED,
    )

    detail = dict(detail or {})
    table = table if table is not None else detail.get("table")
    if message is None:
        if code_ == GENERATION_FIDELITY_BELOW_THRESHOLD:
            message = _fidelity_message(table, detail)
        elif code_ == FIT_JOINT_CELLS_TRUNCATED:
            message = _joint_cap_message(detail)
        elif code_ == GENERATION_CONDITION_PARENT_UNSEEN:
            message = _parent_unseen_message(table, detail)
        elif code_ == SEED_IGNORED_WITH_MASTER_KEY:
            message = SEED_IGNORED_MESSAGE
        elif code_ == DATE_SHIFT_GROUP_VALUE_EMPTY:
            message = _group_value_empty_message(table, column, detail)
        elif code_ == GEO_GENERALIZE_ZIP_UNREADABLE:
            message = _zip_unreadable_message(table, column, detail)
        elif code_ == ORPHAN_FK:
            message = _orphan_message(detail)
        elif code_ == TEXT_MASK_SUB_FLOOR_SPAN_HANDLED:
            # `by_detector` says what each `spans.<detector>` count says, so the line shows it once.
            shown = {k: v for k, v in detail.items() if not k.startswith("spans.")}
            message = _generic_message(code_, table, column, shown)
        else:
            message = _generic_message(code_, table, column, detail)
    return {"code": code_, "table": table, "column": column, "message": message, "detail": detail}


def warning_records(
    engine_warnings: Iterable[Any], cli_warnings: Iterable[Mapping[str, Any]] = ()
) -> list[dict[str, Any]]:
    """Engine `QualityWarning` entries then the CLI's own, in one list. Every entry is shown."""
    records = [warning_record(w.code, column=w.column, detail=w.detail) for w in engine_warnings]
    records.extend(
        warning_record(w["code"], **{k: v for k, v in w.items() if k != "code"})
        for w in cli_warnings
    )
    return records


def report_warning_records(report_warnings: Iterable[Any]) -> list[dict[str, Any]]:
    """Turn a quality report's `warnings` into records, one per drifted column for the drifts."""
    from decoy_engine.reasons.verification import GOF_UNAVAILABLE

    records: list[dict[str, Any]] = []
    for w in report_warnings:
        if not isinstance(w, dict):
            continue
        code_ = str(w.get("code", "?"))
        raw_detail = w.get("detail")
        detail: dict[str, Any] = raw_detail if isinstance(raw_detail, dict) else {}
        drifted = [d for d in detail.get("drifted") or [] if isinstance(d, dict)]
        if code_ == "null_drift" and drifted:
            limit = detail.get("threshold_pp")
            for d in drifted:
                text = (
                    f"column {d.get('column')}: {_pct(d.get('source_null_pct'))} empty in the "
                    f"source, {_pct(d.get('output_null_pct'))} in the output "
                    f"(limit {_limit(limit)} points)"
                )
                records.append(warning_record(code_, column=str(d.get("column")), message=text))
        elif code_ == "kind_drift" and drifted:
            for d in drifted:
                text = (
                    f"column {d.get('column')}: {d.get('source_kind')} in the source, "
                    f"{d.get('output_kind')} in the output"
                )
                records.append(warning_record(code_, column=str(d.get("column")), message=text))
        elif code_ == GOF_UNAVAILABLE and detail.get("column") is not None:
            text = (
                f"column {detail.get('column')}: {detail.get('metric')} goodness-of-fit "
                f"unavailable ({detail.get('reason')})"
            )
            records.append(warning_record(code_, column=str(detail.get("column")), message=text))
        else:
            keys = ", ".join(sorted(str(k) for k in detail))
            text = f"{code_} ({keys})" if keys else code_
            records.append(warning_record(code_, message=text))
    return records


def _pct(value: object) -> str:
    return f"{value:.1f}%" if isinstance(value, (int, float)) else "n/a"


def _limit(value: object) -> str:
    return f"{value:g}" if isinstance(value, (int, float)) else "n/a"


def warning_lines(records: Iterable[Mapping[str, Any]]) -> list[str]:
    """One line per warning record, the same sentence on every surface."""
    return [str(r["message"]) for r in records]


def render_warnings(state: Any, records: list[dict[str, Any]]) -> None:
    """Print `Warnings: N` and one line per warning (nothing when there are none)."""
    if not records:
        return
    state.console.print()
    state.console.print(warn("Warnings:"), str(len(records)))
    for line in warning_lines(records):
        # The line quotes table and column names from the config: print it as plain text.
        state.console.print("  ", line, markup=False, highlight=False)


def render_generated_fidelity_pointer(state: Any) -> None:
    """After a mixed pipeline's mask report: where generated tables get scored."""
    state.console.print(hint("  Note:"), FIDELITY_POINTER)


def render_execution_route(state, execution_plan: dict | None) -> None:
    """Render the plan `--explain-plan` prints, before any run.

    `execution_plan` holds the planner's `route`, `route_reason`, `lane`, `chunk_class`,
    `rejections` and `probe_required`. The `Route:` value is the route's run-card name, so
    the plan and the run's card read the same. This is deliberately NOT the per-column masking
    rationale `validate compile --explain` renders pre-run: a different payload, so a small
    dedicated renderer. `rejections` maps each lane the planner DECLINED to the reason.
    """
    from decoy_engine.run_result import route_name

    state.console.print()
    state.console.print(accent("Execution plan (not run)"))
    if not execution_plan:
        state.console.print(hint("  "), "no execution-route decision was recorded.")
        return
    shown = route_name(execution_plan.get("route", "?"), execution_plan.get("lane"))
    state.console.print("  Route:", code(str(shown)))
    state.console.print("  Reason:", str(execution_plan.get("route_reason", "?")))
    if execution_plan.get("lane"):
        state.console.print("  Lane:", str(execution_plan["lane"]))
    if execution_plan.get("chunk_class"):
        state.console.print("  Chunk class:", str(execution_plan["chunk_class"]))
    rejections = dict(execution_plan.get("rejections") or {})
    # Not declined: the run settles it once it has read the columns the transforms name.
    pending = rejections.pop("table_ops", None)
    if rejections:
        tbl = make_table("Lane declined", "Why")
        for lane, why in rejections.items():
            tbl.add_row(str(lane), str(why))
        state.console.print(tbl)
    if pending:
        state.console.print(
            "  Provisional: a run reads the columns the transforms name first and may run in chunks."
        )
    elif execution_plan.get("probe_required"):
        state.console.print(
            "  Provisional: a run measures memory first and may pick another route."
        )
    state.console.print(
        hint("  Note:"),
        "this is the execution ROUTE decision, not the per-column masking rationale. For that, run",
        code("decoy validate compile --explain"),
        "before the run.",
    )


def render_fidelity(state, fidelity_reports: dict | None) -> None:
    """Render the QUICK inline marginal-fidelity check (--fidelity).

    `fidelity_reports` is `quality_metrics["fidelity_reports"]`, a per-mask-table
    `quality-report/v1` block. This is a quick inline glance (letter grade +
    overall score, marginal-only); it NEVER fails the run. The fuller post-hoc
    grade is `decoy report fidelity` (plan P2-4).
    """
    state.console.print()
    state.console.print(accent("Fidelity (quick inline check)"))
    if not fidelity_reports:
        state.console.print(hint("  "), "no mask-table fidelity report was produced for this run.")
        return
    tbl = make_table("Table", "Grade", "Overall score")
    for table_name, rep in fidelity_reports.items():
        rep = rep or {}
        score = rep.get("overall_score")
        tbl.add_row(
            str(table_name),
            str(rep.get("grade", "?")),
            "n/a" if score is None else f"{score:.3f}",
        )
    state.console.print(tbl)
    state.console.print(
        hint("  Note:"),
        "a quick marginal check; a low grade does not fail the run. For the "
        "fuller post-hoc grade, run",
        code("decoy report fidelity"),
        ".",
    )


def _collision_lines(summary: Mapping[str, Any]) -> list[str]:
    """One line per `cardinality_collisions` warning: names and counts, never a value.

    A deterministic `faker` column that is not `unique` picks from a pool, so distinct source
    values can share an output. The engine reports it under `quality_warnings`.
    """
    from decoy_engine.reasons.warning import CARDINALITY_COLLISIONS

    lines: list[str] = []
    for w in summary.get("quality_warnings") or []:
        if not isinstance(w, Mapping) or w.get("code") != CARDINALITY_COLLISIONS:
            continue
        d = w.get("detail") or {}
        where = ".".join(str(part) for part in (d.get("table"), w.get("column")) if part)
        lines.append(
            f"{where}: {d.get('source_distinct')} distinct source values map to "
            f"{d.get('output_distinct')} distinct outputs ({d.get('distinct_lost')} merged, "
            f"pool_size {d.get('pool_size')}). A larger pool_size or a unique column keeps "
            "them apart."
        )
    return lines


def render_post_validation(state, qm: dict, *, enforce: bool, withheld: bool) -> None:
    """Render the post-execution validator results (--check-output[-enforce]).

    Reads `quality_metrics["failed_checks"]` (a list of `{code, message}`) and
    `["quality_summary"]` (the manifest block). Warn-only by default; under
    --check-output-enforce a non-empty `failed_checks` maps to EXIT_FINDINGS in
    the caller (the engine never fails the job -- plan P1-2).
    """
    state.console.print()
    state.console.print(accent("Post-validation"))
    failed = qm.get("failed_checks") or []
    summary = qm.get("quality_summary")
    if summary is None:
        state.console.print(hint("  "), "no post-validation summary was produced for this run.")
        return
    for line in _collision_lines(summary):
        # Table and column names come from the config: print them as plain text.
        state.console.print(warn("  warning:"), line, markup=False, highlight=False)
    if not failed:
        state.console.print(success("  All post-validation checks passed."))
        return
    tbl = make_table("Failed check", "Detail")
    for item in failed:
        item = item or {}
        tbl.add_row(str(item.get("code", "?")), str(item.get("message", "")))
    state.console.print(tbl)
    if enforce:
        state.console.print(
            warn("  enforce:"),
            f"{len(failed)} hard-failed check(s); outputs were "
            f"{'withheld' if withheld else 'written'}, exiting with findings (code 4).",
        )
    else:
        state.console.print(
            hint("  Note:"),
            f"{len(failed)} hard-failed check(s) reported; warn-only, the run still exits 0. Use",
            code("--check-output-enforce"),
            "to exit with findings.",
        )


def _rate_text(rate: float | None) -> str:
    return "n/a" if rate is None else f"{rate:.1%}"


def null_rate_pairs(
    report: dict[str, Any], src_df: Any, out_df: Any
) -> dict[str, tuple[float | None, float | None]]:
    """Source and output null rates per column, only when some column's rates differ.

    The report carries `missing_value_similarity` but not the rates behind it, so the two
    frames are profiled again and each rate comes from the engine's `snapshot_null_fraction`.
    Returns an empty map when every column scored 1 (or None), so the common case pays nothing.
    """
    columns = [c for c in report.get("marginal", {}).get("columns", []) if isinstance(c, dict)]
    if not any(
        isinstance(c.get("missing_value_similarity"), (int, float))
        and c["missing_value_similarity"] < 1
        for c in columns
    ):
        return {}
    from decoy_engine import distribution_snapshot_document
    from decoy_engine.quality import snapshot_null_fraction

    # Only the counts are read. The redacting writer is the one snapshot builder the CLI uses.
    src_cols = distribution_snapshot_document(src_df, source_label="source")["columns"]
    out_cols = distribution_snapshot_document(out_df, source_label="output")["columns"]
    return {
        str(c.get("column")): (
            snapshot_null_fraction(src_cols[c["column"]]) if c.get("column") in src_cols else None,
            snapshot_null_fraction(out_cols[c["column"]]) if c.get("column") in out_cols else None,
        )
        for c in columns
    }


_INTENDED_NOTE = (
    "Columns marked intended were masked with a strategy that replaces values, "
    "so a low score there is expected."
)


def render_residual_pii(state: Any, findings: list[Any]) -> None:
    """One row per residual-PII finding: where, which detector, how bad.

    Only the engine's fixed fields are shown. Its `message` names the detector,
    the strategy and a rate, never a cell value.
    """
    rows = [f for f in findings if isinstance(f, dict)]
    if not rows:
        return
    table = make_table(
        "Table",
        "Column",
        "Detector",
        "Severity",
        "Strategy",
        "Same as source",
        "Message",
        title="Residual PII findings",
    )
    for f in rows:
        rate = f.get("source_identity_rate")
        table.add_row(
            escape(str(f.get("table", "?"))),
            escape(str(f.get("column", "?"))),
            escape(str(f.get("detector_id", "?"))),
            str(f.get("severity", "?")),
            escape(str(f.get("configured_strategy") or "-")),
            f"{rate:.2f}" if isinstance(rate, (int, float)) else "-",
            escape(str(f.get("message", ""))),
        )
    state.console.print(table)


def render_fidelity_report(
    state: Any,
    report: dict[str, Any],
    policy_result: dict[str, Any],
    null_rates: Mapping[str, tuple[float | None, float | None]] | None = None,
) -> None:
    """Human-readable rendering of a quality-report/v1 + policy result.

    `null_rates` maps a column to its (source, output) null rate; when given, the marginal
    table gains a nulls column.
    """
    grade = report.get("grade", "unavailable")
    overall = report.get("overall_score")
    overall_str = f"{overall:.3f}" if isinstance(overall, (int, float)) else "n/a"
    verdict = policy_result.get("verdict", "pass")
    violations = policy_result.get("violations", [])

    # The engine's report-mode verdict is always "pass", even with violations
    # (strategy defaults apply with no flags), so a green PASS beside grade F
    # read as approval. Report mode names what it recorded instead.
    if policy_result.get("mode") == "report":
        if violations:
            verdict_text = info(
                f"REPORT ONLY: {len(violations)} threshold violation(s) not enforced "
                "(use --mode fail)"
            )
        else:
            verdict_text = info("REPORT ONLY (no threshold violations)")
    elif verdict == "pass":
        verdict_text = success(verdict.upper())
    elif verdict == "warn":
        verdict_text = warn(verdict.upper())
    else:
        verdict_text = error(verdict.upper())
    state.console.print(verdict_text, f"grade {grade}  overall_score {overall_str}")

    intended_columns = set(policy_result.get("intended_columns") or [])
    intended_joints = {tuple(p) for p in policy_result.get("intended_joints") or []}

    columns = report.get("marginal", {}).get("columns", [])
    if columns:
        headers = ["Column", "Comparable", "Similarity"]
        if null_rates:
            headers.append("Nulls (source/output)")
        table = make_table(*headers, title="Marginal fidelity")
        for col in columns:
            if not isinstance(col, dict):
                continue
            sim = col.get("similarity")
            sim_str = f"{sim:.3f}" if isinstance(sim, (int, float)) else "n/a"
            if col.get("column") in intended_columns:
                sim_str += " intended"
            row = [
                str(col.get("column", "?")),
                "yes" if col.get("comparable") else "no",
                sim_str,
            ]
            if null_rates:
                src_rate, out_rate = null_rates.get(str(col.get("column")), (None, None))
                row.append(f"{_rate_text(src_rate)} / {_rate_text(out_rate)}")
            table.add_row(*row)
        state.console.print(table)

    joints = report.get("pairwise", {}).get("joints", [])
    if joints:
        table = make_table("Joint", "Comparable", "Similarity", title="Pairwise fidelity")
        for j in joints:
            if not isinstance(j, dict):
                continue
            sim = j.get("similarity")
            sim_str = f"{sim:.3f}" if isinstance(sim, (int, float)) else "n/a"
            if tuple(sorted(j.get("columns", []))) in intended_joints:
                sim_str = "intended"
            table.add_row(
                "x".join(j.get("columns", [])),
                "yes" if j.get("comparable") else "no",
                sim_str,
            )
        state.console.print(table)

    if intended_columns or intended_joints:
        state.console.print(info(_INTENDED_NOTE))

    render_warnings(state, report_warning_records(report.get("warnings") or []))

    if violations:
        table = make_table("Check", "Column", "Expected", "Actual", title="Policy violations")
        for v in violations:
            table.add_row(
                str(v.get("check", "?")),
                str(v.get("column", "-")),
                str(v.get("expected", "-")),
                str(v.get("actual", "-")),
            )
        state.console.print(table)
    elif verdict == "pass":
        state.console.print(success("OK"), "no policy violations.")


class _ReportView(Protocol):
    """What `announce_report` reads of a report target (`decoy.cli.io.ReportTarget`)."""

    path: Path | None
    implicit: bool
    warning: _Fixed | None
    error: SafeText | None
    exit_code: int


class _Fixed(Protocol):
    code: str
    message: str


def announce_report(state: OutputState, target: _ReportView) -> Path | None:
    """Say how a report write ended; return the default path written, else None.

    A typed path that failed is refused (`error:` and exit 1). A default that failed gets a fixed,
    value-free warning on stderr (never under `--quiet`) and the command goes on. A default that
    was written is named in default mode only; a typed path is not announced.
    """
    if target.error is not None:
        emit_error(state, "report", target.error)
        raise typer.Exit(code=target.exit_code)
    if target.warning is not None:
        if state.mode is not OutputMode.quiet:
            line = f"{target.warning.code}: {target.warning.message}"
            state.err_console.print(warn("warning:"), line, markup=False)
        return None
    if not target.implicit or target.path is None:
        return None
    if state.mode is OutputMode.default:
        state.console.print("Report:", target.path, markup=False, soft_wrap=True)
    return target.path
