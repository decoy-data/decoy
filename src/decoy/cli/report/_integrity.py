"""``decoy report integrity``: post-mask checks of a masked file against its source."""

from __future__ import annotations

import json as _json
from pathlib import Path
from typing import TYPE_CHECKING, cast

import typer

from decoy._config_file import ConfigFileError, config_refusal
from decoy._safe_messages import failure_text, fallback_text, own_text, render
from decoy._safe_slots import path_slot
from decoy.cli._sources import (
    ReportSourceError,
    gate_report_source,
    read_report_source,
    resolved_source_config,
)
from decoy.cli.exit_codes import EXIT_FINDINGS, EXIT_INPUT, EXIT_RUNTIME, exit_code_for
from decoy.cli.gate import config_failure_text
from decoy.cli.io import (
    Phrase,
    pipeline_option,
    refuse_output_on_input,
    report_dest,
    resolve_pipeline,
    same_path,
)
from decoy.cli.report._identity import source_identity_findings
from decoy.cli.report._rows import lost_rows_line, not_compared_columns, note_rows
from decoy.cli.report._shared import _write_out
from decoy.operands import TABLE_NAME_REFUSED, operand_refused, operand_text
from decoy.ui.output import (
    OutputMode,
    OutputState,
    emit_error,
    emit_json,
    print_traceback,
    setup_output,
)
from decoy.ui.summary import (
    render_residual_pii,
)
from decoy.ui.theme import hint, risk_high, success, warn

_INTEGRITY_EPILOG = """\
Examples:

  decoy report integrity masked.csv --source source.csv
    Look for residual PII in a masked file and render a Rich findings
    table. Without --config no policy or foreign key check has anything
    to do.

  decoy report integrity masked.csv --source source.csv --config pipeline.yaml
    Also load the pipeline YAML and run all three post-mask checks
    (residual_pii + fk_preservation + policy_validation). The files are
    checked as the first table the config declares, so a foreign key
    between two tables is not checked.

  decoy report integrity masked.csv --source source.csv --json > report.json
    Pipe the full integrity report JSON for downstream tooling.

  decoy report integrity masked.csv --source source.csv --output report.json
    Write JSON to file + render a Rich summary on stdout.

Exit codes: 0 clean (no fail/error findings); 4 EXIT_FINDINGS (one or
more, an output with no rows included); 1 EXIT_INPUT for missing files;
3 EXIT_RUNTIME for a config the schema refuses or an unexpected exception.

See also: decoy report verify, decoy report fidelity, decoy explain exit-codes.
"""


if TYPE_CHECKING:
    from decoy._safe_messages import SafeText


def source_mismatch_text(source: str, declared: str) -> SafeText:
    """The `--source` mismatch warning. Both locations go through the path slot, so a configured
    URL never shows its userinfo."""
    from decoy_engine.safe_output import SafeText

    return cast(
        "SafeText",
        SafeText.literal_template(
            "--source {source} does not match pipeline input.path {declared}; proceeding with "
            "--source as ground truth (suppress with --allow-source-mismatch).",
            paths={"source": path_slot(source), "declared": path_slot(declared)},
        ),
    )


def _warn_source_mismatch(
    state: OutputState, config: dict, table: str, config_path: Path, source: Path
) -> None:
    """Say when `source` is not the file that the pipeline reads for `table`. A relative path
    there is read from the pipeline's folder, as a run reads it."""
    declared = ((config.get("sources") or {}).get(table) or {}).get("path")
    if not declared:
        return
    # Only this table's path: another declaration cannot change or stop the report.
    one = {"sources": {table: {"type": config["sources"][table].get("type"), "path": declared}}}
    try:
        read_from = resolved_source_config(one, config_path.parent)["sources"][table]["path"]
        same = same_path(Path(read_from), source)
    except (OSError, RuntimeError, ValueError):
        same = False
    if not same:
        state.err_console.print(
            hint("warning:"),
            render(source_mismatch_text(str(source), str(declared))),
            markup=False,
        )


def _take_value_checks(report: dict, typed: dict) -> None:
    """Put the foreign key and policy findings of the typed comparison into `report` and count
    the severities again."""
    from decoy_engine.verification.postmask import severity_counts

    for bucket in ("fk_preservation", "policy_validation"):
        report[bucket] = typed[bucket]
    found = (
        finding["severity"]
        for bucket in ("residual_pii", "fk_preservation", "policy_validation")
        for finding in report[bucket]
    )
    counts = ("pass_count", "warning_count", "fail_count", "error_count")
    report.update(zip(counts, severity_counts(found), strict=True))


def _check_files(
    state: OutputState,
    source: Path,
    masked: Path,
    table: str,
    config: dict,
    source_dir: Path,
    config_sha: str | None,
) -> dict:
    """The report of the two files. `config_sha` is None for a call without `--config`, which has
    no policy or foreign key check. A source the declaration refuses is a `ReportSourceError`."""
    from decoy_engine.verification.postmask import run_post_mask

    from decoy.cli.io import report_detectors

    gated = gate_report_source(config, source_dir, source, table)
    detectors = report_detectors(state, config)  # before either CSV is read
    # As text, as `decoy run` reads them: a number column with an empty cell or a leading
    # zero would otherwise reach the detectors as other values.
    before = read_report_source(source, config, source_dir, gated, as_text=True)
    after = read_report_source(masked, config, source_dir, gated, written=True, as_text=True)
    report = run_post_mask(
        source_frames={table: before},
        output_frames={table: after},
        config=config,
        detectors=detectors,
    )
    report["config_sha256"] = config_sha
    if config_sha is None:
        note_rows(report, table, len(before), len(after))
        return report
    # The value checks compare typed cells, so `01` and `1` are one value; only the
    # detectors need the text.
    typed = run_post_mask(
        source_frames={table: read_report_source(source, config, source_dir, gated)},
        output_frames={table: read_report_source(masked, config, source_dir, gated, written=True)},
        config=config,
    )
    _take_value_checks(report, typed)

    # The columns some check compared with the source: the engine's detectors, then identity.
    compared = {f["column"] for f in report.get("residual_pii") or [] if f.get("source_compared")}
    unmasked = source_identity_findings(
        {str(name): before[name].tolist() for name in before.columns},
        {str(name): after[name].tolist() for name in after.columns},
        table,
        config,
        report.get("residual_pii") or [],
        compared,
    )
    report["residual_pii"] = [*(report.get("residual_pii") or []), *unmasked]
    for finding in unmasked:
        key = f"{finding['severity']}_count"
        report[key] = int(report.get(key) or 0) + 1
    note_rows(
        report,
        table,
        len(before),
        len(after),
        compared=compared,
        subset_declared=bool(config.get("subset")),
    )
    return report


def _integrity(
    masked: Path = typer.Argument(
        ...,
        exists=True,
        dir_okay=False,
        readable=True,
        help="Path to the masked CSV to verify.",
    ),
    source: Path = typer.Option(
        ...,
        "--source",
        exists=True,
        dir_okay=False,
        readable=True,
        help="Pre-mask source CSV (ground truth for the integrity check).",
    ),
    config: str | None = pipeline_option(
        None,
        "--config",
        help=(
            "Optional pipeline file (.yaml or .decoy), or a pipeline name. When passed, the "
            "files are checked as its first table, against the configured masks. Without it "
            "only the residual PII check has anything to do."
        ),
    ),
    out: Path | None = typer.Option(
        None,
        "--output",
        "-o",
        help=(
            "Write the integrity report JSON to this path. The Rich table still renders to stdout."
        ),
    ),
    allow_source_mismatch: bool = typer.Option(
        False,
        "--allow-source-mismatch",
        help=(
            "Suppress the stderr warning when --source does not match "
            "the pipeline's declared sources block."
        ),
    ),
    json_: bool = typer.Option(
        False,
        "--json",
        help="Emit the full integrity report JSON to stdout. No card.",
    ),
    quiet: bool = typer.Option(
        False, "--quiet", "-q", help="Suppress stdout. Errors still go to stderr."
    ),
    verbose: bool = typer.Option(
        False, "--verbose", "-v", help="Enable debug-level CLI logs on stderr."
    ),
) -> None:
    """Verify a masked file's integrity against its pre-mask source.

    Runs the three post-mask check buckets (residual_pii, fk_preservation,
    policy_validation) that `post_scan: {integrity: true}` runs inside a
    pipeline; this verb runs the same checks standalone. The detectors read
    both files as text, as `decoy run` does; with --config the policy check
    compares values, so `01` and `1` are the same. The residual PII check can
    use the source to grade what its detectors find. With --config
    it also compares the masked columns of the config's first table with the
    source, row by row: an unchanged cell under redact fails, under another
    masking strategy it warns. Redact on a composite column, with a `when`
    condition or on a foreign key child only warns here. Empty cells are not
    compared, nor is a passthrough column. If the row counts differ, only an
    unconditional redact column is checked, for source values anywhere in it,
    and the last line says both counts. An output with no rows fails when the
    source has rows. `report verify` is another check: fingerprint drift.

    Exit codes: 0 clean; 4 EXIT_FINDINGS on any fail or error finding;
    1 EXIT_INPUT for missing files; 3 EXIT_RUNTIME for a config the schema
    refuses or an unexpected exception.
    """

    state = setup_output(json_, quiet, verbose)
    if operand_refused(masked) or operand_refused(source):
        # A file's stem is the table identity its reader gets (the fallback reader of either file,
        # or the masked file of a configured run). Checked before a config is read, a warning is
        # shown or anything is written; nothing is echoed.
        emit_error(state, "report integrity", operand_text(), code=TABLE_NAME_REFUSED)
        raise typer.Exit(code=EXIT_INPUT)
    ref = resolve_pipeline(config, state, "report integrity")
    config_path = ref.yaml if ref else None
    target = report_dest("integrity", masked, ref, out)  # a default path is held off inputs too
    refuse_output_on_input(
        target.path,
        (Phrase.INPUT_FILE, masked),
        (Phrase.INPUT_FILE, source),
        pipelines=(config_path,),
    )
    masked_str = str(masked)
    source_str = str(source)

    try:
        from decoy.cli.io import bare_report_config, read_report_config

        table_name: str
        config_sha: str | None = None
        if config_path is not None:
            from decoy_engine import (
                ConfigError,
                PipelineValidationError,
                parse_pipeline_config,
            )
            from decoy_engine.config import PipelineConfigError

            try:
                raw, config_sha = read_report_config(config_path)
            except (ConfigFileError, OSError) as exc:
                emit_error(state, "report integrity", **config_refusal(exc))
                raise typer.Exit(code=exit_code_for(exc))
            try:
                config_dict = parse_pipeline_config(raw).model_dump()
            except (ConfigError, PipelineConfigError, PipelineValidationError) as exc:
                emit_error(state, "report integrity", config_failure_text(exc, raw))
                raise typer.Exit(
                    code=EXIT_RUNTIME
                )  # as before: a config the schema refuses exits 3
            # One source/masked pair: anchor on the first declared table.
            tables = config_dict.get("tables") or []
            table_name = tables[0]["name"] if tables else masked.stem
            if not allow_source_mismatch:
                _warn_source_mismatch(state, config_dict, table_name, config_path, source)
        else:
            # No config: a minimal dict; the runner's branches degrade when it is bare.
            table_name, config_dict = masked.stem, bare_report_config()

        source_dir = config_path.parent if config_path else Path.cwd()
        try:
            report = _check_files(
                state, source, masked, table_name, config_dict, source_dir, config_sha
            )
        except ReportSourceError as exc:
            emit_error(state, "report integrity", own_text(exc), code=exc.code)
            raise typer.Exit(code=EXIT_INPUT)

        written = _write_out(state, target, _json.dumps(report, indent=2))

        # Decide exit code based on the report's severity counters.
        fail_count = int(report.get("fail_count") or 0)
        error_count = int(report.get("error_count") or 0)
        exit_code = EXIT_FINDINGS if (fail_count + error_count) > 0 else 0

        if state.mode is OutputMode.json:
            emit_json(
                state,
                {
                    "command": "report integrity",
                    "status": "ok" if exit_code == 0 else "findings",
                    "masked": masked_str,
                    "source": source_str,
                    "report": report,
                    **({"report_path": str(written)} if written else {}),
                },
            )
        elif state.mode is not OutputMode.quiet:
            _render_summary(state, report, fail_count, error_count, exit_code)

        if exit_code != 0:
            raise typer.Exit(code=exit_code)

    except typer.Exit:
        raise
    except FileNotFoundError as exc:
        # The label only: the system text of a missing file names its path.
        emit_error(state, "report integrity", failure_text(exc))
        raise typer.Exit(code=EXIT_INPUT)
    except Exception as exc:
        # The closed label, never the exception text: a read error can quote a cell.
        emit_error(
            state,
            "report integrity",
            failure_text(exc),
            hint=None
            if state.mode is OutputMode.json
            else fallback_text("rerun with --verbose for the full traceback."),
        )
        if state.verbose:
            print_traceback(state)
        raise typer.Exit(code=EXIT_RUNTIME)


def _render_summary(
    state: OutputState, report: dict, fail_count: int, error_count: int, exit_code: int
) -> None:
    """The console summary of one post-scan report."""
    from decoy.ui.table import make_table

    # A 3-row summary, then the residual-PII rows. FK and policy findings
    # are other record types and stay in the JSON payload only.
    table = make_table("Bucket", "Findings", "Severities", title="Post-scan integrity")
    for bucket in ("residual_pii", "fk_preservation", "policy_validation"):
        findings = report.get(bucket) or []
        if not findings:
            table.add_row(bucket, "0", success("clean"))
            continue
        sevs: dict[str, int] = {}
        for f in findings:
            sev = (f.get("severity") if isinstance(f, dict) else None) or "info"
            sevs[sev] = sevs.get(sev, 0) + 1
        sev_text = ", ".join(f"{k}:{v}" for k, v in sorted(sevs.items()))
        table.add_row(bucket, str(len(findings)), sev_text)
    state.console.print(table)
    render_residual_pii(state, report.get("residual_pii") or [])
    counters = (
        f"pass={report.get('pass_count', 0)}  "
        f"warning={report.get('warning_count', 0)}  "
        f"fail={fail_count}  "
        f"error={error_count}"
    )
    state.console.print(counters)
    if skipped := not_compared_columns(report):
        noun = "column" if skipped == 1 else "columns"
        state.console.print(f"{skipped} passthrough {noun} not compared with the source.")
    rows = report.get("row_counts")
    if lost := lost_rows_line(report):
        state.console.print(lost[0].upper() + lost[1:], soft_wrap=True)
    differs = ""
    if rows:
        differs = f"source has {rows['source']} rows, output has {rows['output']}."
    if exit_code == 0 and rows:
        state.console.print(
            warn("WARNING"),
            f"no fail or error findings, but the row count differs: {differs}",
            soft_wrap=True,
        )
    elif exit_code == 0:
        state.console.print(success("OK"), "no fail or error findings.")
    else:
        state.console.print(
            risk_high("FINDINGS"),
            f"{fail_count + error_count} fail/error findings; review the report."
            + (f" The row count differs: {differs}" if rows else ""),
            soft_wrap=True,
        )
