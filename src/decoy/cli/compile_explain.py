"""`decoy validate compile [--explain]` -- compile a pipeline recipe, run the
plan-compile checks, and optionally explain the resulting plan or write the
frozen plan artifact.

Without --explain: compile the config, run the plan-compile checks, and report
pass/fail. Exit 0 when all checks pass; exit EXIT_INPUT on a compile error.

With --explain: same compilation, then render per-column declared strategy and
params, the table execution order, and the rationale for each decision.

Profile selection (absorbed from the retired top-level `plan` command, S2):
  --no-profile (default, matching the old `compile`): compile without source
  data; the profile-dependent checks land in plan_compile.checks_skipped.
  --profile <profile.json>: load a pre-computed Profile and run ALL plan-compile
  checks, including the profile-dependent ones.

With --output <path> [--format yaml|json], also write the frozen plan artifact
to disk (the old top-level `plan` command). The H1 (no check in both checks_passed
and checks_skipped) and H2 (--no-profile is incompatible with
cardinality_mode: unique) honesty guards come from `decoy.cli.plan` and are
reused verbatim here.

HONESTY: this command explains the decisions that were explicitly declared in the
pipeline config and what the compile checks verified. It does NOT guarantee:
  - the chosen strategy is appropriate for the actual data in the source file
  - all PII is covered or masked correctly
  - the output is safe to share

Use `decoy scan` to inspect the source data before writing a pipeline,
and `decoy validate config` for schema-only config validation.

Reuses the engine's compile_plan path. Does NOT reimplement compilation.
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, cast

import typer

from decoy._atomic import AtomicWriteError, WriteMode, write_local_target
from decoy._config_file import ConfigFileError, config_refusal, load_config_mapping
from decoy._display import Loc, shown, shown_items
from decoy._safe_messages import (
    FallbackText,
    atomic_write_text,
    checked,
    failure_text,
    loc_text,
    name_text,
    render,
    token_text,
)
from decoy._safe_slots import path_slot
from decoy.cli import gen
from decoy.cli.exit_codes import EXIT_INPUT, EXIT_RUNTIME, exit_code_for
from decoy.cli.io import pipeline_argument, resolve_pipeline
from decoy.cli.lang import keep_note
from decoy.ui.output import OutputMode, emit_error, emit_json, error_context, setup_output
from decoy.ui.summary import column_draw, column_namespace
from decoy.ui.table import make_table
from decoy.ui.theme import accent, code, error, hint, success, warn

_COMPILE_EPILOG = """\
Examples:

  decoy validate compile pipeline.yaml
    Compile a recipe and show pass/fail for all compile checks (--no-profile).

  decoy validate compile pipeline.yaml --explain
    Compile a recipe and show per-column declared strategy, params, and rationale.

  decoy validate compile pipeline.yaml --profile profile.json
    Load a pre-computed Profile and run ALL plan-compile checks (none skipped).

  decoy validate compile pipeline.yaml --output plan.yaml
    Also write the frozen plan artifact to plan.yaml (YAML; use --format json for JSON).

  decoy validate compile pipeline.yaml --explain --json
    Same as --explain but as structured JSON for scripting or CI.

  decoy validate compile pipeline.yaml --explain --quiet
    Silent compile; exit code 0 = all checks passed.

HONESTY: compile --explain explains decisions declared in the config and what the
compiler verified. It does not guarantee the strategy is correct for the data,
that all PII is covered, or that the output is safe to share.

See also: decoy validate, decoy validate config, decoy scan.
"""

# Rationale templates: strategies come from explicit user declarations in the
# config. The engine does NOT auto-assign strategies (the old FORECAST recommender
# was retired in the V1 scan rework, 2026-05-30). The compile checks then VERIFY
# the declared config (provider exists, namespaces consistent, etc.) but do not
# change any decisions.
_RATIONALE_DECLARED = "declared in pipeline config"
_RATIONALE_NONE = "no strategy declared"

if TYPE_CHECKING:
    from decoy._safe_messages import SafeText


def compile(
    config: str = pipeline_argument(
        help="Path or name of the pipeline file (.yaml or .decoy) to compile."
    ),
    explain: bool = typer.Option(
        False,
        "--explain",
        help=(
            "Explain the compiled plan: per-column declared strategy, params, "
            "execution order, and rationale. Without this flag, only the compile "
            "pass/fail summary is shown."
        ),
    ),
    profile_path: Path | None = typer.Option(
        None,
        "--profile",
        exists=True,
        dir_okay=False,
        readable=True,
        help=(
            "Path to a pre-computed Profile JSON file. Runs ALL plan-compile "
            "checks, including the profile-dependent ones. Without it, "
            "--no-profile mode is used (profile-dependent checks are skipped)."
        ),
    ),
    no_profile: bool = typer.Option(
        False,
        "--no-profile",
        help=(
            "Compile without source data (the default). Profile-dependent checks "
            "land in plan_compile.checks_skipped. Incompatible with --profile."
        ),
    ),
    out: Path | None = typer.Option(
        None,
        "--output",
        "-o",
        help="Also write the frozen plan artifact to this path (absorbs the old `plan` command).",
    ),
    out_format: str = typer.Option(
        "yaml",
        "--format",
        help="On-disk format for the --output artifact: yaml (default) or json.",
    ),
    json_: bool = typer.Option(
        False,
        "--json",
        help="Emit structured JSON instead of the styled table output.",
    ),
    quiet: bool = typer.Option(
        False,
        "--quiet",
        "-q",
        help="Suppress stdout. Errors still go to stderr; exit code carries success or failure.",
    ),
    verbose: bool = typer.Option(
        False, "--verbose", "-v", help="Enable debug-level CLI logs on stderr."
    ),
) -> None:
    """Compile a pipeline config and run plan-compile checks.

    Use --explain to see per-column strategy, params, and rationale for each
    compile decision. Without --explain, shows a compact pass/fail summary.
    Use --profile to run the profile-dependent checks, and --output to also
    write the frozen plan artifact (the folded `plan` behavior).

    HONESTY: compile explains what is in the config and what the compiler
    verified. It does not guarantee correctness, PII coverage, or safety.
    """
    # Profile-fold helpers live in cli/plan.py (the retired `plan` command's
    # reusable write/H1/H2 helpers); import them rather than reimplement (S2).
    from decoy.cli.plan import (
        empty_profile_for_no_profile,
        find_first_unique_column,
        render_plan_artifact,
    )

    state = setup_output(json_, quiet, verbose)
    config_path = resolve_pipeline(config, state, "validate compile").yaml

    if out_format not in ("yaml", "json"):
        _simple_error(state, config_path, _text_format())
        raise typer.Exit(code=EXIT_INPUT)

    try:
        raw = load_config_mapping(config_path)
    except (ConfigFileError, OSError) as exc:
        refusal = config_refusal(exc)
        _simple_error(state, config_path, refusal["message"], code=refusal["code"])
        raise typer.Exit(code=exit_code_for(exc))

    # `compile_plan` takes the raw mapping and never runs the schema. Refuse best_effort delivery
    # first: the profile read and the no-profile unique-column check below would otherwise win
    # and report a different error for the same config.
    from decoy_engine import PipelineValidationError
    from decoy_engine.config import refuse_unreleased_delivery

    from decoy.cli.gate._place import config_place

    try:
        refuse_unreleased_delivery(raw)
    except PipelineValidationError as exc:
        _simple_error(
            state,
            config_path,
            failure_text(exc),
            code=exc.code,
            location=config_place(exc.path, raw).location,
        )
        raise typer.Exit(code=EXIT_INPUT)

    # `compile_plan` takes the raw mapping and never runs the schema, so without this check a
    # config that run and validate refuse would compile cleanly and could write `--output`.
    from decoy.cli.gate import early_schema_findings

    shared = early_schema_findings(raw)
    if shared:
        _simple_error(state, config_path, _findings_text(shared), code=shared[0].code)
        raise typer.Exit(code=EXIT_INPUT)

    from decoy_engine import __version__ as engine_version
    from decoy_engine.profile import profile_from_json

    from decoy.cli.gate import compile_plan, unknown_strategy_findings, validated_dump

    # Resolve the profile. --profile loads a pre-computed Profile and runs the
    # full check set; otherwise no-profile mode (the default) uses the empty
    # sentinel profile and records the profile-dependent checks as skipped.
    use_profile = profile_path is not None
    if use_profile:
        try:
            profile = profile_from_json(profile_path.read_text(encoding="utf-8"))
        except (ValueError, KeyError, TypeError, AttributeError, IndexError) as exc:
            _simple_error(state, config_path, _text_profile_unparsed(profile_path))
            raise typer.Exit(code=EXIT_INPUT) from exc
    else:
        # H2 (reused from cli/plan.py): --no-profile cannot run the
        # pool-capacity pre-flight, so a cardinality_mode: unique column would
        # ship a plan whose runtime fails unpredictably. Hard-error here.
        unique_column = find_first_unique_column(raw)
        if unique_column is not None:
            _simple_error(
                state, config_path, _text_no_profile_unique(unique_column[0], unique_column[1])
            )
            raise typer.Exit(code=EXIT_INPUT)
        profile = None

    # Compile: validate config, run plan-compile checks. no_profile=True in the
    # no-profile branch makes the ENGINE emit its own honest checks_skipped set
    # (basic_uniqueness_pre_flight, pool_capacity_pre_flight,
    # null_bearing_int_unsupported, when_string_output_on_numeric_unsupported) and
    # keep structural checks like fk_plan_ordering in checks_passed. We do not
    # hand-maintain a parallel skip list (it drifts from the engine's contract).
    try:
        if profile is None:
            # Inside the try: an unequal composite relationship raises here.
            profile = empty_profile_for_no_profile(raw, engine_version)
        # The wrapper validates the config, splits off a `subset:` block (the run applies it)
        # and compiles the validated dump, so a schema error is shown like any compile error.
        validated = validated_dump(raw)
        plan = compile_plan(
            raw,
            profile,
            decoy_engine_version=engine_version,
            no_profile=not use_profile,
            base_dir=config_path.parent,
            validated=validated,
        )
    except Exception as exc:
        _compile_error(state, config_path, exc, raw)
        raise typer.Exit(code=EXIT_INPUT)

    unknown = unknown_strategy_findings(validated)
    if unknown:
        _simple_error(state, config_path, _findings_text(unknown), code=unknown[0].code)
        raise typer.Exit(code=EXIT_INPUT)

    # --output: also write the frozen plan artifact (absorbs the old `plan` command).
    if out is not None:
        try:
            write_local_target(
                out,
                render_plan_artifact(plan, out_format).encode("utf-8"),
                WriteMode.REPLACE,
            )
        except AtomicWriteError as exc:
            _simple_error(state, config_path, _text_artifact_not_written(exc))
            raise typer.Exit(code=EXIT_RUNTIME)

    # Extract per-column info from the validated dump, so values show as the engine
    # read them (a `vault: "false"` string is Boolean false), not as the raw YAML had them.
    tables_info = _extract_tables_info(validated)
    generation = gen.generation_info(raw)
    checks_passed = list(plan.plan_compile.checks_passed)
    checks_skipped = list(plan.plan_compile.checks_skipped)
    warning_count = len(plan.plan_compile.warnings)
    relationships = _shown_relationships(validated)

    if state.mode is OutputMode.json:
        payload: dict = {
            "command": "validate compile",
            "status": "ok",
            "config": str(config),
            "engine_version": plan.engine_version,
            "pipeline_config_hash": plan.pipeline_config_hash,
            "compile_checks": {
                "passed": checks_passed,
                "skipped": checks_skipped,
                "warning_count": warning_count,
            },
        }
        if out is not None:
            payload["artifact"] = {"path": str(out), "format": out_format}
        if relationships:
            payload["relationships"] = relationships
        if explain:
            payload["tables"] = tables_info
            payload["ordering"] = [
                {"table": shown(n.table), "columns": [shown(c) for c in n.columns]}
                for n in plan.ordering
            ]
            if generation is not None:
                payload["generation"] = _shown_generation(generation)
            payload["honesty_note"] = (
                "Strategies are declared in the pipeline config by the user. "
                "compile --explain verifies those declarations; it does not "
                "guarantee the strategy is correct for the data or that all PII "
                "is covered. Use decoy scan to inspect source data."
            )
        emit_json(state, payload)
        return

    if state.mode is OutputMode.quiet:
        return

    # Human-readable output.
    state.console.print(accent(f"Compile: {config_path.name}"))
    state.console.print()

    _render_relationships(state, relationships)
    if explain:
        _render_explain(state, tables_info, plan, generation)
    else:
        _render_summary(state, checks_passed, checks_skipped, warning_count)

    if out is not None:
        state.console.print(hint("Wrote plan artifact:"), code(str(out)))


def _simple_error(
    state,
    config: Path,
    msg: SafeText | FallbackText,
    *,
    code: str | None = None,
    location: Loc | None = None,
) -> None:
    """Render a usage error in the compile command's envelope / console style.

    The config path is not echoed; a location is the finding's own segments."""
    context = None if location is None else error_context(location=loc_text(location))
    emit_error(state, "validate compile", msg, code=code, context=context)


def _compile_error(state, config: Path, exc: Exception, raw: object) -> None:
    """Render a compile error to the appropriate output stream."""
    # Import lazily to keep startup fast.
    err_code: str | None = None
    from decoy_engine import DecoyError
    from decoy_engine.config import PipelineConfigError
    from decoy_engine.plan import PlanCompileError

    from decoy.cli.gate._place import config_place
    from decoy.cli.gate._plan_text import plan_error_text
    from decoy.ui.output import is_reason_code

    if isinstance(exc, PlanCompileError):
        # Shared with run/validate/preflight/plan: a spaCy-missing NER
        # failure must name decoy-cli's own [ner] extra, not the
        # engine's decoy-engine[ner] install line.
        from decoy.cli.extras import plan_compile_error_fields

        err_code, message = plan_compile_error_fields(exc, raw)
        msg = (
            f"[{err_code}] {config_place(exc.path, raw).location or '<global>'}: {render(message)}"
        )
    elif isinstance(exc, PipelineConfigError):
        # The schema runs first, so a schema error lands here. Its problems name fields and
        # codes, the same lines `validate` prints for them.
        from decoy.cli.gate import schema_findings

        # No top-level `code`: a schema failure is not a coded refusal in the JSON document.
        msg = "\n".join(
            f"{f.location or '(root)'}: {f.text} [{f.code}]" for f in schema_findings(exc, raw)
        )
    else:
        # An engine error shows its typed text or catalog summary; any other class, its label.
        # Never `str(exc)`. A coded engine error also shows its code, as a plan error does.
        msg = render(failure_text(exc))
        shown = getattr(exc, "code", None)
        if isinstance(exc, DecoyError) and is_reason_code(shown):
            msg = f"[{shown}] {render(plan_error_text(exc, raw))}"

    from decoy.ui.output import OutputMode

    if state.mode is OutputMode.json:
        payload: dict = {
            "command": "validate compile",
            "status": "error",
            "error": msg,
        }
        if err_code is not None:
            payload["code"] = err_code
        emit_json(state, payload)
    else:
        # markup=False: msg starts with a bracketed error code and can carry
        # an install line such as `pip install decoy-cli[ner]`; Rich would
        # parse both as unknown style tags and drop them.
        state.err_console.print(error("error:"), msg, markup=False)
        state.err_console.print(
            " ",
            hint("hint:"),
            "run",
            code("decoy validate config <config>"),
            "for full validation.",
        )


def _extract_tables_info(raw: dict) -> list[dict]:
    """Extract per-table, per-column info from the raw (or validated) config dict.

    Each table has a name and columns. Each column has: name, strategy, provider,
    cardinality_mode, deterministic, draw (`by value`, `by position`, or None), namespace, vault,
    keep (what a `keep` option means for the strategy, or None) and rationale. The rationale
    separates a declared strategy from none; Decoy does not assign strategies.
    """
    tables = raw.get("tables") or []
    result = []
    for table in tables:
        if not isinstance(table, dict):
            continue
        if table.get("generate_columns") and not table.get("columns"):
            continue  # a generate table is shown by the generation section
        tname = shown(str(table.get("name", "?")))
        columns = table.get("columns") or []
        col_records = []
        for col in columns:
            if not isinstance(col, dict):
                continue
            declared = str(col.get("strategy") or "none")
            strategy = shown(declared)
            rationale = _RATIONALE_DECLARED if declared != "none" else _RATIONALE_NONE
            col_records.append(
                {
                    "name": shown(str(col.get("name", "?"))),
                    "strategy": strategy,
                    "provider": col.get("provider"),
                    "cardinality_mode": col.get("cardinality_mode"),
                    "deterministic": col.get("deterministic", False),
                    "draw": column_draw(col),
                    "namespace": column_namespace(col),
                    "vault": col.get("vault", False),
                    "keep": keep_note(col, columns, shown),
                    "coherent_with": [shown(str(c)) for c in col.get("coherent_with") or []],
                    "rationale": rationale,
                }
            )
        result.append({"name": tname, "columns": col_records})
    return result


def _shown_generation(info: dict | None) -> dict | None:
    """`generation_info` with each table, column and parent name through the display rule."""
    if info is None:
        return None
    return {
        **info,
        "tables": [
            {
                **t,
                "name": shown(str(t["name"])),
                "columns": [{**c, "name": shown(str(c["name"]))} for c in t["columns"]],
            }
            for t in info["tables"]
        ],
        "references": [
            {
                **r,
                **{
                    k: shown(str(r[k]))
                    for k in ("table", "column", "reference_table", "reference_column")
                },
            }
            for r in info["references"]
        ],
        "order": [
            {**n, "table": shown(str(n["table"])), "parents": [shown(str(p)) for p in n["parents"]]}
            for n in info["order"]
        ],
    }


def _shown_relationships(config: dict) -> list[dict]:
    """Each declared relationship's parent, children and orphan policy, names display-safe."""

    def end(side: dict) -> dict:
        return {
            "table": shown(str(side["table"])),
            "columns": [shown(str(c)) for c in side["columns"]],
        }

    return [
        {
            "parent": end(relationship["parent"]),
            "children": [end(child) for child in relationship["children"]],
            "orphan_policy": str(relationship["orphan_policy"].value)
            if hasattr(relationship["orphan_policy"], "value")
            else str(relationship["orphan_policy"]),
        }
        for relationship in config.get("relationships") or []
    ]


def _render_relationships(state, relationships: list[dict]) -> None:
    """One line per parent and child pair: `parent(columns) -> child(columns)`."""
    if not relationships:
        return
    state.console.print(accent("Relationships:"))
    for relationship in relationships:
        parent = relationship["parent"]
        for child in relationship["children"]:
            line = (
                f"  {parent['table']}({', '.join(parent['columns'])}) -> "
                f"{child['table']}({', '.join(child['columns'])})  "
                f"orphans: {relationship['orphan_policy']}"
            )
            state.console.print(line, markup=False, highlight=False, soft_wrap=True)
    state.console.print()


def _render_explain(state, tables_info: list[dict], plan, generation: dict | None) -> None:
    """Render the per-column explain view."""
    for table_info in tables_info:
        state.console.print(accent(f"Table: {table_info['name']}"))
        table = make_table("Column", "Strategy", "Provider", "Cardinality", "Vault", "Rationale")
        for col in table_info["columns"]:
            table.add_row(
                col["name"],
                col["strategy"],
                col["provider"] or "",
                col["cardinality_mode"] or "default",
                "yes" if col["vault"] else "no",
                col["rationale"],
            )
        state.console.print(table)
        # A line per column, not a table column: the table is already tight at 80 columns.
        for col in table_info["columns"]:
            keep = (
                col["keep"] and f"keeps {', '.join(col['keep']['names'])}: {col['keep']['meaning']}"
            )
            for note in filter(None, (col["draw"], keep)):
                line = f"  {col['name']}  {note}"
                state.console.print(line, markup=False, highlight=False, soft_wrap=True)
        state.console.print()

    if generation is not None:
        _render_generation(state, generation)

    # Execution ordering (if the planner produced one).
    if plan.ordering:
        state.console.print(accent("Execution order:"))
        order_table = make_table("Step", "Table", "Columns")
        for i, node in enumerate(plan.ordering, 1):
            order_table.add_row(str(i), shown(node.table), shown_items(list(node.columns)))
        state.console.print(order_table)
        state.console.print()
    elif generation is None:
        state.console.print(
            hint("Ordering:"),
            "tables execute in config declaration order (no FK dependencies detected).",
        )
        state.console.print()

    # Compile checks summary.
    _render_checks(state, plan)

    # Honesty notice.
    state.console.print(
        hint("Note:"),
        "compile --explain explains declarations in the config. "
        "It does not guarantee the strategy is correct for the data, "
        "that all PII is covered, or that the output is safe to share. "
        "Use",
        code("decoy scan"),
        "to inspect source data first.",
    )


def _render_generation(state, generation: dict) -> None:
    """The generate tables, their references and the order they are built in."""
    for table_info in generation["tables"]:
        name = table_info["name"]
        state.console.print(
            accent(f"Generate table: {shown(str(name))}"), f"({table_info['rows']} rows)"
        )
        # Keyed by the original names: two columns that both display as `<withheld>` must not
        # share a row. `shown` is applied only when a row is printed.
        refs = {
            (r["table"], r["column"]): (
                f"{shown(str(r['reference_table']))}.{shown(str(r['reference_column']))}"
            )
            for r in generation["references"]
        }
        table = make_table("Column", "Type", "References")
        for col in table_info["columns"]:
            table.add_row(shown(str(col["name"])), col["type"], refs.get((name, col["name"]), ""))
        state.console.print(table)
        state.console.print()
    state.console.print(accent("Generation order:"), "parents are built first.")
    order_table = make_table("Step", "Table", "Parents")
    for i, node in enumerate(generation["order"], 1):
        order_table.add_row(
            str(i), shown(str(node["table"])), shown_items([str(p) for p in node["parents"]]) or "-"
        )
    state.console.print(order_table)
    state.console.print()


def _render_summary(
    state, checks_passed: list[str], checks_skipped: list[str], warning_count: int
) -> None:
    """Render a compact compile pass/fail summary."""
    state.console.print(
        success("Compile OK."),
        f"{len(checks_passed)} checks passed,",
        f"{len(checks_skipped)} skipped (--no-profile).",
    )
    _render_warnings(state, warning_count)
    state.console.print()
    state.console.print(
        hint("Tip:"),
        "add",
        code("--explain"),
        "to see per-column strategy and rationale.",
    )


def _render_checks(state, plan) -> None:
    """Render the compile checks section."""
    checks_passed = list(plan.plan_compile.checks_passed)
    checks_skipped = list(plan.plan_compile.checks_skipped)
    warning_count = len(plan.plan_compile.warnings)

    state.console.print(
        accent(
            f"Compile checks: {len(checks_passed)} passed, "
            f"{len(checks_skipped)} skipped (no-profile mode)."
        )
    )
    tbl = make_table("Check", "Result")
    for c in checks_passed:
        tbl.add_row(c, "pass")
    for c in checks_skipped:
        tbl.add_row(c, "skipped")
    state.console.print(tbl)
    _render_warnings(state, warning_count)
    state.console.print()


def _render_warnings(state, count: int) -> None:
    """One fixed line per warning. The engine's warning text can name a group or a column."""
    from decoy.cli.gate import compile_warning_text

    for _ in range(count):
        state.console.print(warn("warning:"), render(compile_warning_text()))


COMPILE_EPILOG = _COMPILE_EPILOG


def _text_format() -> SafeText:
    from decoy_engine.safe_output import SafeText

    return cast("SafeText", SafeText.const("--format must be one of yaml, json."))


def _text_profile_unparsed(path: Path) -> SafeText:
    from decoy_engine.safe_output import SafeText

    return cast(
        "SafeText",
        SafeText.literal_template(
            "--profile {path} did not parse as a Profile JSON.", paths={"path": path_slot(path)}
        ),
    )


def _text_no_profile_unique(table: str, column: str) -> SafeText:
    from decoy_engine.safe_output import SafeText

    return cast(
        "SafeText",
        SafeText.literal_template(
            "--no-profile is incompatible with cardinality_mode: unique (offending column: "
            "tables.{table}.columns.{column}). The basic_uniqueness_pre_flight check requires "
            "profile data; pass --profile <profile.json>, or remove the unique cardinality_mode.",
            texts={"table": name_text(table), "column": name_text(column)},
        ),
    )


def _text_artifact_not_written(exc: AtomicWriteError) -> SafeText:
    from decoy_engine.safe_output import SafeText

    return cast(
        "SafeText",
        SafeText.literal_template(
            "could not write the plan artifact: {reason}",
            texts={"reason": atomic_write_text(exc.code, exc.errno)},
        ),
    )


def _findings_text(findings) -> SafeText:
    """The early schema findings as typed lines, `<place>: <text> [<code>]`, one per line."""
    from decoy_engine.safe_output import SafeText

    out: SafeText | None = None
    for f in findings:
        line = checked(f.message, site="cli.compile_explain")
        if f.location is not None:
            line = cast(
                "SafeText",
                SafeText.literal_template(
                    "{place}: {text}", texts={"place": loc_text(f.location), "text": line}
                ),
            )
        line = cast(
            "SafeText",
            SafeText.literal_template(
                "{text} [{code}]", texts={"text": line, "code": token_text(f.code)}
            ),
        )
        out = (
            line
            if out is None
            else cast(
                "SafeText",
                SafeText.literal_template("{head}\n{tail}", texts={"head": out, "tail": line}),
            )
        )
    return cast("SafeText", out)
