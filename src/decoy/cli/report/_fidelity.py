"""``decoy report fidelity``: distribution fidelity between a source and an output."""

from __future__ import annotations

import json as _json
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

import typer

from decoy._config_file import ConfigFileError, config_refusal, load_config_mapping
from decoy._safe_messages import label_of, own_text, path_text
from decoy._safe_slots import path_slot
from decoy._yaml_errors import typed_yaml_error
from decoy.cli._sources import (
    ReportSourceError,
    gate_report_source,
    read_report_source,
)
from decoy.cli.exit_codes import EXIT_FINDINGS, EXIT_INPUT, exit_code_for
from decoy.cli.gate import config_failure_text
from decoy.cli.gen import parse_joint_pairs
from decoy.cli.io import (
    Phrase,
    pipeline_option,
    refuse_output_on_input,
    report_dest,
    resolve_pipeline,
)
from decoy.cli.report._shared import _write_out
from decoy.operands import TABLE_NAME_REFUSED, operand_refused, operand_text
from decoy.ui.output import (
    OutputMode,
    OutputState,
    emit_error,
    emit_json,
    setup_output,
)
from decoy.ui.summary import (
    null_rate_pairs,
    render_fidelity_report,
)

if TYPE_CHECKING:
    from decoy._safe_messages import FallbackText, SafeText

# Grade -> minimum overall_score, mirroring the engine's own grade thresholds
# (decoy_engine.quality.report._GRADE_THRESHOLDS: A >= 0.95, B >= 0.85,
# C >= 0.70, D >= 0.50). Moved verbatim with the `fidelity` body from
# validate.py (S4b): the engine maps score -> grade but exposes no reverse
# (grade -> score) helper, so `--min-grade` needs its own copy of the table.
_GRADE_MIN_SCORE: dict[str, float] = {"A": 0.95, "B": 0.85, "C": 0.70, "D": 0.50}


_FIDELITY_EPILOG = """\
Examples:

  decoy report fidelity source.csv output.csv
    Recompute distribution fidelity between a pre-mask source and its
    masked output. Report mode (record only): always exits 0.

  decoy report fidelity source.csv output.csv --config pipeline.yaml
    Pass the pipeline config so intentional loss (hash, bucketize, ...)
    is not flagged as accidental drift.

  decoy report fidelity source.csv synthetic.csv --generate
    Row counts are expected to differ (synthetic generation, not masking).

  decoy report fidelity source.csv output.csv --mode fail --min-grade B
    Exit non-zero (EXIT_FINDINGS) when the overall grade falls below B.

  decoy report fidelity source.csv output.csv --joint state,tier --json
    Include a (state, tier) joint fidelity score; emit the full
    quality-report/v1 + policy JSON.

  decoy report fidelity source.csv output.csv --output report.json
    Also write the full report + policy verdict to disk.

Exit codes: 0 pass (or warn without --fail-on-warning); 4 EXIT_FINDINGS
when the policy verdict is fail, or warn with --fail-on-warning set;
1 EXIT_INPUT for an unreadable CSV or a bad --joint, --min-grade or --mode
value; 2 for an unknown flag or a value that is not a number. A column the
output lacks is a warning in the report, not bad input.

See also: decoy report integrity, decoy fit, decoy run.
"""


def _config_parse_text(pipeline_config: str, exc: Exception, raw: object) -> SafeText:
    """`could not parse --config <path>: <cause>`, the cause as the engine's typed text."""
    from decoy_engine.safe_output import SafeText

    return cast(
        "SafeText",
        SafeText.literal_template(
            "could not parse --config {path}: {cause}",
            paths={"path": path_slot(pipeline_config)},
            texts={"cause": config_failure_text(exc, raw)},
        ),
    )


def _read_failure_text(path: Path, exc: Exception, *, is_source: bool) -> SafeText:
    """`could not read <path>: <label>.` The path goes through the path rule; one it refuses gives
    a fixed line that names the operand (source or output) instead. The label is the exception's
    class, never its text."""
    from decoy_engine.safe_output import SafeText

    shown = path_text(path)
    label = label_of(exc)
    if shown is not None:
        return cast(
            "SafeText",
            SafeText.literal_template(
                "could not read {path}: {label}.", texts={"path": shown, "label": label}
            ),
        )
    if is_source:
        return cast(
            "SafeText",
            SafeText.literal_template(
                "could not read the source CSV: {label}.", texts={"label": label}
            ),
        )
    return cast(
        "SafeText",
        SafeText.literal_template(
            "could not read the output CSV: {label}.", texts={"label": label}
        ),
    )


def _policy_text(path: Path, *, unreadable: bool) -> SafeText:
    """The two `--policy` refusals that name the file: it cannot be read, or it is not a mapping."""
    from decoy_engine.safe_output import SafeText

    shown = path_text(path)
    if unreadable:
        if shown is None:
            return cast("SafeText", SafeText.const("could not read the --policy file."))
        return cast(
            "SafeText",
            SafeText.literal_template("could not read --policy {path}.", texts={"path": shown}),
        )
    if shown is None:
        return cast("SafeText", SafeText.const("the --policy file must be a YAML/JSON mapping."))
    return cast(
        "SafeText",
        SafeText.literal_template(
            "--policy {path} must be a YAML/JSON mapping.", texts={"path": shown}
        ),
    )


def _build_strategy_map(config_dict: dict[str, Any]) -> dict[str, str]:
    """Flatten column -> strategy across every declared table.

    Mirrors the evidence manifest's strategy-summary loop
    (`decoy.cli.evidence.build_manifest`). `report fidelity` checks a single
    source/output CSV pair, not a specific table, so this assumes column names
    are unique across the pipeline's declared tables; a multi-table config
    with a repeated column name lets the last table's strategy win. Acceptable
    for the v1 single source/output scope (D4).
    """
    strategy_map: dict[str, str] = {}
    for table in config_dict.get("tables") or []:
        if not isinstance(table, dict):
            continue
        for col in table.get("columns") or []:
            if isinstance(col, dict) and col.get("name"):
                strategy_map[col["name"]] = col.get("strategy", "")
        for gen_col in table.get("generate_columns") or []:
            if isinstance(gen_col, dict) and gen_col.get("name"):
                strategy_map[gen_col["name"]] = "generate"
    return strategy_map


def _read_frames(
    source: Path,
    output: Path,
    config_dict: dict[str, Any],
    config_dir: Path,
    emit_error: Callable[..., None],
) -> tuple[Any, Any]:
    """The two files as frames, read by the columns that the config declares for the table."""
    try:
        table = gate_report_source(config_dict, config_dir, source)
        src_df = read_report_source(source, config_dict, config_dir, table)
    except ReportSourceError as exc:
        emit_error(own_text(exc), code=exc.code)
        raise typer.Exit(code=EXIT_INPUT)
    except Exception as exc:
        emit_error(_read_failure_text(source, exc, is_source=True))
        raise typer.Exit(code=EXIT_INPUT)
    declared = {"tables": config_dict.get("tables")}
    try:
        out_df = read_report_source(output, declared, config_dir, table)
    except Exception as exc:
        emit_error(_read_failure_text(output, exc, is_source=False))
        raise typer.Exit(code=EXIT_INPUT)
    return src_df, out_df


def _fidelity(
    source: Path = typer.Argument(
        ...,
        exists=True,
        dir_okay=False,
        readable=True,
        help="Pre-mask / pre-generate source CSV (ground truth).",
    ),
    output: Path = typer.Argument(
        ...,
        exists=True,
        dir_okay=False,
        readable=True,
        help="Post-mask / post-generate output CSV to check.",
    ),
    joint: list[str] = typer.Option(
        [],
        "--joint",
        help="Column pair 'a,b' to also score jointly (repeatable).",
    ),
    generate: bool = typer.Option(
        False,
        "--generate",
        help=(
            "Output is synthetic generation, not masking: row counts may "
            "legitimately differ (sets expect_row_parity=False). Default "
            "assumes masking (row parity expected)."
        ),
    ),
    pipeline_config: str | None = pipeline_option(
        None,
        "--config",
        help=(
            "Pipeline file (.yaml or .decoy) naming each column's strategy, so intentional "
            "loss (hash, bucketize, faker, ...) is not flagged as accidental "
            "drift. Without it, per-column policy checks run on defaults only."
        ),
    ),
    policy: Path | None = typer.Option(
        None,
        "--policy",
        exists=True,
        dir_okay=False,
        readable=True,
        help=(
            "A quality-policy config (YAML or JSON: mode / thresholds / "
            "strategy_expectations) overriding --mode / --min-grade / --min-score."
        ),
    ),
    mode: str = typer.Option(
        "report",
        "--mode",
        help=(
            "report (record only, verdict always pass) | warn (violations "
            "promote verdict to warn) | fail (violations promote verdict to "
            "fail). Ignored when --policy sets its own mode."
        ),
    ),
    min_grade: str | None = typer.Option(
        None,
        "--min-grade",
        help=(
            "Shorthand: minimum letter grade (A/B/C/D) the overall score must reach. "
            "Intended columns count in the grade."
        ),
    ),
    min_score: float | None = typer.Option(
        None,
        "--min-score",
        help="Shorthand: minimum overall_score in [0, 1].",
    ),
    fail_on_warning: bool = typer.Option(
        False,
        "--fail-on-warning",
        help="Also exit non-zero (EXIT_FINDINGS) when the policy verdict is 'warn'.",
    ),
    report_out: Path | None = typer.Option(
        None,
        "--output",
        "-o",
        "--report-out",
        help="Write the full quality-report/v1 + policy JSON to this path.",
    ),
    json_: bool = typer.Option(
        False,
        "--json",
        help="Emit the full quality-report/v1 + policy result as JSON.",
    ),
    quiet: bool = typer.Option(
        False,
        "--quiet",
        "-q",
        help="Suppress stdout. Errors still go to stderr; exit code carries the result.",
    ),
    verbose: bool = typer.Option(
        False,
        "--verbose",
        "-v",
        help="Enable debug-level CLI logs on stderr.",
    ),
) -> None:
    """Recompute distribution fidelity between a source and an output CSV.

    The engine owns every metric and the letter grade; this command
    computes no fidelity number itself. It reads both CSVs fresh on every
    run (pure, repeatable). The local evidence manifest records file
    fingerprints but not the raw frames, so recomputing from the two files
    is the only honest source for this number.

    Exit codes: 0 when the policy verdict is 'pass' (or 'warn' without
    --fail-on-warning); EXIT_FINDINGS (4) when the verdict is 'fail', or
    'warn' with --fail-on-warning set. This mirrors `report integrity`'s
    exit-code contract -- a data-audit verb that reports findings, not a run
    that crashed -- rather than EXIT_RUNTIME (reserved for the CLI/engine
    blowing up unexpectedly).
    """
    from decoy_engine.safe_output import SafeText

    state = setup_output(json_, quiet, verbose)
    if operand_refused(source) or operand_refused(output):
        # Each file's stem is the table identity the fallback reader gives it. Checked before a
        # config is read, a warning is shown or anything is written; nothing is echoed.
        emit_error(state, "report fidelity", operand_text(), code=TABLE_NAME_REFUSED)
        raise typer.Exit(code=EXIT_INPUT)
    ref = resolve_pipeline(pipeline_config, state, "report fidelity")
    pipeline_path = ref.yaml if ref else None

    def _emit_error(message: SafeText | FallbackText, *, code: str | None = None) -> None:
        emit_error(
            state,
            "report fidelity",
            message,
            code=code,
        )

    joint_pairs = parse_joint_pairs(joint)
    if joint_pairs is None:
        _emit_error(SafeText.const("--joint expects 'colA,colB'."))
        raise typer.Exit(code=EXIT_INPUT)

    if min_grade is not None and min_grade.upper() not in _GRADE_MIN_SCORE:
        _emit_error(SafeText.const("--min-grade must be one of A, B, C, D."))
        raise typer.Exit(code=EXIT_INPUT)

    if mode not in ("report", "warn", "fail"):
        _emit_error(SafeText.const("--mode must be one of report, warn, fail."))
        raise typer.Exit(code=EXIT_INPUT)

    target = report_dest("fidelity", output, ref, report_out)  # a default path is checked too
    refuse_output_on_input(
        target.path,
        (Phrase.INPUT_FILE, source),
        (Phrase.INPUT_FILE, output),
        (Phrase.INPUT_FILE, policy),
        pipelines=(pipeline_path,),
    )

    config_dict: dict[str, Any] = {}
    if pipeline_path is not None:
        from decoy_engine import parse_pipeline_config

        try:
            raw_cfg = load_config_mapping(pipeline_path)
        except (ConfigFileError, OSError) as exc:
            _emit_error(**config_refusal(exc))
            raise typer.Exit(code=exit_code_for(exc))
        try:
            config_dict = parse_pipeline_config(raw_cfg).model_dump()
        except Exception as exc:
            _emit_error(_config_parse_text(str(pipeline_config), exc, raw_cfg))
            raise typer.Exit(code=EXIT_INPUT)
    strategy_map = _build_strategy_map(config_dict)

    if policy is not None:
        import yaml as _yaml

        try:
            policy_config = _yaml.safe_load(policy.read_text(encoding="utf-8")) or {}
        except OSError:
            _emit_error(_policy_text(policy, unreadable=True))
            raise typer.Exit(code=EXIT_INPUT)
        except Exception as exc:
            # A tag constructor (`!!int x`) raises ValueError, not YAMLError, and its text
            # quotes the scalar. sanitize_yaml_error reads only the error mark.
            _emit_error(typed_yaml_error(exc))
            raise typer.Exit(code=EXIT_INPUT)
        if not isinstance(policy_config, dict):
            _emit_error(_policy_text(policy, unreadable=False))
            raise typer.Exit(code=EXIT_INPUT)
    else:
        thresholds: dict[str, Any] = {}
        if min_score is not None:
            thresholds["overall"] = {"min": min_score}
        elif min_grade is not None:
            thresholds["overall"] = {"min": _GRADE_MIN_SCORE[min_grade.upper()]}
        policy_config = {"mode": mode, "thresholds": thresholds}

    from decoy_engine.quality import apply_quality_policy, compute_quality_report

    config_dir = pipeline_path.parent if pipeline_path is not None else Path.cwd()
    src_df, out_df = _read_frames(source, output, config_dict, config_dir, _emit_error)

    report = compute_quality_report(
        src_df,
        out_df,
        joint_columns=joint_pairs or None,
        expect_row_parity=not generate,
    )
    policy_result = apply_quality_policy(report, policy_config, strategy_map=strategy_map)

    text = _json.dumps({**report, "policy": policy_result}, indent=2)
    written = _write_out(state, target, text)

    verdict = policy_result["verdict"]
    _show_report(state, report, policy_result, written, (src_df, out_df))

    if verdict == "fail" or (verdict == "warn" and fail_on_warning):
        raise typer.Exit(code=EXIT_FINDINGS)


def _show_report(
    state: OutputState,
    report: dict,
    policy_result: dict,
    written: Path | None,
    frames: tuple[Any, Any],
) -> None:
    """Print the report: the JSON envelope, the console view or nothing."""
    verdict = policy_result["verdict"]
    status = "ok" if verdict == "pass" else verdict

    if state.mode is OutputMode.json:
        envelope = dict(report)
        envelope["command"] = "report fidelity"
        envelope["status"] = status
        envelope.update(policy=policy_result, **({"report_path": str(written)} if written else {}))
        emit_json(state, envelope)
    elif state.mode is not OutputMode.quiet:
        render_fidelity_report(
            state, report, policy_result, null_rates=null_rate_pairs(report, *frames)
        )
