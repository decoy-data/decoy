"""The post-scan report a `decoy run` writes, and what run and `report integrity` say about it.

SCAN-ML plan 4.7 (slice C2a). With `post_scan.integrity` on, `decoy run` writes the engine's
value-free report beside the outputs (`<first target dir>/<config stem>.post-scan.json`, or
`--integrity-out`), stamped with `config_sha256`: the SHA-256 of the YAML bytes the run read,
the identity IW 4.5 matches a report to its config by. The report is a run artifact like the
outputs, so it is written through `_atomic.write_local_target` in replace mode (write a temp,
then rename over the target: the POSIX atomic-replace idiom) and a rerun replaces it.

Here too: the `load_detectors` preflight that refuses a model before any source row is read,
the `--chunked` refusal of a model post-scan (the engine's own `post_scan_model_setting` rule
and `PostScanRouteError`, so the CLI keeps no copy of the rule), the post-scan card line and
`--json` block, and the blocked-run body of run's error handler. Everything printed is names,
ids, versions, counts and paths; a finding's text and the report body never reach the terminal.

Pattern: content-addressed identity of an input by its exact bytes, as pip's `--require-hashes`
and Git do; detector provenance on every finding, as Google Cloud DLP and AWS Macie report it.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

import typer

from decoy import operands
from decoy._atomic import AtomicWriteError, WriteMode, write_local_target
from decoy._config_file import ConfigFileError, load_pipeline, read_config_bytes
from decoy._safe_messages import atomic_write_text, label_of, name_text, render
from decoy._safe_slots import name_slot, token_slot
from decoy.cli.exit_codes import EXIT_INPUT
from decoy.cli.io._layout import RunLayout, shown_path
from decoy.cli.io._run_outputs import implicit_report_path
from decoy.cli.io.delivery._report_destination import ReportDestination
from decoy.ui import records
from decoy.ui._warning_facts import share_text
from decoy.ui.output import (
    ErrorContext,
    OutputMode,
    OutputState,
    emit_error,
    error_context,
    owned_context,
    plain_record,
)
from decoy.ui.theme import warn

if TYPE_CHECKING:
    from decoy_engine.safe_output import SafeText

INTEGRITY_WRITE_FAILED = "run.integrity_write_failed"
_COUNTS = ("pass", "warning", "fail", "error")

INTEGRITY_OUT_OPTION: Any = typer.Option(
    None,
    "--integrity-out",
    help=(
        "Write the post-scan integrity report (post_scan.integrity: true) to this path, "
        "replacing any file there. Default: <first target's folder>/<config stem>.post-scan.json. "
        "Written for a blocked run too."
    ),
)


def config_sha256(data: bytes) -> str:
    """The `config_sha256` of a config: the hex SHA-256 of the exact bytes read."""
    return hashlib.sha256(data).hexdigest()


def _post_scan(config: Mapping[str, Any]) -> Mapping[str, Any] | None:
    """The validated `post_scan` block when it asks for the integrity suite, else None."""
    from decoy_engine.config import post_scan_integrity_requested

    return config["post_scan"] if post_scan_integrity_requested(config) else None


def _unavailable(exc: Any, ner_model: str) -> Any:
    """The `ModelStatus` a `ModelUnavailableError` stands for, so the gate's one fix line names
    its hint."""
    from decoy_engine import ModelStatus, classifier_status, reasons

    if exc.code == reasons.provider.CLASSIFIER_UNAVAILABLE:
        model = classifier_status().model_id
        return ModelStatus("classifier", model, False, None, None, exc.reason, exc.cause_class)
    return ModelStatus("ner", ner_model, False, None, None, exc.reason, exc.cause_class)


def load_detector_set(detectors: Any, ner_model: str) -> tuple[Any, Any]:
    """`load_detectors` for a chosen set: (detector set, None) or (None, the status of the model
    that cannot run). The refusal is returned, not raised, so no chain reaches the caller."""
    from decoy_engine import ModelUnavailableError, load_detectors

    try:
        return load_detectors(tuple(detectors), ner_model=ner_model), None
    except ModelUnavailableError as exc:
        return None, _unavailable(exc, ner_model)


def _load(post: Mapping[str, Any]) -> tuple[Any, Any]:
    """`load_detector_set` for a post-scan block."""
    from decoy_engine.detection.ner import DEFAULT_NER_MODEL

    return load_detector_set(
        post.get("detectors") or ("regex",), post.get("ner_model") or DEFAULT_NER_MODEL
    )


def pre_scan_models(config: Mapping[str, Any]) -> tuple[Any, str] | None:
    """The `(detectors, ner_model)` of a declared `pre_scan` block, or None without one."""
    from decoy_engine.config import pre_scan_requested
    from decoy_engine.detection.ner import DEFAULT_NER_MODEL

    if not pre_scan_requested(config):
        return None
    block = config["pre_scan"]
    return block.get("detectors") or ("regex",), block.get("ner_model") or DEFAULT_NER_MODEL


def preflight_detectors(config: Mapping[str, Any], *, post_scan: bool = True) -> None:
    """Load the post-scan and pre-scan models before any source is read (plan 4.1 matrix); the
    engine run reuses the loaded set from its per-process cache. A model that cannot load
    refuses through the gate's own finding: exit 1, the reason code and the fix. `post_scan=False`
    skips the post-scan block (a `--chunked` run has none: its route refusal speaks first)."""
    from decoy.cli.gate import PreRunCheckError, model_finding

    post = _post_scan(config) if post_scan else None
    if post is not None:
        _, refused = _load(post)
        if refused is not None:
            raise PreRunCheckError.from_findings([model_finding(refused)])
    pre = pre_scan_models(config)
    if pre is not None:
        _, refused = load_detector_set(*pre)
        if refused is not None:
            raise PreRunCheckError.from_findings([model_finding(refused, "pre_scan")])


def refuse_unchecked_chunked(config: Mapping[str, Any]) -> None:
    """`--chunked` runs no post-scan: refuse a model ask with the engine's route refusal."""
    from decoy_engine import PostScanRouteError
    from decoy_engine.config import post_scan_model_setting

    setting = post_scan_model_setting(config)
    if setting is not None:
        raise PostScanRouteError("chunked", setting)


def report_file(
    given: Path | None, layout: RunLayout | None, config: Mapping[str, Any], config_path: Path
) -> ReportDestination | None:
    """Where this run's report goes: `--integrity-out`, else beside the first target."""
    if given is not None:
        return ReportDestination(given, operands.integrity_out())
    first = next(iter((config.get("targets") or {}).items()), None)
    table, spec = first if first is not None else (None, None)
    raw = spec.get("path") if isinstance(spec, Mapping) else None
    if layout is None or not isinstance(table, str) or not isinstance(raw, str):
        return None
    placed = layout.place_target(raw)
    # The key is a config table name the reader validated, not text typed on the command line.
    root = layout.root_of(placed)
    scope = layout.scope() if root == "run_folder" else None
    where = operands.default_report(layout.locate(table, placed), scope)
    return ReportDestination(implicit_report_path(placed, config_path), where)


def run_report(config: Mapping[str, Any], metrics: Mapping[str, Any]) -> dict | None:
    """The report a finished run writes: only when the config asked for the integrity suite."""
    if _post_scan(config) is None:
        return None
    return engine_report(metrics)


def engine_report(metrics: Mapping[str, Any]) -> dict | None:
    """The post-scan report the engine put in a run's quality metrics, whatever the config asked."""
    from decoy_engine.verification.postmask import SCHEMA_VERSION

    # The engine exports no name for the metrics key, so the report is found by its own tag.
    reports = (m for m in metrics.values() if isinstance(m, Mapping))
    return next((dict(m) for m in reports if m.get("schema_version") == SCHEMA_VERSION), None)


def _write(
    destination: ReportDestination,
    report: Mapping[str, Any],
    sha: str | None,
    mode: WriteMode = WriteMode.REPLACE,
) -> SafeText | None:
    """Write the stamped report; the typed failure text (role and reason) when it cannot be
    written. The text names the report by its role, never by its path."""
    from decoy_engine.safe_output import SafeText

    path = destination.path
    data = json.dumps({**report, "config_sha256": sha}, indent=2).encode("utf-8")
    reason: SafeText | None = None
    try:
        # As the target writer does: a blocked run never made the first target's folder.
        path.parent.mkdir(parents=True, exist_ok=True)
        wrote = write_local_target(path, data, mode)
    except OSError as exc:
        reason = label_of(exc)
    except AtomicWriteError as exc:
        reason = atomic_write_text(exc.code, exc.errno)
    else:
        if not wrote and mode is WriteMode.CREATE_ONCE:  # a file was already there: not ours
            reason = cast("SafeText", SafeText.const("it already exists"))
    if reason is None:
        return None
    return write_failed_text(destination.location, reason)


def write_failed_text(location: operands.PublicLocation | None, reason: SafeText) -> SafeText:
    """`could not write the post-scan report (<role>): <reason>`, the one failed-write text.

    The role is the lookup kind (`integrity_out`, `default_report`, `strict_report`): a closed
    word. With no known destination the role reads `report`."""
    from decoy_engine.safe_output import SafeText

    role = "report" if location is None else location.kind
    return cast(
        "SafeText",
        SafeText.literal_template(
            "could not write the post-scan report ({role}): {reason}",
            names={"role": token_slot(operands.owned(role))},
            texts={"reason": reason},
        ),
    )


def write_run_report(
    report: Mapping[str, Any] | None,
    destination: ReportDestination | None,
    sha: str | None,
    *,
    create_only: bool = False,
) -> SafeText | None:
    """Write a finished run's report after its outputs; the failure text when it cannot be
    written. It never ends the run: `run/_flow.py` raises the typed refusal (exit 3)."""
    if report is None or destination is None:
        return None
    mode = WriteMode.CREATE_ONCE if create_only else WriteMode.REPLACE
    return _write(destination, report, sha, mode)


def _detectors(report: Mapping[str, Any]) -> list[dict[str, Any]]:
    out = []
    for run in report.get("detectors") or ():
        model = run.get("model") or {}
        out.append(
            {
                "source": run.get("source"),
                "model_id": model.get("id"),
                "model_version": model.get("version"),
            }
        )
    return out


def post_scan_record(
    report: Mapping[str, Any],
    destination: ReportDestination | None,
    *,
    restricted: bool = False,
) -> ErrorContext:
    """The `post_scan` member, classified once; both output modes project this record.

    `report` stays a nullable string. A restricted run (failed or findings) shows the exact path
    only when no part of it came from an operand; otherwise null and, for a report that was
    published, `report_location`, the lookup of that file (the default path carries the config
    stem, which is an operand). An unpublished report has neither."""
    detectors = [
        error_context(
            source=records.word(d["source"]),
            model_id=records.word(d["model_id"]),
            model_version=records.word(d["model_version"]),
        )
        for d in _detectors(report)
    ]
    counts = owned_context({operands.owned(k): int(report.get(f"{k}_count") or 0) for k in _COUNTS})
    member = error_context(detectors=detectors, counts=counts)
    if not restricted:
        member["report"] = str(destination.path.resolve()) if destination is not None else None
        return member
    # The exact path only when the lookup says no part of it is an operand (a strict side
    # report under a declared pipeline name); otherwise null and the lookup.
    exact = None if destination is None else records.exact_path(destination.location)
    member["report"] = exact
    if destination is not None and exact is None:
        member["report_location"] = records.location(destination.location)
    return member


def post_scan_members(
    report: Mapping[str, Any] | None,
    destination: ReportDestination | None,
    *,
    restricted: bool = False,
) -> dict[str, Any]:
    """The run `--json` `post_scan` member: detectors, severity counts and the report path."""
    if report is None:
        return {}
    return {"post_scan": plain_record(post_scan_record(report, destination, restricted=restricted))}


def post_scan_line(
    report: Mapping[str, Any], destination: ReportDestination | None, *, role_only: bool = False
) -> str:
    """`Post-scan: regex; ner en_core_web_sm 3.8.0. 2 warnings, 0 fail. Report: <path>`.

    `role_only` (a failed or findings run) says `written` instead of the path: the path of a
    default report carries the config name."""
    names = [
        " ".join(str(p) for p in (d["source"], d["model_id"], d["model_version"]) if p)
        for d in _detectors(report)
    ]
    warnings = int(report.get("warning_count") or 0)
    fails = int(report.get("fail_count") or 0)
    plural = "" if warnings == 1 else "s"
    if destination is None:
        where = "not written"
    else:
        where = "written" if role_only else shown_path(destination.path.resolve())
    return (
        f"Post-scan: {'; '.join(names)}. {warnings} warning{plural}, {fails} fail. Report: {where}"
    )


_SURVIVOR_LINES = 5


def _is_survivor(finding: object) -> bool:
    """The engine's survivor finding: replaced rows that still hold their source value. It is the
    failed finding that compared the source (`source_compared`) and has no source identity rate,
    which the findings of the ordinary detector scan carry when they compared it."""
    return (
        isinstance(finding, dict)
        and finding.get("severity") == "fail"
        and finding.get("source_compared") is True
        and finding.get("source_identity_rate") is None
        and isinstance(finding.get("match_rate"), (int, float))
    )


def survivor_lines(report: Mapping[str, Any]) -> list[str]:
    """One line for each column where replaced rows still hold a detected source value, with the
    engine's share (`match_rate`: hits over the covered cells that hold a value). Other failed
    findings measure detector hits in the output, so they get no such line."""
    found = [f for f in report.get("residual_pii") or () if _is_survivor(f)]
    lines = [
        f"Post-scan: table {render(name_text(str(f.get('table'))))}, column "
        f"{render(name_text(str(f.get('column'))))}: {share_text(f['match_rate'])} of the covered "
        f"cells still hold a {f.get('detector_id')} value from the source."
        for f in found[:_SURVIVOR_LINES]
    ]
    if len(found) > _SURVIVOR_LINES:
        lines.append(f"Post-scan: and {len(found) - _SURVIVOR_LINES} more such columns.")
    return lines


def print_post_scan(
    state: OutputState,
    report: Mapping[str, Any] | None,
    destination: ReportDestination | None,
    *,
    role_only: bool = False,
) -> None:
    """The run card's post-scan line, in the default output mode only."""
    if report is not None and state.mode is OutputMode.default:
        line = post_scan_line(report, destination, role_only=role_only)
        state.console.print(line, markup=False, soft_wrap=True)
        for extra in survivor_lines(report):
            state.console.print(extra, markup=False, soft_wrap=True)


def _publish_blocked(
    report: Mapping[str, Any],
    sha: str | None,
    destination: ReportDestination | None,
    side: Callable[[Callable[..., SafeText | None]], ReportDestination | None] | None,
    publish: bool,
) -> tuple[ReportDestination | None, SafeText | None]:
    """Write the report a blocked run carries: the destination that went live (None when nothing
    did) and the failure text (None when nothing failed). `publish=False` writes nothing."""
    from decoy_engine.safe_output import SafeText

    if not publish:
        return None, None
    if destination is not None and side is None:
        failed = _write(destination, report, sha)
        return (destination if failed is None else None), failed
    if side is None:
        return None, write_failed_text(None, cast("SafeText", SafeText.const("no report path")))
    # The strict route: the sink keeps the verdict beside the run folder, create-only, under its
    # own lock, and says where (or that it could not).
    attempted: list[ReportDestination] = []

    def write(where: ReportDestination, create_only: bool = False) -> SafeText | None:
        attempted.append(where)
        return write_run_report(report, where, sha, create_only=create_only)

    written = side(write)
    if written is not None:
        return written, None
    reason = cast("SafeText", SafeText.const("the report was not written"))
    return None, write_failed_text(attempted[-1].location if attempted else None, reason)


def blocked_run(
    state: OutputState,
    exc: Any,
    destination: ReportDestination | None,
    sha: str | None,
    *,
    side: Callable[[Callable[..., SafeText | None]], ReportDestination | None] | None = None,
    publish: bool = True,
) -> tuple[SafeText, str | None, ErrorContext]:
    """The blocked-run branch of run's error handler (plan 4.7): write the report the error
    carries, print the post-scan line, and return the fixed safe summary, the reason code and the
    `post_scan` record (`post_scan_record`, restricted; it names the destination that went live).
    `str(exc)` is never used: the text is the reason registry's summary. `publish=False` writes nothing and names no
    report location (a sample, whose folder is removed).

    A failed write is one warning on stderr, in `--json` too, naming the report by its role."""
    from decoy_engine import reasons
    from decoy_engine.safe_output import SafeText, safe_reason_summary

    namespace, _, code = str(getattr(exc, "reason", "")).partition(".")
    known = bool(code) and reasons.find(namespace, code) is not None
    summary = safe_reason_summary(namespace, code) if known else None
    if summary is None:
        summary = cast("SafeText", SafeText.const("The post-scan integrity check blocked the run."))
    report = dict(getattr(exc, "report", None) or {})
    written, failed = _publish_blocked(report, sha, destination, side, publish)
    if state.mode is not OutputMode.quiet:
        if state.mode is not OutputMode.json:
            line = post_scan_line(report, written, role_only=True)
            state.err_console.print(line, markup=False)
            for extra in survivor_lines(report):
                state.err_console.print(extra, markup=False)
        if failed is not None:
            state.err_console.print(
                warn("warning:"), f"{INTEGRITY_WRITE_FAILED}: {failed}", markup=False
            )
    reason = f"{namespace}.{code}" if known else None
    return summary, reason, post_scan_record(report, written, restricted=True)


# --- `decoy report integrity --config` --------------------------------------------------------


def read_report_config(path: Path) -> tuple[dict[str, Any], str]:
    """The config mapping and its `config_sha256`, from one read of its bytes."""
    data = read_config_bytes(path)
    pipeline = load_pipeline(path, text=data)
    if pipeline.unreviewed:
        raise ConfigFileError.from_problems(pipeline.unreviewed)
    return pipeline.config, config_sha256(data)


def bare_report_config() -> dict[str, Any]:
    """The minimal config `report integrity` checks with when no `--config` is given."""
    return {
        "version": 2,
        "global_settings": {"seed": 0},
        "sources": {},
        "tables": [],
        "targets": {},
        "relationships": [],
    }


def report_detectors(state: OutputState, config: Mapping[str, Any]) -> Any:
    """The config's post-scan detector set for `report integrity`, loaded before either CSV is
    read; None (regex only, today's report) when it asks for no model. A model that cannot run
    exits 1 with its reason code and the fix."""
    post = config.get("post_scan") or {}
    if all(source == "regex" for source in post.get("detectors") or ()):
        return None
    detectors, refused = _load(post)
    if refused is not None:
        from decoy_engine.safe_output import SafeText

        from decoy.cli.models import hint

        text = cast(
            "SafeText",
            SafeText.literal_template(
                "the {source} model {model} cannot run here.",
                names={
                    "source": token_slot(str(refused.source)),
                    "model": name_slot(str(refused.model_id)),
                },
            ),
        )
        emit_error(
            state,
            "report integrity",
            text,
            code=refused.reason,
            hint=hint(refused),
        )
        raise typer.Exit(code=EXIT_INPUT)
    return detectors


__all__ = [
    "INTEGRITY_OUT_OPTION",
    "INTEGRITY_WRITE_FAILED",
    "ReportDestination",
    "bare_report_config",
    "blocked_run",
    "config_sha256",
    "engine_report",
    "load_detector_set",
    "post_scan_line",
    "post_scan_members",
    "post_scan_record",
    "pre_scan_models",
    "preflight_detectors",
    "print_post_scan",
    "read_report_config",
    "refuse_unchecked_chunked",
    "report_detectors",
    "report_file",
    "run_report",
    "survivor_lines",
    "write_failed_text",
    "write_run_report",
]
