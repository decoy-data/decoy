"""The success tail of `decoy run`: JSON payload, summary card, report sections and the
`--check-output-enforce` exit."""

from pathlib import Path
from typing import Any

from decoy.cli import gen
from decoy.cli.io import post_scan_members, print_post_scan, shown_path
from decoy.cli.run import _deliver, _result
from decoy.cli.run._context import (
    CLEANUP_CODE,
    Disclosure,
    PlanView,
    RunContext,
    outputs_shown,
    sample_discarded,
    select_disclosure,
    shown_published,
)
from decoy.cli.run._emptied import emptied_warnings, print_warnings_and_notes, warned
from decoy.cli.run._outputs import (
    _has_kind,
    output_location,
    output_withheld,
    outputs_in_folder,
    published_members,
    restricted_entry,
    restricted_table_name,
    seed_warnings,
)
from decoy.cli.run._pre_scan import PreScanVerdictView, block_written, pre_scan_member
from decoy.cli.run._result_file import store_record
from decoy.cli.run._sink_policy import sink_unused_reason
from decoy.cli.run._unmasked import unmasked_warnings
from decoy.ui import checks as check_results
from decoy.ui import records
from decoy.ui.card import render_card, render_table_lines
from decoy.ui.output import OutputMode
from decoy.ui.progress import memory_sentence
from decoy.ui.summary import (
    draw_fact,
    draw_members,
    render_draw_lines,
    render_execution_route,
    render_fidelity,
    render_generated_fidelity_pointer,
    render_post_validation,
    render_warnings,
    warning_records,
)


def _seeding_fact(config: dict, *, keyed: bool) -> str:
    """What decided the generated tables: the master key, or the config's seed."""
    if keyed:
        return "master key and --key-label"
    seed = (config.get("global_settings") or {}).get("seed")
    return "default seed" if seed is None else f"seed {seed}"


def subset_summary_line(metrics: dict | None) -> str | None:
    """The one human line for the engine's subset record; None without a record."""
    if not metrics:
        return None
    if not metrics.get("applied"):
        return "subset: not applied (--no-subset)"
    tables = metrics["tables"].values()
    kept = sum(t["kept_rows"] for t in tables)
    source = sum(t["source_rows"] for t in tables)
    return f"subset: kept {kept} of {source} rows across {len(metrics['tables'])} tables"


def _blocking_failed(ctx: RunContext) -> bool:
    """Whether the run exits 4 (findings): see `_deliver.blocking_failed`, the one decision."""
    return _deliver.blocking_failed(ctx)


def commit_latest(ctx: RunContext) -> None:
    """Move `LATEST` and `current` to this run when the run will exit 0, and warn if it could not."""
    if ctx.layout is None:
        return
    if _blocking_failed(ctx):
        return
    for item in ctx.layout.commit_latest():
        _deliver.show_layout_warning(ctx, item)


def _where_written(ctx: RunContext, disclosure: Disclosure) -> dict:
    """The plan 7.6 `--json` members: the ledger's files and folder, project and pipeline.

    A restricted run names each file relative to its output folder and names no folder, project
    or pipeline: those carry the `--out-dir`, the project root and the config name.
    """
    if disclosure is Disclosure.RESTRICTED:
        shown = shown_published(ctx)
        outputs = [restricted_entry(ctx, t, p) for t, p in shown.items()]
        where = output_location(ctx) if outputs_in_folder(ctx, shown) else None
        exact = None if where is None else records.exact_path(where)
        return {
            **({"outputs": outputs} if outputs else {}),
            **({"output_dir": exact.plain} if exact is not None else {}),
            **({"output_location": where.lookup()} if where is not None and exact is None else {}),
            "project": None,
            "pipeline": None,
        }
    described = (
        ctx.layout.describe(ctx.given_as)
        if ctx.layout is not None
        else {"project": None, "pipeline": None}
    )
    return {**published_members(ctx), **described}


def _with_set_aside(ctx: RunContext, records: list[dict]) -> list[dict]:
    """`records` with the rows each table set aside. Unchanged when it set none aside."""
    aside = ctx._set_aside
    return [
        {**r, "quarantined_rows": aside[r["name"]]} if r["name"] in aside else r for r in records
    ]


def _tables(ctx: RunContext, disclosure: Disclosure) -> list[dict]:
    """The table records both renderers show. A restricted run shows each table and path as its
    one output entry does (`restricted_entry`), and a table with no file by its restricted name."""
    tables = _with_set_aside(ctx, _deliver.shown_tables(ctx))
    if disclosure is Disclosure.ORDINARY:
        return tables
    shown = []
    for r in tables:
        if r["path"] is None:
            shown.append({**r, "name": restricted_table_name(r["name"]), "path": None})
            continue
        entry = restricted_entry(ctx, r["name"], Path(r["path"]))
        shown.append({**r, "name": entry["table"], "path": entry["path"]})
    return shown


def _library_facts(outcome: Any, disclosure: Disclosure) -> list[tuple[str, str]]:
    """The run card's `Library` line (plan 4.16: a default write is always named). A restricted
    run names the record id only: the root is a path the user may have typed. A run that
    published no evidence has the result record alone, and the line names that."""
    if outcome is None or outcome.status == "skipped":
        return []
    if outcome.status == "failed":
        return [("Library", f"not stored ({outcome.code})")]
    shown = f"evidence {outcome.evidence[7:19]}" if outcome.evidence else f"result {outcome.result}"
    if disclosure is Disclosure.RESTRICTED:
        return [("Library", shown)]
    return [("Library", f"{shown} in {shown_path(outcome.root)}")]


def _checks(ctx: RunContext) -> dict | None:
    """The `validation` member of this run: its configured checks and their results."""
    execution = ctx._execution
    return check_results.member(None if execution is None else execution.quality_metrics)


def _pre_scan_fact(verdict: PreScanVerdictView) -> str:
    """The card's `Pre-scan` value: the status and how many columns it left unmasked. A finding
    without a column names a table that was not checked."""
    found = sum(1 for finding in verdict.findings if finding.column)
    return verdict.status if not found else f"{verdict.status} ({found} unmasked)"


def _pre_scan_worth_a_line(ctx: RunContext) -> bool:
    """A config without a `pre_scan` block says nothing on the card when nothing is found. A
    check that did not run has its line on stderr."""
    status = ctx._pre_scan.status
    return status != "not_run" and (status != "passed" or block_written(ctx))


def _generation_route(metrics: dict) -> dict | None:
    """The engine's `generation_route` block, or None when it is absent or not well formed.

    A refused block is dropped whole, so no free text reaches the card or `--json`."""
    # Mirrors the engine's `read_generation_route` until that reader is public.
    from decoy_engine import reasons

    block = metrics.get("generation_route")
    if not isinstance(block, dict) or set(block) != {"route", "declines"}:
        return None
    route, declines = block["route"], block["declines"]
    if route not in ("streamed", "resident", "legacy") or type(declines) is not list:
        return None
    clean = []
    for d in declines:
        if not isinstance(d, dict) or set(d) != {"table", "column", "code"}:
            return None
        if any(type(d[k]) is not str for k in ("table", "column", "code")):
            return None
        if not d["code"].startswith("gen_legacy_") or not reasons.is_registered(
            d["code"], ("route",)
        ):
            return None
        clean.append({"table": d["table"], "column": d["column"], "code": d["code"]})
    # Held columns keep a streamed or resident route and still list their declines, so only
    # `legacy` needs one.
    if route == "legacy" and not clean:
        return None
    return {"route": route, "declines": clean}


def _generation_fact(block: dict) -> str:
    """The card's `Generation` value: the route, and the first decline's code when there is one."""
    declines = block["declines"]
    if not declines:
        return block["route"]
    if block["route"] != "legacy":
        shown = ", ".join(f"{d['table']}.{d['column']}: {d['code']}" for d in declines[:3])
        more = f", +{len(declines) - 3} more" if len(declines) > 3 else ""
        return f"mixed: {len(declines)} whole-column ({shown}{more})"
    first = declines[0]
    more = f", +{len(declines) - 1} more" if len(declines) > 1 else ""
    return f"{block['route']} ({first['table']}.{first['column']}: {first['code']}{more})"


def _post_validation(ctx: RunContext, metrics: dict, withheld_sample: bool) -> None:
    """The post-validation block. A withheld sample shows the failed codes only."""
    if withheld_sample:
        codes = ", ".join(c["code"] for c in metrics["failed_checks"])
        ctx.state.console.print(f"Post-validation: failed checks: {codes or 'none'}", markup=False)
        return
    enforce = ctx.check_output_enforce
    render_post_validation(ctx.state, metrics, enforce=enforce, withheld=output_withheld(ctx))


def finish(ctx: RunContext, disclosure: Disclosure) -> None:
    """Render the completed run and apply the `--check-output-enforce` exit mapping.

    `disclosure` is the decision `_flow` took once, after delivery settled and before the
    notification; a run whose verdict is findings renders restricted.
    """
    # The exit integer is the document's (`_blocking_failed` decides findings, 4); it applies
    # AFTER the requested sections render and the outputs and evidence are already written.
    restricted = disclosure is Disclosure.RESTRICTED
    document = _result.build(ctx, disclosure=disclosure, blocking_failed=_blocking_failed(ctx))
    # The result record is stored before either renderer projects the library outcome, so both
    # show the final one (a run that published no evidence has only this record).
    store_record(ctx, document)
    _qm = _deliver.shown_quality(ctx)
    withheld_sample = sample_discarded(ctx)
    # A discarded sample withholds names too, like the plan and the fidelity reports.
    run_metrics = (
        {} if withheld_sample or ctx._execution is None else ctx._execution.quality_metrics
    )
    generation = _generation_route(run_metrics)
    # Names come from the config, so a run that withholds names shows no draw records either.
    draws = [] if withheld_sample else draw_members(ctx.config_dict)
    checks = _checks(ctx)
    _warnings = _all_warnings(ctx)

    if ctx.state.mode is OutputMode.json:
        payload: dict = {
            "command": "run",
            "status": "ok",
            "config": None if restricted else ctx.config_str,
            "mode": ctx.yaml_mode,
            "elapsed_s": round(ctx.elapsed, 3),
            "tables": _tables(ctx, disclosure),
            "warnings": _warnings,
            **_where_written(ctx, disclosure),
        }
        payload["resources"] = ctx._resources_record
        if ctx._pre_scan is not None:
            payload["pre_scan"] = pre_scan_member(ctx._pre_scan)
        shown_report = _deliver.shown_report(ctx)
        payload.update(post_scan_members(ctx._post_scan, shown_report, restricted=restricted))
        if checks is not None:
            payload["validation"] = checks
        if ctx.library_outcome is not None:
            payload["library"] = _result.library_member(ctx.library_outcome, restricted=restricted)
        if ctx._subset_metrics is not None:
            payload["subset"] = ctx._subset_metrics
        if ctx.notify_channels:
            payload["notify"] = ctx.notify_results
        if generation is not None:
            payload["generation_route"] = generation
        if draws:
            payload["draws"] = draws
        if ctx._native_route is not None:
            payload["native_route"] = {
                "applicable": ctx._native_route.applicable,
                "state": ctx._native_route.state,
                "label": ctx._native_route.label,
                "planned_route": ctx._native_route.planned_route,
                "transitions": list(ctx._native_route.transitions),
            }
        if ctx._report_flags:
            report: dict = {}
            if ctx.fidelity:
                report["fidelity_reports"] = _qm.get("fidelity_reports")
            if ctx.post_validation:
                report["failed_checks"] = _qm.get("failed_checks")
                if not withheld_sample:
                    report["quality_summary"] = _qm.get("quality_summary")
                report["check_output_enforce"] = ctx.check_output_enforce
            payload["report"] = report
        _result.finish(ctx, document, payload)
        return

    if ctx.state.mode is OutputMode.quiet:
        _result.finish(ctx, document)
        return

    facts = [
        *([] if restricted else [("Pipeline", ctx.config.name)]),
        ("Mode", ctx.yaml_mode),
        ("Elapsed", f"{ctx.elapsed:.2f}s"),
        ("Tables", str(len(_tables(ctx, disclosure)))),
        (
            "Rows",
            "n/a (chunked)"
            if ctx.chunked
            else str(sum(r["rows"] for r in _tables(ctx, disclosure))),
        ),
        ("Files", str(sum(1 for r in _tables(ctx, disclosure) if r["path"] is not None))),
    ]
    if ctx.layout is not None and not restricted:
        facts.extend(ctx.layout.summary_facts(outputs=outputs_shown(ctx)))
    if warned(_warnings):
        facts.append(("Warnings", str(len(warned(_warnings)))))
    if ctx._pre_scan is not None and _pre_scan_worth_a_line(ctx):
        facts.append(("Pre-scan", _pre_scan_fact(ctx._pre_scan)))
    if checks is not None:
        facts.append(("Checks", check_results.summary(checks)))
    facts.extend(_library_facts(ctx.library_outcome, disclosure))
    if ctx._native_route is not None and ctx._native_route.label:
        facts.append(("Route", ctx._native_route.label))
    if ctx._sink_fact is not None:
        facts.append(("Sink", ctx._sink_fact))
    if generation is not None:
        facts.append(("Generation", _generation_fact(generation)))
    if not restricted and _has_kind(ctx.raw_cfg, "generate_columns"):
        facts.append(("Seeding", _seeding_fact(ctx.config_dict, keyed=ctx.resolver is not None)))
    if draws:
        facts.append(("Draws", draw_fact(draws)))
    if ctx.notify_channels:
        delivered = sum(1 for r in ctx.notify_results if r["delivered"])
        facts.append(("Notify", f"{delivered}/{len(ctx.notify_results)} delivered"))

    render_card(
        ctx.state,
        command="decoy run",
        facts=facts,
        status="ok" if _deliver.completed_outcome(ctx) == "ok" else "warn",
    )

    # A sample records a subset of its own, so the line also needs the pipeline's block.
    declared = ctx.config_dict.get("subset") is not None
    subset_line = subset_summary_line(ctx._subset_metrics) if declared else None
    if subset_line is not None:
        ctx.state.console.print(subset_line, markup=False, highlight=False, soft_wrap=True)

    # S5 report sections (human mode). Rendered below the summary card so the
    # card stays the one-glance result; each is report-only and reads the
    # captured quality metrics.
    render_table_lines(
        ctx.state,
        [
            {
                **r,
                "path": r["path"]
                if restricted
                else shown_path(Path(r["path"]).resolve())
                if r["path"]
                else None,
            }
            for r in _tables(ctx, disclosure)
        ],
    )
    render_draw_lines(ctx.state, draws)
    # The cleanup record prints once, on stderr, from `execute`'s `finally`.
    print_warnings_and_notes(ctx.state, [w for w in _warnings if w["code"] != CLEANUP_CODE])
    for line in () if checks is None else check_results.detail_lines(checks):
        ctx.state.console.print(line, markup=False, highlight=False, soft_wrap=True)
    print_post_scan(ctx.state, ctx._post_scan, _deliver.shown_report(ctx), role_only=restricted)
    if ctx.fidelity and not withheld_sample:
        render_fidelity(ctx.state, _qm.get("fidelity_reports"))
        if _has_kind(ctx.raw_cfg, "generate_columns"):
            render_generated_fidelity_pointer(ctx.state)
    if ctx.post_validation:
        _post_validation(ctx, _qm, withheld_sample)

    _result.finish(ctx, document)


def plan_fields(plan: PlanView) -> dict[str, Any]:
    """The plan as `--json` and the card read it: the planner's raw `route` and `lane` stay
    apart, and nothing else of the engine's plan is shown."""
    return {
        "route": plan.route,
        "route_reason": plan.route_reason,
        "lane": plan.lane,
        "chunk_class": plan.chunk_class,
        "chunk_class_reason": plan.chunk_class_reason,
        "rejections": dict(plan.rejections),
        "probe_required": plan.probe_required,
        "memory": None if (memory := getattr(plan, "memory", None)) is None else dict(memory),
        "memory_notice_due": bool(getattr(plan, "memory_notice_due", False)),
        "memory_notice_provisional": bool(getattr(plan, "memory_notice_provisional", False)),
    }


def finish_plan(ctx: RunContext, plan: PlanView) -> None:
    """End a `--explain-plan` run: print the plan and write nothing else."""
    document = _result.plan_document(ctx)
    fields = plan_fields(plan)
    # A plan given no sink calls its memory answer provisional; for a run that passes none, that
    # is settled, and only a pending measurement is open.
    if sink_unused_reason(ctx) is not None:
        fields["memory_notice_provisional"] = fields["probe_required"]
    if ctx.state.mode is OutputMode.json:
        payload = {
            "command": "run",
            "status": "ok",
            "plan_only": True,
            "config": ctx.config_str,
            "execution_plan": fields,
        }
        _result.finish(ctx, document, payload)
        return
    if ctx.state.mode is not OutputMode.quiet:
        render_execution_route(ctx.state, fields)
        if memory := fields["memory"]:
            said = memory_sentence(memory, due=fields["memory_notice_due"])
            if fields["memory_notice_provisional"]:
                said = f"{said} This is provisional."
            ctx.state.console.print(f"  {said}", markup=False, highlight=False, soft_wrap=True)
    _result.finish(ctx, document)


def _all_warnings(ctx: RunContext) -> list:
    """The warnings of a run or a preview: the engine's, the seed's and the run's own."""
    return warning_records(
        ctx._ev_engine_warnings,
        [
            *seed_warnings(ctx.raw_cfg, key_in_effect=ctx.resolver is not None),
            *ctx._cli_warnings,
            *emptied_warnings(ctx),
            *unmasked_warnings(ctx),
        ],
    )


def finish_preview(ctx: RunContext) -> None:
    """Render a `--rows` preview: the sampled rows (or the `--json` payload) and the warnings."""
    warnings = _all_warnings(ctx)
    document = _result.build(ctx, disclosure=select_disclosure(failed=False, blocking_failed=False))
    checks = _checks(ctx)
    if ctx.state.mode is OutputMode.json:
        payload = {
            "command": "run",
            "status": "ok",
            "preview": True,
            "config": ctx.config_str,
            "tables": ctx._preview_tables,
            "warnings": warnings,
        }
        if checks is not None:
            payload["validation"] = checks
        _result.finish(ctx, document, payload)
        return
    gen.render_preview(ctx.state, ctx._preview_tables)
    if ctx.state.mode is not OutputMode.quiet:
        if checks is not None:
            ctx.state.console.print(f"Checks  {check_results.summary(checks)}", markup=False)
            for line in check_results.detail_lines(checks):
                ctx.state.console.print(line, markup=False, highlight=False, soft_wrap=True)
        render_warnings(ctx.state, warnings)
    _result.finish(ctx, document)
