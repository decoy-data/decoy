"""The pre-run gate: config, compile and preflight layers behind one entry.

`decoy validate`, `decoy ci check` and (next part) `decoy run` all call
`run_gate_on_config`, so a refusal reads the same on every route. Moved from
`cli/validate.py` (docs/plans/2026-11-06-validate-always.md, P1); the layer bodies are
the same code, plus the changes the plan lists: `GateFinding.extra`, `GateResult.checks_run`
and `.config`, the route rule, the unique-column warning and the target-overwrite
advisory living in the config layer.
"""

from __future__ import annotations

from collections.abc import Collection
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import TYPE_CHECKING, Any, NamedTuple, cast

from decoy._config_file import (
    ConfigFileError,
    ConfigProblem,
    PipelineFile,
    is_loader_code,
    load_pipeline,
)
from decoy._display import Loc, Segment
from decoy._safe_messages import (
    checked,
    label_of,
    loc_text,
    render,
    text_of,
    token_text,
)
from decoy._safe_slots import name_slot
from decoy._source_positions import Position
from decoy.cli.exit_codes import EXIT_CAPACITY, EXIT_INPUT, EXIT_OK, EXIT_WARNINGS
from decoy.cli.gate._place import config_place
from decoy.cli.gate._problem_text import compile_warning_text, problem_text
from decoy.cli.gate._validated import compile_plan, run_config_only_checks, validated_dump
from decoy.ui.output import ErrorContext, closed_context, error_context

if TYPE_CHECKING:
    from decoy_engine.config import PipelineConfigError
    from decoy_engine.safe_output import SafeText
    from decoy_engine.subset import SubsetError

    from decoy.cli.io import OutputPlacement


class GateRoute(Enum):
    """How the caller will execute the job; a fact the caller knows, not a user flag.

    CHUNKED never takes the out-of-core FK route that the capacity check prices, so a
    capacity refusal is advisory there.
    """

    PLAIN = "plain"
    CHUNKED = "chunked"


@dataclass
class GateFinding:
    """One finding in the aggregate gate report, tagged by its layer.

    layer    in {config, compile, preflight}
    severity in {error, warning}  (a passing check contributes no finding)
    """

    layer: str
    severity: str
    code: str
    # Typed text. Read it through `text`, never as a string.
    message: SafeText
    location: Loc | None = None
    # The dotted config path the engine attached, even where the direct command has never
    # surfaced it as `location`. Read by `decoy ci` only; no existing output renders it.
    logical_path: str | None = None
    # The optional extra an absent dependency needs ("ner"), so `decoy run --json` can keep
    # `error_kind: "missing_extra"`.
    extra: str | None = None
    # A value-free next step: a `.decoy` compiler suggestion ("did you mean `redact`?") or a
    # plan-refusal fix from `_plan_error_hint`, else None.
    hint: SafeText | None = None
    # Where the finding is in the pipeline file, from `PipelineFile.locate` (or the loader's own
    # problem). `None` for a finding with no place; an all-`None` `Position` is a file-level hit.
    position: Position | None = None
    # The original segments of `location`, for the line lookup only. Not shown, not compared.
    _lookup_path: tuple[Segment, ...] | None = field(default=None, repr=False, compare=False)

    def __post_init__(self) -> None:
        # The one constructor of a finding. The hint is checked here, once, so the `--json`
        # document and the human report both print a hint that passed. A source, target, table or column key can be a URL
        # with a password, so a location is built from its segments (`Loc.of`, `Loc.parse`) and a
        # plain string is refused. The raw segments stay on `_lookup_path` for the line lookup
        # and are never printed or serialized.
        if self.location is not None:
            if not isinstance(self.location, Loc):
                raise TypeError("a finding location is built with Loc.of or Loc.parse")
            if self._lookup_path is None:
                self._lookup_path = self.location.raw
        if self.hint is not None:
            self.hint = checked(self.hint, site="gate.hint")

    @property
    def lookup_text(self) -> str | None:
        """The raw location as a dotted path, for `PipelineFile.locate` only. Never print it."""
        return None if self._lookup_path is None else Loc.of(*self._lookup_path).lookup_text

    @property
    def text(self) -> str:
        """The message as plain text, after the safe-text check. The one reader of `message`."""
        return render(checked(self.message, site="gate.message"))

    @property
    def hint_text(self) -> str | None:
        """The checked hint as plain text for a sink, or `None` when the finding has none."""
        return None if self.hint is None else render(self.hint)

    @property
    def loader_position(self) -> dict[str, int] | None:
        """The position a direct `--json` document shows: only for a loader finding (`yaml.*`,
        `lang.*`, `config.variable_token`) that has a line. An engine finding keeps its dotted `location` there;
        `decoy ci` is the surface that reports a line for it."""
        place = self.position
        if place is None or place.line is None or not is_loader_code(self.code):
            return None
        fields = {
            "line": place.line,
            "column": place.column,
            "end_line": place.end_line,
            "end_column": place.end_column,
        }
        return {name: value for name, value in fields.items() if value is not None}


def finding_message(f: GateFinding, *, config_only: bool = False) -> dict[str, Any]:
    """One `messages[]` entry of a `--json` document, the one spelling `validate` and `run` share.

    `hint` and `position` appear only when the finding has them. `config_only` is the envelope
    of `validate config`, which has no layers: it leaves out `layer` and a null `location`
    (a frozen contract). The message is not capped here; `run` caps it because its refusal
    also goes to a one-line summary.
    """
    return {
        **({} if config_only else {"layer": f.layer}),
        "severity": f.severity,
        "code": f.code,
        "message": f.text,
        **({} if config_only and f.location is None else {"location": f.location}),
        **({"hint": f.hint_text} if f.hint_text else {}),
        **({"position": f.loader_position} if f.loader_position else {}),
    }


def finding_context(f: GateFinding, *, cap: int | None = None) -> ErrorContext:
    """One `messages[]` entry for an error object: `finding_message` with every field typed.

    The layer, severity and code are closed words, the message and hint are the finding's typed
    text (cut to `cap` when given), the location is rebuilt from its own segments and the
    position is a mapping of integers. Nothing here is a plain string from the command line.
    """
    message = f.message if cap is None else f.message.clipped(cap)
    entry = error_context(
        layer=token_text(f.layer),
        severity=token_text(f.severity),
        code=token_text(f.code),
        message=message,
        location=None if f.location is None else loc_text(f.location),
    )
    if f.hint is not None:
        entry["hint"] = f.hint
    position = f.loader_position
    if position:
        entry["position"] = closed_context(position)
    return entry


@dataclass(frozen=True)
class GateResult:
    """The side-effect-free outcome of the pre-run gate (no rendering, no exit).

    `decoy validate CONFIG` renders it; `decoy ci check` consumes the same value, so the
    CI wrapper cannot drift from the direct command. New fields go last, with defaults.
    """

    findings: list[GateFinding]
    ran_layers: frozenset[str]
    capacity_insufficient: bool
    # Names of the profile-free checks the config layer ran (empty when it failed).
    checks_run: tuple[str, ...] = ()
    # `PipelineConfig.model_validate(raw).model_dump()`, set only when the config layer passed.
    config: dict[str, Any] | None = None


def _plan_error_fields(error: Exception, raw: object) -> tuple[str, SafeText, str | None]:
    """(code, message, extra) for a `PlanCompileError`; `extra` is set for a missing extra."""
    from decoy.cli.extras import plan_compile_error_fields, translate_ner_unavailable

    code, message = plan_compile_error_fields(error, raw)
    translated = translate_ner_unavailable(error)
    return code, message, (translated.extra if translated is not None else None)


def _plan_error_hint(code: str) -> SafeText | None:
    """A value-free next step for a plan-compile refusal a user can fix in the config file."""
    from decoy_engine import reasons

    if code == reasons.plan.DATE_SHIFT_REQUIRES_DATE_FORMAT:
        from decoy_engine.safe_output import SafeText

        return cast(
            "SafeText",
            SafeText.const(
                "set provider_config.date_format on the date_shift column to the strptime format "
                'of its dates, for example "%Y-%m-%d".'
            ),
        )
    return None


def _loader_finding(problem: ConfigProblem) -> GateFinding:
    return GateFinding(
        "config",
        "error",
        problem.code,
        problem_text(problem),
        hint=problem.hint,
        position=problem.position,
    )


def parse_pipeline_yaml(
    config_path: Path, source_text: str | bytes | None = None
) -> tuple[PipelineFile | None, list[GateFinding]]:
    """The pipeline file, through the one config loader (YAML or `.decoy`).

    Reads `config_path` unless `source_text` is given; bytes are decoded by the loader.
    Returns `(None, findings)` when the file cannot be used: one finding per problem, carrying
    the loader's code (`yaml.not_utf8`, `yaml.parse_error`, `yaml.empty`, `yaml.not_mapping`, or
    a `lang.*` code), its text (which leads with line and column for a `.decoy` problem) and its
    position. A file that loads returns `(pipeline, mark findings)`: one `lang.unreviewed` per
    rule still marked `?`, or `[]`. The mapping is real, but a caller refuses on any finding, so
    no mark reaches a run. An `OSError` from the read passes through.
    """
    try:
        pipeline = load_pipeline(config_path, text=source_text)
    except ConfigFileError as exc:
        return None, [_loader_finding(problem) for problem in exc.problems]
    return pipeline, [_loader_finding(mark) for mark in pipeline.unreviewed]


def _placed(findings: list[GateFinding], pipeline: PipelineFile) -> list[GateFinding]:
    """`findings` with a position on each that has none, from the pipeline's own `locate`.

    The location the engine attached is a dotted config path; `locate` turns it into the line of
    the construct in the file, so the report names the file's line and not the config's key."""
    for finding in findings:
        if finding.position is None:
            finding.position = pipeline.locate(finding.logical_path or finding.lookup_text)
    return findings


def _findings_from_checks(acc: Any, layer: str) -> list[GateFinding]:
    """Map a preflight accumulator to findings: a `fail` is an error, a `warn` a warning."""
    findings: list[GateFinding] = []
    for c in acc.checks:
        if c.status == "pass":
            continue
        severity = "error" if c.status == "fail" else "warning"
        findings.append(GateFinding(layer, severity, c.code or c.name, c.message, c.location))
    return findings


def _exception_finding_text(what: SafeText, error: BaseException) -> SafeText:
    """A finding message for an exception: fixed words and its closed label, never `str(exc)`.

    Engine and library exception text can quote a source value, and a finding reaches the
    terminal, the `--json` document and the first-finding summary of a refused run.
    """
    from decoy_engine.safe_output import SafeText

    return cast(
        "SafeText",
        SafeText.literal_template(
            "{what} ({label}).", texts={"what": what, "label": label_of(error)}
        ),
    )


def schema_findings(refusal: PipelineConfigError, config: object) -> list[GateFinding]:
    """The config-layer errors for a config the engine schema refused, one per problem.

    The one construction of these findings: the gate's schema layer and
    `early_schema_findings` both call it, so `decoy run` and `decoy validate` report a
    schema refusal in one shape.
    """
    return [
        GateFinding("config", "error", p.code, problem_text(p), Loc.parse(p.location, config))
        for p in refusal.problems
    ]


def _early_schema_codes() -> tuple[str, ...]:
    from decoy_engine import reasons

    return (
        str(reasons.config.TARGET_SHARED_DESTINATION),
        str(reasons.config.TARGET_TABLE_UNKNOWN),
    )


def early_schema_findings(raw: Any) -> list[GateFinding]:
    """The schema refusal for a fault `decoy run` must raise before any source is touched, else [].

    Two cases: two targets the declarations prove equal (`target_shared_destination`) and a
    `targets:` key that names no table (`target_table_unknown`). Both are config facts, so the
    engine schema refuses them without a read, and `decoy validate` reports the same codes.
    Run raises them first so both commands give the same first code, and so a `--duckdb-source`
    stage never reads a source for a config that cannot run. Any other schema refusal returns []
    and keeps the old order: the layout check still runs before a stage reads a source.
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


def _subset_finding(layer: str, subset_error: SubsetError, raw: object) -> GateFinding:
    """The finding for a `SubsetError` from the engine split, the one conversion for both layers.

    The two edge-direction codes point at `subset.edge_directions`. The engine message
    already names the fix in every config spelling, so no hint is added here.
    """
    from decoy_engine import reasons

    from decoy.cli.gate._plan_text import plan_error_text

    direction_codes = {
        str(reasons.config.SUBSET_UNKNOWN_EDGE),
        str(reasons.config.SUBSET_DANGLING_NOT_ACKNOWLEDGED),
    }
    code = subset_error.code
    where = (
        Loc.of("subset", "edge_directions")
        if code in direction_codes
        else config_place(getattr(subset_error, "path", None), raw).location
    )
    return GateFinding(layer, "error", code, plan_error_text(subset_error, raw), location=where)


def validated_or_findings(
    raw: dict[str, Any],
) -> tuple[dict[str, Any] | None, list[GateFinding]]:
    """The schema-validated dump of `raw`, or the config-layer findings that refuse it.

    The one conversion of the engine's schema errors into gate findings; `_run_config_base`
    and the pre-admission check both go through it. Reads no file."""
    from decoy_engine import ConfigError, PipelineValidationError
    from decoy_engine.config import PipelineConfigError
    from decoy_engine.safe_output import SafeText

    try:
        return validated_dump(raw), []
    except PipelineConfigError as exc:
        return None, schema_findings(exc, raw)
    except (PipelineValidationError, ConfigError) as exc:
        return None, [
            GateFinding(
                "config",
                "error",
                "pipeline.validation_error",
                _exception_finding_text(
                    cast("SafeText", SafeText.const("pipeline validation failed")), exc
                ),
                location=config_place(getattr(exc, "path", None), raw).location,
            )
        ]


def _run_config_base(
    raw: dict[str, Any], config_path: Path, placement: OutputPlacement | None = None
) -> tuple[dict[str, Any] | None, tuple[str, ...], list[GateFinding]]:
    """The config layer: schema validation, the profile-free plan-compile checks, the
    target-overwrite advisory, the target format contradictions (`target_format_issues`, the
    same rule `decoy run` refuses on) and the project layout checks (`layout_issues`). `raw`
    is a mapping: the loader has already refused an empty or non-mapping file.

    `run_config_only_checks` is called here EXACTLY ONCE for the whole gate (F5 dedup).
    Returns `(config, checks_run, findings)`; `config` is None when the layer failed, so the
    caller short-circuits (compile and preflight both need a valid config).
    """
    from decoy_engine.plan import PlanCompileError
    from decoy_engine.safe_output import SafeText
    from decoy_engine.subset import SubsetError, split_subset_config

    validated, schema_refusals = validated_or_findings(raw)
    if validated is None:
        return None, (), schema_refusals

    try:
        checks_run = run_config_only_checks(raw, base_dir=config_path.parent, validated=validated)
    except PlanCompileError as exc:
        err_code, message, extra = _plan_error_fields(exc, raw)
        # The direct command has never carried a config-layer location (a frozen contract): the
        # place only finds the line.
        place = config_place(exc.path, raw).location
        finding = GateFinding(
            "config",
            "error",
            err_code,
            message,
            logical_path=None if place is None else place.lookup_text,
            extra=extra,
            hint=_plan_error_hint(err_code),
        )
        return None, (), [finding]

    # The subset edge check lives in the engine split. Running it here, on the validated
    # dump and before any source is read, refuses a bad `edge_directions` entry in every
    # command that calls the gate (VALIDATE-SUBSET-EDGES). This layer, not the compile
    # layer, because the compile layer skips on a `cardinality_mode: unique` column.
    try:
        split_subset_config(validated)
    except SubsetError as exc:
        return None, (), [_subset_finding("config", exc, raw)]

    from decoy.cli.io import (
        OutputPlacement,
        fixed_target_overwrites,
        target_format_issues,
    )
    from decoy.cli.preflight import _check_target_overwrite, _PreflightAccumulator

    advisory = _PreflightAccumulator()
    _check_target_overwrite(raw, advisory, config_path.parent)
    findings = _findings_from_checks(advisory, "config")
    from decoy.cli.gate._expect import expect_scope_findings

    findings.extend(expect_scope_findings(validated))
    # The route is unknown here, so only the route-free contradictions (chunked=False).
    findings.extend(
        GateFinding(
            "config", "error", i.code, i.message, location=Loc.of("targets", i.table, "format")
        )
        for i in target_format_issues(raw, chunked=False)
    )
    # Plan 3.14: the layout faults found without a write. One stops the gate here, so the
    # preflight layer never reads a source for a run that cannot place its output.
    placement = placement or OutputPlacement()
    layout = layout_findings(config_path, raw, placement)
    if layout:
        return None, (), findings + layout
    # A fixed --out-dir is overwritten in place, so each existing relative target is advised.
    if placement.kind == "fixed" and placement.directory is not None:
        findings.extend(
            GateFinding(
                "config",
                "warning",
                Loc.of("target", table, "would_overwrite"),
                cast(
                    "SafeText",
                    SafeText.const(
                        "Output target already exists in --out-dir and would be overwritten."
                    ),
                ),
                location,
            )
            for table, location in fixed_target_overwrites(raw, placement.directory.resolve())
        )
    return validated, tuple(checks_run), findings


def _run_compile_layer(
    raw: dict[str, Any],
    config_dir: Path,
    validated: dict[str, Any],
    staged: Collection[str] = (),
) -> list[GateFinding]:
    """The compile layer: a no-profile compile and its plan-compile checks,
    composed from the same helpers `validate compile --no-profile` uses (the
    unique-cardinality detector, the empty sentinel profile, `compile_plan`,
    and the H1 checks-skipped attachment). No check logic is reimplemented.

    Returns compile-layer findings (an error on a compile failure; warnings for
    any plan-compile warnings). Never raises on a compile error -- the gate runs
    all layers and aggregates rather than short-circuiting here.

    The compile gets the footer schema of each local Parquet source (`pipeline_source_facts`),
    so a typed column needs no declaration. A table in `staged` is a placeholder and gets none.
    """
    from decoy_engine import __version__ as engine_version
    from decoy_engine.plan import PlanCompileError
    from decoy_engine.safe_output import SafeText
    from decoy_engine.subset import SubsetError

    from decoy.cli.plan import (
        empty_profile_for_no_profile,
        find_first_unique_column,
    )

    findings: list[GateFinding] = []

    # A `cardinality_mode: unique` column needs profile data for the pool-capacity
    # pre-flight, which a no-profile compile cannot run, and a profiled run accepts it. So
    # the aggregate gate skips the compile for it with a warning (owner Q1);
    # `validate compile --no-profile` keeps its error.
    unique_column = find_first_unique_column(raw)
    if unique_column is not None:
        findings.append(
            GateFinding(
                "compile",
                "warning",
                "compile.needs_profile",
                cast(
                    "SafeText",
                    SafeText.literal_template(
                        "Compile check skipped: cardinality_mode: unique needs profile data "
                        "(column: tables.{table}.columns.{column}). Run `decoy validate compile CONFIG "
                        "--profile <profile.json>` to check it.",
                        names={
                            "table": name_slot(unique_column[0]),
                            "column": name_slot(unique_column[1]),
                        },
                    ),
                ),
                Loc.of("tables", unique_column[0], "columns", unique_column[1]),
            )
        )
        return findings

    try:
        # Inside the try: an unequal composite relationship raises `ValueError` here.
        profile = empty_profile_for_no_profile(raw, engine_version)
        # The compile reads the config layer's validated dump, never the raw YAML.
        plan = compile_plan(
            raw,
            profile,
            decoy_engine_version=engine_version,
            no_profile=True,
            base_dir=config_dir,
            staged=staged,
            validated=validated,
        )
    except PlanCompileError as exc:
        err_code, message, extra = _plan_error_fields(exc, raw)
        findings.append(
            GateFinding(
                "compile",
                "error",
                err_code,
                message,
                location=config_place(exc.path, raw).location,
                extra=extra,
                hint=_plan_error_hint(err_code),
            )
        )
        return findings
    except SubsetError as exc:
        # The config layer validated the block, so this is reachable only for a defect the
        # validated shape cannot rule out; it stays a finding, never a crash.
        findings.append(_subset_finding("compile", exc, raw))
        return findings
    except Exception as unexpected:  # mirrors `compile`'s own broad compile-error catch
        findings.append(
            GateFinding(
                "compile",
                "error",
                "compile_error",
                _exception_finding_text(
                    cast("SafeText", SafeText.const("compile failed")), unexpected
                ),
            )
        )
        return findings

    for _ in range(len(plan.plan_compile.warnings)):
        # The engine's warning string is not shown: it can name a value. One fixed message.
        findings.append(
            GateFinding(
                "compile",
                "warning",
                "compile_warning",
                compile_warning_text(),
            )
        )
    return findings


def _run_preflight_layer(
    raw: dict[str, Any],
    config: Path,
    route: GateRoute,
    compile_errors: frozenset[tuple[str, str | None]] = frozenset(),
    *,
    validated: dict[str, Any] | None = None,
    skip_subset: bool = False,
) -> tuple[list[GateFinding], bool]:
    """The preflight layer: source/file readiness, out-of-core-FK capacity, and native
    companion/eligibility -- the check functions `validate preflight` runs, reused as-is
    (the target-overwrite advisory lives in the config layer).

    Returns `(findings, capacity_insufficient)`. The capacity fan-in impossibility sets
    `capacity_insufficient` (the EXIT_CAPACITY precedence), except on the CHUNKED route,
    which never takes the route that check prices: there it is a warning.

    A `capacity.plan_uncompilable` FAIL whose (code, location) is in `compile_errors` repeats
    an error the compile layer already reports, so it becomes a not-checked warning. Matching
    the location too keeps a same-code failure at another config path.
    """
    from decoy.cli._sources import remote_source_names
    from decoy.cli.preflight import (
        CAPACITY_CHECK,
        PLAN_UNCOMPILABLE_CHECK,
        _check_capacity,
        _check_native,
        _check_source_files,
        _PreflightAccumulator,
    )
    from decoy.cli.preflight._text import (
        chunked_advisory,
        plan_not_compiled_note,
        remote_columns_unchecked,
    )

    acc = _PreflightAccumulator()
    # `--no-subset` reads every row, so price that: the engine's split returns a copy without
    # the block, from the validated dump; the config itself is not edited.
    capacity_raw = raw
    if skip_subset and validated is not None:
        from decoy_engine.subset import SubsetError, split_subset_config

        try:
            capacity_raw = split_subset_config(validated).run_config
        except SubsetError:
            pass  # the compile layer reports it; the estimate then says "not applicable"
    _check_source_files(raw, config.parent, acc)
    for name in remote_source_names(raw):
        acc.add_warn(
            name=Loc.of("source", name, "declared_columns"),
            code="source.declared_columns_not_checked",
            message=remote_columns_unchecked(name),
            location=Loc.of("sources", name),
        )
    _check_capacity(capacity_raw, config, acc)
    _check_native(raw, acc)

    if route is GateRoute.CHUNKED:
        for c in acc.checks:
            if c.name == CAPACITY_CHECK and c.status == "fail":
                c.status = "warn"
                if c.detail is not None:
                    c.message = chunked_advisory(c.detail)
        acc.capacity_insufficient = False
    for c in acc.checks:
        if (
            c.name == PLAN_UNCOMPILABLE_CHECK
            and c.status == "fail"
            and (c.code, c.location) in compile_errors
        ):
            c.status = "warn"
            c.code = None
            c.message = plan_not_compiled_note()
    return _findings_from_checks(acc, "preflight"), acc.capacity_insufficient


def layout_findings(
    config_path: Path, raw: Any, placement: OutputPlacement | None = None
) -> list[GateFinding]:
    """The layout faults found without a write, as the config-layer errors the gate reports.

    The one construction of these findings: the gate calls it, and `decoy run` calls it to
    refuse a layout fault before it touches any source.
    """
    from decoy.cli.io import OutputPlacement as _Placement
    from decoy.cli.io import layout_issues

    return [
        GateFinding("config", "error", refusal.code, text_of(refusal), location)
        for location, refusal in layout_issues(config_path, raw, placement or _Placement())
    ]


class StaticGate(NamedTuple):
    """The source-independent layers of the gate: config, then compile.

    `config` is None when the config layer failed (compile did not run, so `compile_findings`
    is empty)."""

    config: dict[str, Any] | None
    checks_run: tuple[str, ...]
    config_findings: list[GateFinding]
    compile_findings: list[GateFinding]

    @property
    def layers(self) -> frozenset[str]:
        return frozenset({"config"}) if self.config is None else frozenset({"config", "compile"})


def run_static_gate(
    raw: dict[str, Any],
    config_path: Path,
    placement: OutputPlacement | None = None,
    staged: Collection[str] = (),
) -> StaticGate:
    """The config layer, short-circuiting on failure, then the compile layer.

    Neither layer reads a source row. The compile layer reads the footer of each local Parquet
    source for its schema (a table in `staged` is a placeholder and is skipped), and preflight
    does the rest of the source checks, so a caller can run this before any source is staged or
    acquired. `run_gate_on_config` calls it, so there is one ordering."""
    config, checks_run, config_findings = _run_config_base(raw, config_path, placement)
    if config is None:
        return StaticGate(None, (), config_findings, [])
    return StaticGate(
        config,
        checks_run,
        config_findings,
        _run_compile_layer(raw, config_path.parent, config, staged),
    )


def run_gate_on_config(
    raw: dict[str, Any],
    config_path: Path,
    route: GateRoute = GateRoute.PLAIN,
    placement: OutputPlacement | None = None,
    *,
    skip_subset: bool = False,
) -> GateResult:
    """Config + compile + preflight on an already-parsed YAML value, short-circuiting after a
    failed config layer. `config_path` names the YAML; `placement` says where relative outputs
    land (project placement when None). `skip_subset` (`--no-subset`) prices the capacity
    estimate on the config without its `subset:` block, as the run will read it."""
    static = run_static_gate(raw, config_path, placement)
    config, checks_run = static.config, static.checks_run
    config_findings, compile_findings = static.config_findings, static.compile_findings
    if config is None:
        return GateResult(config_findings, frozenset({"config"}), False)
    compile_errors = frozenset(
        (f.code, f.location) for f in compile_findings if f.severity == "error"
    )
    preflight_findings, capacity_insufficient = _run_preflight_layer(
        raw, config_path, route, compile_errors, validated=config, skip_subset=skip_subset
    )
    from decoy.cli.gate._models import post_scan_model_findings

    preflight_findings += post_scan_model_findings(config)
    return GateResult(
        config_findings + compile_findings + preflight_findings,
        frozenset({"config", "compile", "preflight"}),
        capacity_insufficient,
        checks_run,
        config,
    )


def _config_layer_with_marks(
    pipeline: PipelineFile, config: Path, marks: list[GateFinding]
) -> GateResult:
    """The config layer's findings, then one `lang.unreviewed` per mark, and no later layer.

    A marked rule is unchecked, so the config does not pass and compile and preflight do not
    run. The marks come last, after every schema finding, so a reader fixes the file's real
    problems first and reviews the rules after."""
    _, _, findings = _run_config_base(pipeline.config, config)
    return GateResult([*_placed(findings, pipeline), *marks], frozenset({"config"}), False)


def run_config_gate(config: Path, source_text: str | None = None) -> GateResult:
    """Config layer only (YAML + schema + profile-free plan-compile checks)."""
    pipeline, held = parse_pipeline_yaml(config, source_text)
    if pipeline is None:
        return GateResult(held, frozenset({"config"}), False)
    if held:
        return _config_layer_with_marks(pipeline, config, held)
    validated, checks_run, findings = _run_config_base(pipeline.config, config)
    return GateResult(
        _placed(findings, pipeline), frozenset({"config"}), False, checks_run, validated
    )


def run_gate(config: Path, source_text: str | None = None) -> GateResult:
    """Config + compile + preflight, short-circuiting after a failed config layer."""
    pipeline, held = parse_pipeline_yaml(config, source_text)
    if pipeline is None:
        return GateResult(held, frozenset({"config"}), False)
    if held:
        return _config_layer_with_marks(pipeline, config, held)
    result = run_gate_on_config(pipeline.config, config)
    _placed(result.findings, pipeline)
    return result


def gate_exit_code(result: GateResult, fail_on_warning: bool) -> int:
    """Exit-code precedence (highest first): capacity, any error, blocking warning, ok (the
    order of `exit_codes.PRECEDENCE` restricted to the codes a gate can return)."""
    if result.capacity_insufficient:
        # A hard capacity FAIL always exits EXIT_CAPACITY, outranking a co-occurring
        # compile failure (both appear in the report).
        return EXIT_CAPACITY
    if any(f.severity == "error" for f in result.findings):
        return EXIT_INPUT
    if fail_on_warning and any(f.severity == "warning" for f in result.findings):
        return EXIT_WARNINGS
    return EXIT_OK
