"""`decoy run` -- execute a masking or synthetic-generation pipeline.

CLI.1 commit 3 (2026-06-01): rewired against the V2 engine spine.
Every run goes through one `run_pipeline` call, the engine's unified entry point that
profiles, compiles, and executes mask + generate tables, using the engine's internal
`PandasExecutionAdapter`. `--chunked` is the strict stream of that same call, mask-only:
compiled kernels when the whole table admits, the pandas oracle otherwise, and the run
refuses when the engine cannot stream the config. `graph` and
`convert` are V1-only and have no engine; the choke-point validator
rejects them with a typed error before this module sees them.

This package holds the Typer command and nothing else. The phases live in `_prepare`,
`_execute`, `_errors`, `_render`, `_evidence`, `_notify`, `_vault` and `_flow`, and share
their state through `_context.RunContext`.
"""

from pathlib import Path

import typer

from decoy import _resources
from decoy.cli.io import INTEGRITY_OUT_OPTION, out_dir_option, pipeline_argument, resolve_pipeline
from decoy.cli.io import resolve_path as _resolve_path
from decoy.cli.run import _flow
from decoy.cli.run._context import DEFAULT_CHUNK_SIZE, Mode, NotifyOn, RunContext
from decoy.cli.run._execute import _load_sources_from_config, check_before_read
from decoy.cli.run._pre_scan import (
    PreScanModelRefused,
    check_pre_scan,
    finding_line,
    pre_scan_member,
)
from decoy.cli.run._prepare import _has_kind
from decoy.cli.run._vault import vault_write_failed_text
from decoy.ui.output import setup_output

__all__ = [
    "RUN_EPILOG",
    "Mode",
    "NotifyOn",
    "PreScanModelRefused",
    "_has_kind",
    "_load_sources_from_config",
    "_resolve_path",
    "check_before_read",
    "check_pre_scan",
    "finding_line",
    "pre_scan_member",
    "run",
    "vault_write_failed_text",
]


_RUN_EPILOG = """\
Examples:

  decoy run pipeline.yaml
    Run with default mode (mask).

  decoy run
    In a project with exactly one pipeline, run it.

  decoy run --all
    Run every pipeline of the project, one process each, in name order.

  decoy run generate.yaml --rows 5
    Preview a generate pipeline: the largest table at 5 rows, the others in proportion.
    Prints the rows and writes nothing.

  decoy run pipeline.yaml
    Before masking, the run reads the first 10,000 rows of each local source
    file and names the sensitive-looking columns that stay unmasked. It only
    reports. With a `pre_scan` block (`scan before(...)` in .decoy) and
    `on_findings: fail`, such a column stops the run with exit 4 before any
    masked output is published.

  decoy run pipeline.yaml --json
    Suppress chrome and emit a structured result for scripting.

  decoy run pipeline.yaml --chunked --chunk-size 100000
    Stream a large source through the engine instead of loading it whole.
    (See: decoy explain chunked.)

  decoy run pipeline.yaml
    A large table with filter, derive, drop_column, limit or dedupe on columns can run in chunks,
    with the same output. A filter that keeps no row runs as a whole table.

  decoy run pipeline.yaml --vault vault.bin
    Write an encrypted token vault for columns marked `vault: true`, so
    they can be recovered later with `decoy unmask`. (See: decoy explain vault.)

  decoy run pipeline.yaml --chunked
    Stream a large single-table mask in bounded memory. It can run compiled
    kernels; the Route line says chunked (native), (python) or (mixed).
    (See: decoy explain substrate.)

  decoy run pipeline.yaml --json
    The run card's Sink line and `result.route.sink` say whether the run passed
    the engine a target sink (`used`) or why not (a `run.sink_unused.*` code).
    `used` means the CLI passed the sink, not that every table streamed.

  decoy run pipeline.yaml --notify webhook:https://hooks.example.com/x
    Notify a webhook after the run reaches its terminal state. Repeatable;
    kind in webhook/slack/email. Best-effort: a channel failure never
    changes the run's exit code. Webhook signing key from
    DECOY_NOTIFY_WEBHOOK_SECRET; SMTP from DECOY_NOTIFY_SMTP_HOST/_PORT/
    _USER/_PASS/_FROM. Nothing is persisted to .decoy/workspace.json.
    With _USER and _PASS the mail server must offer TLS (STARTTLS, or port
    465) with a certificate this computer trusts.
    A message describes how the pipeline ended. If stdout cannot be written
    afterwards, the process can still exit 3.
    When Decoy itself refuses a delivery, stderr says why, and --json and
    the run result hold one of these codes. Any other failed delivery has
    no code.
      notify_password_needs_encryption  no TLS offered; password not sent
      notify_certificate_refused        the certificate could not be checked
      notify_tls_failed                 setting up TLS failed
      notify_redirect_not_followed      the server answered with a redirect
      notify_interrupted                the run was stopped during the send

  decoy run pipeline.yaml --notify slack:https://hooks.slack.com/services/x --notify-on failure
    Only notify on a failed run.

  decoy run pipeline.yaml --explain-plan
    Show the route the engine would take for this run, then stop. No run
    outputs are published. This is the route decision, not the per-column
    masking rationale -- for that, run
    `decoy validate compile --explain`.

  decoy run pipeline.yaml --fidelity
    After the run, show a quick inline marginal-fidelity check per mask table.
    A low grade never fails the run. For the fuller post-hoc grade, run
    `decoy report fidelity`.

  decoy run pipeline.yaml --check-output
    After the run, run the post-execution validator suite over the masked
    output and show the findings. Warn-only: the run still exits 0.

  decoy run pipeline.yaml --check-output-enforce
    Like --check-output, but exit 4 (findings) when any hard check fails.
    In a project run folder the masked output is withheld after a hard
    failure; with a fixed output folder it is still written. (--fidelity, --check-output and
    --check-output-enforce are refused with --chunked; --explain-plan is allowed.)

See also: decoy validate compile --explain, decoy report fidelity, decoy validate, decoy explain chunked, decoy explain vault.
"""


def run(
    ctx: typer.Context,
    config: str = pipeline_argument(
        help=(
            "Path or name of the pipeline file (.yaml or .decoy; a name is looked up in the project). "
            "Optional when the project has exactly one pipeline."
        ),
        optional=True,
    ),
    all_: bool = typer.Option(
        False,
        "--all",
        help=(
            "Run every pipeline of the project, one process each, in name order. The exit "
            "code is the first of 5 > 3 > 2 > 1 > 6 > 4 > 7 > 0 that any child produced. Takes no "
            "pipeline name and refuses --evidence-out, --vault, --result and --out-dir."
        ),
    ),
    mode: Mode = typer.Option(
        Mode.mask,
        "--mode",
        "-m",
        help="Operation: mask existing data or generate synthetic data.",
        case_sensitive=False,
    ),
    json_: bool = typer.Option(
        False,
        "--json",
        help="Emit a structured JSON result on stdout. Progress goes to stderr.",
    ),
    quiet: bool = typer.Option(
        False,
        "--quiet",
        "-q",
        help="Suppress stdout. Errors still go to stderr; exit code carries success.",
    ),
    verbose: bool = typer.Option(
        False,
        "--verbose",
        "-v",
        help="Enable debug-level CLI logs on stderr.",
    ),
    master_key: str = typer.Option(
        None,
        "--master-key",
        envvar="DECOY_MASTER_KEY",
        help=(
            "64-char hex master key for keyed deterministic SYNTHETIC "
            "GENERATION only (generate_columns:). Same key + same "
            "--key-label always yield bitwise-identical generated output "
            "across runs and machines. Reads DECOY_MASTER_KEY env var when "
            "omitted; without either, generation falls back to the legacy "
            "seeded path (per-input deterministic but not portable). "
            "With a key, global_settings.seed is not used for generated tables "
            "(masked tables still use it). "
            "This flag does NOT affect masking -- masking's keyed "
            "determinism is configured separately via '--mask-secret' (or "
            "the pipeline YAML's 'global_settings.mask_secret_ref'), never "
            "this flag or its env var. See: decoy explain keys."
        ),
    ),
    mask_secret: str = typer.Option(
        None,
        "--mask-secret",
        help=(
            "env:NAME or file:/PATH pointing at a >=32-byte mask secret for "
            "keyed masking (mask: strategies -- fpe, hash, date_shift, and "
            "others). Independent of --master-key (which is generation-only). "
            "Sets 'global_settings.mask_secret_ref' for this run; an error if "
            "the YAML already sets it. Explicit flag only -- it deliberately "
            "has NO env var, because the ref it carries (e.g. "
            "'env:DECOY_MASK_SECRET') already indirects through the "
            "environment; a second env layer would absorb the raw exported "
            "secret as this flag's value. Without a secret, a keyed strategy is "
            "refused before any output: exit 1, reason code "
            "keyed_strategy_requires_secret. See: decoy explain keys."
        ),
    ),
    chunked: bool = typer.Option(
        False,
        "--chunked",
        help=(
            "Stream the source through the engine chunk-by-chunk, for inputs too large to load "
            "whole. Works for mask configs whose every strategy is value-keyed (hash, fpe, "
            "redact, truncate, text_redact, date_shift, bucketize), plus deterministic faker "
            "columns and categorical columns whose categories are declared in config (the "
            "namespace defaults to mask.categorical when omitted; the labels are all strings, "
            "all int64-range integers or all floats, weights the engine can build chunk-safe "
            "(very uneven weights such as [1, 1e-9, 1, 1] are refused), and a `when` condition "
            "only in the engine's supported form, whose predicate columns hold text or null); "
            "the rows and values match a plain run, and a CSV target is byte-identical (except "
            "that an empty Parquet source leaves an existing CSV target untouched, where a plain "
            "run writes a header). A Parquet target writes each chunk separately, so its file "
            "bytes can differ with --chunk-size. Sources are read in their declared format (csv, "
            "parquet or fixed_width) and targets are written as csv or parquet; a fixed_width "
            "target and a CSV target in a zip or tar archive are refused with --chunked. A "
            "column declared as string, integer or date streams. A decimal or currency type "
            "and output_format are refused. "
            "See: decoy explain chunked."
        ),
    ),
    chunk_size: int = typer.Option(
        None,
        "--chunk-size",
        min=1,
        help=f"Rows per chunk in --chunked mode (default {DEFAULT_CHUNK_SIZE}).",
    ),
    max_memory: str = _resources.MAX_MEMORY_OPTION,
    threads: str = _resources.THREADS_OPTION,
    vault: Path = typer.Option(
        None,
        "--vault",
        help=(
            "Write the token vault (encrypted source-to-masked map for "
            "vault: true columns) to this path. The vault plus the config "
            "re-identify every vaulted value: store them separately and "
            "never alongside the masked output. Not supported with --chunked. "
            "At least one column must declare vault: true; with none, the run is "
            "refused (exit 1, no reason code). A column with strategy: tokenize is "
            "not run by decoy run, even with --vault and a mask secret: it is "
            "refused with exit 3 and tokenize_requires_vault. Use decoy tokenize "
            "for that strategy."
        ),
    ),
    key_label: str = typer.Option(
        None,
        "--key-label",
        help=(
            "Stable namespace string for the --master-key generation key "
            "hierarchy (synthetic generation only, not masking). Required "
            "when --master-key is set. Pick something durable "
            "(e.g. 'customers_q4'); changing it produces different "
            "generated output. CLI flag only -- PipelineConfig forbids "
            "unknown top-level keys, so there is no YAML equivalent."
        ),
    ),
    evidence_out: Path = typer.Option(
        None,
        "--evidence-out",
        help=(
            "Write a local evidence manifest (JSON) to this path after a "
            "successful run. The manifest records pipeline hash, input/output "
            "file fingerprints, run metadata, and row counts/timings/warnings "
            "where available. It does "
            "NOT contain raw data values. Use `decoy report verify` to check "
            "the manifest against current files. "
            "See: decoy report show."
        ),
    ),
    no_library: bool = typer.Option(
        False,
        "--no-library",
        help=(
            "Store no record of this run in the project's record library (.decoy/library). "
            "By default a successful run stores its evidence record there; "
            "DECOY_LIBRARY=off does the same for every command."
        ),
    ),
    result: Path = typer.Option(
        None,
        "--result",
        help=(
            "Write the run result document (JSON, the `result` member of --json) to this path: "
            "success, refusal, error or Ctrl-C; a run that runs out of memory may leave no file. "
            "It may not equal an output, the quarantine file, --evidence-out or --vault, nor sit "
            "under the project's out/. An existing file is replaced, but a run refused before it "
            "starts replaces only an empty file or an earlier result. "
            "With --sample, an existing file is replaced only if it is an earlier result. A failed "
            "write only warns. Not with --all. A flag conflict on the command line (exit 2) writes none."
        ),
    ),
    integrity_out: Path = INTEGRITY_OUT_OPTION,
    out_dir: Path = out_dir_option(),
    notify: list[str] = typer.Option(
        [],
        "--notify",
        help=(
            "Notify a channel after the run reaches its terminal state. "
            "Repeatable. Spec is 'kind:target': webhook:<url>, slack:<url>, "
            "email:<address>. A failed delivery never changes the exit code. "
            "Settings come from DECOY_NOTIFY_WEBHOOK_SECRET (unsigned if unset) "
            "and DECOY_NOTIFY_SMTP_HOST/_PORT/_USER/_PASS/_FROM. A password is "
            "sent only over TLS, a URL may hold no user name or password, and a "
            "redirect is not followed. Targets and secrets are never written "
            "to disk."
        ),
    ),
    notify_on: NotifyOn = typer.Option(
        NotifyOn.always,
        "--notify-on",
        help="Which terminal outcome(s) to notify on: success, failure, or always.",
        case_sensitive=False,
    ),
    native: bool = typer.Option(
        False,
        "--native",
        help=(
            "Require that a compiled native kernel actually executed. Refuses "
            "up front (no run) on a generate/mixed config, or on an "
            "absent/broken decoy-engine-native companion. Refuses AFTER the run, "
            "before any output is written, if the job finished without positive "
            "compiled-kernel evidence (e.g. an FK table or a table masked only with "
            "passthrough/redact/truncate). "
            "It never falls back. A refusal from the native checks before or after the "
            "run exits 1, carries a native_require_* reason code in --json and writes "
            "no output. Codes: "
            "native_require_not_a_candidate, native_require_vault_active, "
            "native_require_absent (or another companion status), "
            "native_require_no_evidence. "
            "Mutually exclusive with --no-native and with --chunked (exit 2; --chunked gives "
            "native_require_not_a_candidate). See: decoy explain native."
        ),
    ),
    no_native: bool = typer.Option(
        False,
        "--no-native",
        help=(
            "Run a job of one table without links on the Python route. A job with linked "
            "tables may still use the native add-on. For source installs without the native "
            "companion. Internal: not covered by the stability promise. "
            "Mutually exclusive with --native (exit 2). See: decoy explain native."
        ),
    ),
    explain_plan: bool = typer.Option(
        False,
        "--explain-plan",
        help=(
            "Show the route the engine would take for this run, then stop. No run "
            "outputs are published. This is the route decision, NOT the per-column "
            "masking rationale -- for that, use `decoy validate compile --explain`. "
            "Refused with --evidence-out, --integrity-out, --notify, --vault, --result, "
            "--sample and --all. With --json, execution_plan also holds memory (need_bytes, "
            "limit_bytes, limit_is_container), memory_notice_due and memory_notice_provisional."
        ),
    ),
    fidelity: bool = typer.Option(
        False,
        "--fidelity",
        help=(
            "After the run, show a QUICK inline distribution-fidelity check "
            "per mask table (marginal grade/score), from the result's "
            "fidelity_reports metrics. A low grade NEVER fails the run. For "
            "the fuller post-hoc grade, use `decoy report fidelity`. Default "
            "off; report-only. Not supported with --chunked."
        ),
    ),
    check_output: bool = typer.Option(
        False,
        "--check-output",
        help=(
            "After the run, run the post-execution validator suite over the "
            "masked output and show its results (findings + quality summary), "
            "from the result's quality metrics. Warn-only: findings are "
            "reported but the run still exits 0. Use --check-output-enforce to "
            "exit with findings. Default off. Not supported with --chunked."
        ),
    ),
    check_output_enforce: bool = typer.Option(
        False,
        "--check-output-enforce",
        help=(
            "Like --check-output, but exit EXIT_FINDINGS (4) when the "
            "validator reports any hard-failed check. In a project run folder the "
            "masked output is withheld after a hard failure; with a fixed output "
            "folder it is still written. Implies --check-output. Default off. Not supported with "
            "--chunked."
        ),
    ),
    duckdb_source: list[str] = typer.Option(
        [],
        "--duckdb-source",
        help=(
            "Read a pipeline input table from a DuckDB database file instead of "
            "a CSV/Parquet/fixed-width file. Repeatable; spec is 'TABLE=DB_PATH', "
            "where TABLE names a table in the pipeline's `tables:` and the "
            "relation of the same name in the DuckDB file. A relative DB_PATH is "
            "read from the current folder. The relation is copied read-only to a "
            "temporary Parquet file, which is then masked on the normal parquet path "
            "(native-on and --chunked apply unchanged). A flag entry overrides "
            "any `sources:` entry the YAML declares for TABLE. Not supported with "
            "--evidence-out yet. Needs no raw SQL: the relation name is the "
            "handle."
        ),
    ),
    no_subset: bool = typer.Option(
        False,
        "--no-subset",
        help=(
            "Mask every source row even when the pipeline has a `subset:` block. The YAML file "
            "is not changed. The summary then prints `subset: not applied (--no-subset)` and --json shows `applied: false`. "
            "A pipeline with `subset:` is refused under --chunked, with or without this flag."
        ),
    ),
    rows: int = typer.Option(
        None,
        "--rows",
        metavar="N",
        help=(
            "Preview a generate pipeline: run it at a small size, print each table's rows and "
            "write nothing. N is 1 to 1000 rows for the largest table; every other table is "
            "scaled by the same ratio, so parent and child sizes keep their proportions. "
            "Refused with a mask table, --chunked, --chunk-size, --evidence-out, --notify, "
            "--vault, --fidelity, --explain-plan, --check-output, --check-output-enforce, "
            "--native, --duckdb-source and --out-dir."
        ),
    ),
    sample: int = typer.Option(
        None,
        "--sample",
        metavar="N",
        help=(
            "Mask a small, whole-row-consistent sample of the sources into a private scratch "
            "folder and write nothing else. N is 1 to 1000 head rows per root table."
        ),
    ),
    sample_root: str = typer.Option(
        None,
        "--sample-root",
        metavar="TABLE",
        help="With --sample: the table whose first N rows start the sample.",
    ),
    otel_endpoint: str = typer.Option(
        None,
        "--otel-endpoint",
        help=(
            "Export OpenTelemetry traces of this run to the OTLP/HTTP traces URL of a "
            "collector you run (also DECOY_OTEL_ENDPOINT). Headers come only from "
            "DECOY_OTEL_HEADERS (name=value,...), which needs https unless the host is "
            "loopback. Standard OTEL_* variables are ignored. Needs decoy-cli\\[otel]."
        ),
    ),
) -> None:
    """Run a decoy pipeline from a YAML config.

    Use this to execute a masking or synthetic-generation job described in
    YAML. The engine handles its own logging per the YAML's `logging:`
    section; flags here only affect CLI-side output.

    Before it reads any source rows, `run` runs the whole `decoy validate`
    check (config, compile, preflight). A `--duckdb-source` relation is
    staged first, so the check sees the file the run reads. An error stops
    the run with the exit code
    `decoy validate` gives (1, or 5 for a capacity refusal); warnings are
    counted on stderr and never stop it. There is no flag to skip the check.
    """
    state = setup_output(json_, quiet, verbose)
    # `--all` takes no pipeline (a flag rule refuses `--all` with one before this runs).
    ref = None if all_ else resolve_pipeline(config, state, "run")
    _flow.execute(
        RunContext(
            state=state,
            pipeline=ref,
            all_=all_,
            cli=ctx,
            mode=mode,
            json_=json_,
            quiet=quiet,
            verbose=verbose,
            master_key=master_key,
            mask_secret=mask_secret,
            chunked=chunked,
            chunk_size=chunk_size,
            max_memory=max_memory,
            threads=threads,
            vault=vault,
            key_label=key_label,
            evidence_out=evidence_out,
            no_library=no_library,
            result=result,
            integrity_out=integrity_out,
            out_dir=out_dir,
            notify=notify,
            notify_on=notify_on,
            native=native,
            no_native=no_native,
            explain_plan=explain_plan,
            fidelity=fidelity,
            check_output=check_output,
            check_output_enforce=check_output_enforce,
            duckdb_source=duckdb_source,
            no_subset=no_subset,
            otel_endpoint=otel_endpoint,
            rows=rows,
            sample=sample,
            sample_root=sample_root,
        )
    )


# The epilog is wired by __main__ at command registration time; the
# docstring on `run` stays as the help body.
RUN_EPILOG = _RUN_EPILOG
