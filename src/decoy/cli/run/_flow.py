"""The skeleton of a `decoy run`: the order of the phases, the error arm and the cleanup."""

import time
from datetime import datetime, timezone
from functools import partial
from typing import NoReturn

import typer
from rich.text import Text

from decoy._env_flags import RUN_ALL_QUIET
from decoy._safe_messages import message_of
from decoy.cli.exit_codes import parameter_is_input, run_exit_code
from decoy.cli.io import (
    INTEGRITY_WRITE_FAILED,
    LayoutError,
    leftover_scratch,
    mint_invocation_id,
    open_out_dir,
    scratch_run_line,
    write_run_report,
)
from decoy.cli.project import only_pipeline, run_all
from decoy.cli.run import (
    _deliver,
    _errors,
    _evidence,
    _execute,
    _prepare,
    _progress,
    _render,
    _result,
    _sample,
)
from decoy.cli.run._context import (
    DeliveryRefusal,
    IntegrityWriteRefusal,
    ParameterRefusal,
    RunContext,
    RunRefusal,
    UsageRefusal,
    parameter_fallback_text,
    sample_discarded,
)
from decoy.cli.run._notify import (
    _begin_trace,
    _start_telemetry,
    notify_end,
    parse_channels,
)
from decoy.cli.run._prepare import (
    _detect_mode,
    _has_kind,
    _load_raw_config,
    _refuse_fidelity_without_mask,
)
from decoy.cli.run._vault import _build_resolver
from decoy.ui import stdout_guard, stop_signals
from decoy.ui.output import OutputMode, detector_log
from decoy.ui.progress import memory_fit_notice, run_progress
from decoy.ui.theme import warn

# How each `run` option reaches an `--all` child. Every parameter of `run()` is in exactly one of
# these tables or in `NOT_FORWARDED`; `tests/e2e/project_layout/test_run_all.py` reads the
# signature and fails for a new option that is in none. Entries are (flag, RunContext field).
FORWARD_ENUMS = (("--mode", "mode"), ("--notify-on", "notify_on"))  # always sent, by value
FORWARD_VALUES = (  # sent when set
    ("--mask-secret", "mask_secret"),
    ("--chunk-size", "chunk_size"),
    ("--max-memory", "max_memory"),
    ("--threads", "threads"),
    ("--key-label", "key_label"),
    ("--otel-endpoint", "otel_endpoint"),
    ("--rows", "rows"),
    ("--sample", "sample"),
)
FORWARD_REPEATED = (("--notify", "notify"), ("--duckdb-source", "duckdb_source"))
FORWARD_SWITCHES = (  # sent when on
    ("-v", "verbose"),
    ("--chunked", "chunked"),
    ("--no-subset", "no_subset"),
    ("--no-library", "no_library"),
    ("--native", "native"),
    ("--no-native", "no_native"),
    ("--fidelity", "fidelity"),
    ("--check-output", "check_output"),
    ("--check-output-enforce", "check_output_enforce"),
)
# Options `--all` refuses (each names one file) are rows of `decoy.cli.usage.FLAG_RULES`, so no
# table here lists them; the census test reads them back through `usage.refused_with`.
# Handled apart from forwarding: `ctx`, `config` and `all_` pick the pipelines; the child always
# gets `--json`, so `json_` and `quiet` (mutually exclusive with it) are not passed; the master
# key goes by environment, never argv.
NOT_FORWARDED = ("ctx", "config", "all_", "json_", "quiet", "master_key")


def _child_flags(ctx: RunContext) -> list[str]:
    """The options each `--all` child gets, from the tables above."""
    flags: list[str] = []
    for flag, field in FORWARD_ENUMS:
        flags += [flag, getattr(ctx, field).value]
    for flag, field in FORWARD_VALUES:
        if getattr(ctx, field) is not None:
            flags += [flag, str(getattr(ctx, field))]
    for flag, field in FORWARD_REPEATED:
        for value in getattr(ctx, field):
            flags += [flag, value]
    return flags + [flag for flag, field in FORWARD_SWITCHES if getattr(ctx, field)]


def _refuse_bad_argv_key(ctx: RunContext) -> None:
    """Check `--master-key` and `--key-label` once, with the single-pipeline rule, before any child.

    A key given on argv that fails is a wrong command line: the refusal reaches the usage boundary
    (one error, exit 2) and no child starts, so nothing is generated and no empty
    `DECOY_MASTER_KEY` is forwarded. A key from the environment is left to each child, which
    classifies it as the environment's fault.
    """
    try:
        _build_resolver(ctx.master_key, ctx.key_label, None, ctx.state)
    except ParameterRefusal as exc:
        if not parameter_is_input(ctx.cli.get_parameter_source(exc.failed_param)):
            raise


def _fan_out(ctx: RunContext) -> NoReturn:
    """Run every pipeline of the project in its own child for `--all`, then exit.

    Outside the envelope: the parent binds no pipeline, and each child writes its own document.
    """
    _note_leftover_scratch(ctx)
    _refuse_bad_argv_key(ctx)
    key = {"DECOY_MASTER_KEY": ctx.master_key} if ctx.master_key is not None else {}
    if ctx.state.mode is OutputMode.quiet:
        key[RUN_ALL_QUIET] = "1"  # the child runs with --json, which cannot carry --quiet
    run_all(
        ctx.state,
        ctx.cli,
        flags=_child_flags(ctx),
        env=key,
    )


def _bind_pipeline(ctx: RunContext) -> None:
    """Settle which YAML this process runs (given, or the project's only one)."""
    ref = ctx.pipeline if ctx.pipeline is not None else only_pipeline(ctx.state, ctx.cli)
    ctx.pipeline, ctx.config, ctx.given_as = ref, ref.yaml, ref.given_as
    ctx.only_member = ref.only_member


def _close_trace(ctx: RunContext, *, ok: bool, error: BaseException | None = None) -> None:
    """End the root span. The first call decides how the run ended."""
    close, ctx.close_trace = ctx.close_trace, None
    if close is not None:
        close(ok=ok, error=error)


def _records_written(ctx: RunContext) -> int:
    """The last write of the run is done, so its trace is a success whatever follows: an exit
    for findings leaves by an exception. The exit the run ends with."""
    _close_trace(ctx, ok=True)
    return run_exit_code(None, blocking_failed=_deliver.blocking_failed(ctx))


def execute(ctx: RunContext) -> None:
    """Run the phases in order, and give every end of the run its document.

    A typed refusal (a bad `--notify`, a `--rows` that cannot run, the evidence write) and
    Ctrl-C end here with the envelope; the errors inside the run end in `_errors.fail`.
    """
    if ctx.all_:
        _fan_out(ctx)
    # Bound before the envelope, so every document it writes names the run's config.
    _bind_pipeline(ctx)
    ctx.invocation_id = mint_invocation_id()
    ctx.config_str = str(ctx.config)
    # First, so a refusal before the run starts has timings.
    ctx._run_started_at = datetime.now(timezone.utc)
    ctx.started = time.perf_counter()
    try:
        _phases(ctx)
        _close_trace(ctx, ok=True)  # a preview or a plan returns without records
    except RunRefusal as refusal:
        _close_trace(ctx, ok=False, error=refusal)
        _errors.refused(ctx, refusal)
    except KeyboardInterrupt:
        stop_signals.report_last(partial(_errors.interrupted, ctx))
        raise
    except Exception as exc:
        _close_trace(ctx, ok=False, error=exc)
        raise
    finally:
        _close_trace(ctx, ok=False)  # a stop; every other end has closed it
        with stop_signals.deferred():
            _deliver.release_target(ctx)
        stop_signals.report_last(partial(_deliver.show_cleanup, ctx))  # stderr may block


def _note_leftover_scratch(ctx: RunContext) -> None:
    """Say once, before this run makes any scratch, that an earlier run left some behind.

    Read-only and stderr only, so stdout and the exit code are the same with or without
    leftovers. Default mode only: `--quiet` asks for silence, and `--json` is how `run --all`
    starts each child, so a child that printed it would repeat the notice once per pipeline (the
    parent says it once in `_fan_out`).
    """
    if ctx.state.mode is not OutputMode.default:
        return
    line = scratch_run_line(leftover_scratch())
    if line is not None:
        ctx.state.err_console.print(warn("warning:"), Text(line))


def _phases(ctx: RunContext) -> None:
    """The phases in order. Everything after the `try` runs only on success."""
    parse_channels(ctx)

    ctx.raw, ctx.saved_findings, ctx.config_read_error, ctx.config_sha256 = _load_raw_config(
        ctx.config
    )
    ctx.raw_cfg = ctx.raw if isinstance(ctx.raw, dict) else None
    ctx.yaml_mode = _detect_mode(ctx.raw_cfg) or ctx.mode.value

    if ctx.sample is not None or ctx.sample_root is not None:
        _prepare.refuse_sample(ctx)
        _sample.require_project(ctx)
    if ctx.rows is not None:
        _prepare.refuse_preview(ctx)

    from_environment_text = None
    argv_refusal: ParameterRefusal | None = None
    try:
        ctx.resolver = _build_resolver(ctx.master_key, ctx.key_label, ctx.raw_cfg, ctx.state)
    except ParameterRefusal as exc:
        # The parameter that failed decides: a bad `DECOY_MASTER_KEY` is the environment's fault
        # (exit 1, raised after this block so it carries no `__context__`); a bad or missing flag
        # on argv is a wrong command line (exit 2, the run result is the one document written).
        if parameter_is_input(ctx.cli.get_parameter_source(exc.failed_param)):
            from_environment_text = message_of(exc) or parameter_fallback_text()
        else:
            argv_refusal = exc
    # Acted on outside the `except` block, so the exit carries no `__context__`.
    if argv_refusal is not None:
        _errors.bad_parameter(ctx, argv_refusal)
    if from_environment_text is not None:
        raise UsageRefusal(from_environment_text)
    if ctx.fidelity and ctx.raw_cfg is not None and not _has_kind(ctx.raw_cfg, "columns"):
        _refuse_fidelity_without_mask(ctx.raw_cfg)

    ctx.post_validation = ctx.check_output or ctx.check_output_enforce
    ctx._report_flags = ctx.fidelity or ctx.post_validation

    finished = False
    plan = None
    _otel = _trace = _failure = None
    try:
        # F30: refuse a bad telemetry setting before any work.
        _otel = _start_telemetry(ctx.otel_endpoint, ctx.state)
        _trace = _begin_trace(_otel, ctx)
        # One sink for the engine; the display is one consumer of it (a job log joins in L5b).
        ctx.progress = _progress.build()
        ctx.progress.add(_result.collect(ctx))
        with (
            run_progress(ctx.state, f"Running {ctx.yaml_mode}...") as display,
            stop_signals.cleanup_scopes() as _scopes,
        ):
            ctx.progress.add(display.on_event)
            ctx.progress.add(memory_fit_notice(ctx.state))
            _scopes.enter_context(detector_log(ctx.state, ctx.verbose))
            if _trace is not None:
                # `run_pipeline(progress=...)` binds its sink over any outer binding, so the
                # trace recorder rides on the fan-out for every call, `--chunked` included
                # (it is the strict stream inside `run_pipeline`).
                from decoy_engine.progress import use_progress

                ctx.progress.add(_trace.recorder.on_event)
                _scopes.enter_context(use_progress(_trace.recorder))
            if ctx.sample is not None:
                _sample.prepare_sample(ctx, _scopes)
            # A plan opens nothing: `--out-dir` is accepted and left alone.
            if ctx.rows is None and ctx.out_dir is not None and not ctx.explain_plan:
                failed = False
                try:
                    ctx.layout = open_out_dir(ctx.out_dir)
                except LayoutError:
                    failed = True
                if failed:
                    raise _errors.OutDirUsageError()
            if ctx.rows is None:
                _note_leftover_scratch(ctx)
                _prepare.prepare(ctx, _scopes)
                if ctx.explain_plan:
                    plan = _execute.explain(ctx)
                else:
                    _sample.attach_request(ctx)
                    _execute.execute(ctx)
            else:
                _prepare.prepare_preview(ctx)
                _execute.execute_preview(ctx)
        finished = True
    except Exception as exc:
        _failure = exc
        if ctx.sample is None and ctx._sink is not None and ctx._sink.settled():
            # Delivered before this error, whatever it is (a teardown fault, a late writer, an
            # exit raised on the way out): the run stays delivered, with one cleanup warning, and
            # takes the success tail. `BaseException` is not caught, so Ctrl-C still propagates.
            _deliver.note_cleanup(ctx)
            finished = True
        elif isinstance(exc, typer.Exit | UsageRefusal | DeliveryRefusal):
            # An inner exit already set its code, and a usage or delivery refusal ends in
            # `execute` with the envelope; `finally` still cleans up.
            raise
        else:
            # Before the failure document is built, so it names nothing the folder held.
            _sample.discard_scratch(ctx)
            _errors.fail(ctx, exc)
    finally:
        with stop_signals.deferred():
            # A run that failed before writing anything leaves no empty run folder.
            if not finished and ctx.layout is not None:
                ctx.layout.abandon()
            if not finished:
                _sample.discard_scratch(ctx)
        # A failed run is over. One that finished still writes records, which can fail.
        if not finished:
            _close_trace(ctx, ok=False, error=_failure)

    ctx.elapsed = time.perf_counter() - ctx.started

    if ctx.rows is not None:
        # A preview writes no evidence and sends no notification.
        _render.finish_preview(ctx)
        return

    if plan is not None:
        # A plan is not a run: no sample, report, evidence, `LATEST` or notification.
        _render.finish_plan(ctx, plan)
        return

    _sample.settle(ctx)
    # Chosen once, now that delivery has settled: the evidence line, the stored records, the
    # notification and the render all share it.
    disclosure = _deliver.completed_disclosure(ctx)
    if sample_discarded(ctx):
        pass  # blocked: the folder is gone, so no report, evidence or pointer follows
    elif ctx._sink is None or ctx._sink.mode == "in_place":
        # No strict stage (a fixed folder or a run folder on a host without the
        # engine's lock): the report and evidence follow the outputs and `LATEST` moves last, as
        # before the sink.
        failed = write_run_report(ctx._post_scan, ctx._post_scan_file, ctx.config_sha256)
        if failed is not None:
            _sample.discard_scratch(ctx)  # the last write that can fail ends a sample
            raise IntegrityWriteRefusal(failed, code=INTEGRITY_WRITE_FAILED)
        if ctx._post_scan is not None:
            ctx._report_published = ctx._post_scan_file
        _evidence.write_evidence(ctx, disclosure)
        _render.commit_latest(ctx)

    ended = _records_written(ctx)
    ctx.notify_results = notify_end(ctx, ended, disclosure)

    if ctx._sink is not None and ctx._sink.confirmed and not sample_discarded(ctx):
        stdout_guard.note_outputs_published()
    _render.finish(ctx, disclosure)
