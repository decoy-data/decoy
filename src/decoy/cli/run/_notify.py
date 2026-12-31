"""`decoy run` side channels that must never change the run: `--notify` and telemetry."""

from __future__ import annotations

import os
from collections.abc import Callable
from datetime import datetime, timezone
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING, cast

import typer

from decoy._env_flags import env_int, whole_number_problem
from decoy._safe_messages import SafeMessageError, SinkMissError, engine_record, message_of
from decoy._safe_slots import is_decoy_class, token_slot
from decoy.cli import exit_codes
from decoy.cli.extras import MissingExtraError, translate_missing_extra
from decoy.cli.run._context import Disclosure, RunContext, UsageRefusal
from decoy.safe_url import display_location
from decoy.ui import stop_signals
from decoy.ui.output import OutputMode, is_reason_code
from decoy.ui.theme import warn

if TYPE_CHECKING:
    from decoy._safe_messages import SafeText
    from decoy.notify import RunStatus

_DEFAULT_SMTP_PORT = 587


class _OtelSettingsUsageError(SafeMessageError):
    """A refused --otel-endpoint / DECOY_OTEL_* setting; user error (exits EXIT_INPUT)."""


def _start_telemetry(flag_endpoint: str | None, state):
    """Build the trace exporter when --otel-endpoint or DECOY_OTEL_ENDPOINT asks for it.

    Neither set: `opentelemetry` is never imported, whatever `OTEL_*` holds. The flag
    without the `[otel]` extra raises into run's missing-extra arm; the env var alone
    only warns, so an exported variable cannot fail unrelated runs.
    """
    if flag_endpoint is not None:
        # An empty flag is refused, not read as "unset": falling through would export
        # to DECOY_OTEL_ENDPOINT while the operator believed the flag chose the target.
        if not flag_endpoint.strip():
            from decoy_engine.safe_output import SafeText

            raise _OtelSettingsUsageError(
                SafeText.const("--otel-endpoint is empty; give an OTLP/HTTP traces URL")
            )
        endpoint = flag_endpoint
    else:
        endpoint = os.environ.get("DECOY_OTEL_ENDPOINT")
        if not endpoint:
            return None
    try:
        from decoy import telemetry
    except ModuleNotFoundError as exc:
        if translate_missing_extra(exc) is None:
            raise
        if flag_endpoint is not None:
            # Own wording: the shared extras message says "this pipeline needs", but
            # here the trigger was the flag, not the pipeline.
            from decoy_engine.safe_output import SafeText

            raise MissingExtraError(
                "--otel-endpoint needs the otel extra, which is not installed. "
                "Add it with:  pip install decoy-cli[otel]",
                extra="otel",
                text=SafeText.const(
                    "[missing_extra] --otel-endpoint needs the otel extra, which is not "
                    "installed. Add it with:  pip install decoy-cli[otel]"
                ),
            ) from None
        if state.mode is not OutputMode.quiet:
            state.err_console.print(
                warn("warning:"),
                "DECOY_OTEL_ENDPOINT is set but the otel extra is not installed, so traces "
                "are off. Add it with:  pip install decoy-cli[otel]",
                markup=False,
            )
        return None
    refusal = None
    try:
        return telemetry.configure(
            endpoint,
            os.environ.get("DECOY_OTEL_HEADERS"),
            endpoint_setting="--otel-endpoint" if flag_endpoint else "DECOY_OTEL_ENDPOINT",
        )
    except telemetry.OtelSettingsError as exc:
        # The typed refusal names the setting only. Raised below, outside the handler, so no
        # chain carries the value.
        refusal = telemetry.settings_text(exc)
    raise _OtelSettingsUsageError(refusal)


def _begin_trace(otel, ctx: RunContext):
    """Open the `decoy.run` root span and its phase recorder; None when telemetry is off or
    the tracer fails. Telemetry never changes the run, so any failure here is swallowed.
    `ctx.close_trace` ends the span; `_flow.execute` calls it once the run is over."""
    if otel is None:
        return None
    try:
        from decoy import telemetry

        trace = telemetry.RunTrace(otel)
    except Exception:
        trace = None
    ctx.close_trace = partial(_end_trace, otel, trace, ctx=ctx)
    return trace


def run_reason(exc: BaseException) -> tuple[str, str]:
    """The reason code of a refused or failed run, and its `namespace.code` for a span.

    Neither names a Python class. An error with no code reads `unexpected_error`. A refusal of
    the pre-run check can name its finding by a check that holds a table name, so its code is
    given only when the engine registry knows it. A span holds registered codes only, so a
    code of the CLI's own reads `unregistered_reason` there.
    """
    from decoy_engine import reasons
    from decoy_engine.progress import safe_registered_code

    from decoy.cli.gate import PreRunCheckError

    try:
        record = engine_record(exc)
        own = None
        if isinstance(exc, PreRunCheckError):
            own = safe_registered_code(exc.code or exc.summary_code)
        elif is_decoy_class(type(exc)):
            own = getattr(exc, "code", None)
        code = "".join(own) if is_reason_code(own) else "".join(record.code)
        if code == record.code:
            return code, f"{record.namespace}.{code}"
        known = reasons.lookup(code)
        if not known:
            return code, f"decoy.{reasons.decoy.UNREGISTERED_REASON}"
        return code, f"{known[0].namespace}.{code}"
    except (AttributeError, ImportError, LookupError, RuntimeError, TypeError, ValueError):
        # A reason is a nicety: no failure to read it may change how the run ends.
        unknown = str(reasons.decoy.UNEXPECTED_ERROR)
        return unknown, f"decoy.{unknown}"


def resolve_reason(ctx: RunContext, exc: BaseException) -> tuple[str, str, str]:
    """`run_reason` and the error's class, once for the run. The first reader passes the error
    as the run's output names it, after any rewrite, and every later reader gets that answer."""
    if ctx.reason is None:
        ctx.reason = (*run_reason(exc), type(exc).__name__)
    return ctx.reason


def _succeeded(ended: BaseException | None) -> bool:
    """Whether the run ends with exit 0 or 4. A stop that a library swallowed still ends the
    process by its signal."""
    if stop_signals.received() is not None:
        return False
    if ended is None:
        return True
    return isinstance(ended, typer.Exit) and ended.exit_code in (
        exit_codes.EXIT_OK,
        exit_codes.EXIT_FINDINGS,
    )


def _finish_root(trace, ctx: RunContext, ended: BaseException | None) -> None:
    if _succeeded(ended):
        trace.finish(ok=True)
        return
    # An exit says only that the run failed; the reason was resolved where the error was.
    if ctx.reason is None and ended is not None and not isinstance(ended, typer.Exit):
        resolve_reason(ctx, ended)
    if ctx.reason is None:
        trace.finish(ok=False)
    else:
        trace.finish(ok=False, error_class=ctx.reason[2], reason=ctx.reason[1])


def _end_trace(otel, trace, *, ctx: RunContext, ended: BaseException | None) -> None:
    """Close the recorder, end the root and flush within the bounded budget. `ended` is what
    left `execute`, so the status is that of the run when it ends. It can never raise into the run."""
    if otel is None:
        return
    try:
        from decoy import telemetry

        try:
            if trace is not None:
                _finish_root(trace, ctx, ended)
        finally:
            telemetry.flush_bounded(otel)
    except Exception:
        pass


def parse_channels(ctx: RunContext) -> None:
    """Parse the `--notify` specs into `ctx.notify_channels`; a bad spec exits EXIT_INPUT."""
    # Parse --notify specs BEFORE the run (D3): a bad spec is a usage error
    # the user can fix, never a run failure. Notification is a side effect
    # appended after the run reaches its terminal state; it must never
    # change what the run itself does.
    ctx.notify_channels = []
    if ctx.notify:
        from decoy_engine.safe_output import SafeText

        from decoy.notify import NotifySpecError, parse_notify_spec

        refusal = None
        try:
            ctx.notify_channels = [parse_notify_spec(spec) for spec in ctx.notify]
        except NotifySpecError as exc:
            # Fixed text, never the spec. Raised below, outside this block, so it has no context.
            refusal = UsageRefusal(
                message_of(exc) or SafeText.const("--notify spec is not valid."), code=exc.code
            )
        if refusal is not None:
            raise refusal


def _smtp_port() -> tuple[int, str | None]:
    """The SMTP port from `DECOY_NOTIFY_SMTP_PORT` and, when it is not a whole number, the
    value-free message for the email channel. A bad port never stops the other channels."""
    try:
        return env_int("DECOY_NOTIFY_SMTP_PORT", _DEFAULT_SMTP_PORT), None
    except ValueError:
        return _DEFAULT_SMTP_PORT, whole_number_problem("DECOY_NOTIFY_SMTP_PORT")


def _sent_name(config_path: str) -> str:
    """The pipeline as a message names it: from its project root, or by its file name alone.
    A message leaves this computer, so it holds no folder above the project."""
    from decoy.cli.io import LayoutError, pipeline_label

    try:
        label = pipeline_label(Path(config_path))
    except (LayoutError, OSError):
        label = ""
    if not label or Path(label).is_absolute():
        label = Path(config_path).name
    return display_location(label)


def sent_word(exit_code: int) -> RunStatus:
    """The word a message and `--notify-on` use, from the run's one outcome word. A receiver
    already matches `success` and `failure`, so `ok` and `error` are sent as those."""
    word = exit_codes.outcome_word(exit_code)
    return cast("RunStatus", {"ok": "success", "error": "failure"}.get(word, word))


def notify_end(
    ctx: RunContext,
    exit_code: int,
    disclosure: Disclosure,
    *,
    error: BaseException | None = None,
) -> list[dict]:
    """The one call that notifies how a run ended: the success tail, a failed run, a refusal
    and a stopped run. A message about an `error` holds its reason code, never its text. A run
    sends at most once, and its documents say whether the message went out."""
    from decoy_engine.safe_output import SafeText

    summary = None
    if error is not None:
        code = resolve_reason(ctx, error)[0]  # also with no channel: the span reads it
        if getattr(ctx, "notify_channels", None):
            summary = SafeText.literal_template("{code}", names={"code": token_slot(code)})
    if not getattr(ctx, "notify_channels", None):  # none given, or stopped before they were read
        return []
    started = getattr(ctx, "notify_results", None)
    if started is not None:
        return started
    ctx.notify_results = []
    return _dispatch_run_notifications(
        ctx.notify_channels,
        notify_on=ctx.notify_on.value,
        status=sent_word(exit_code),
        disclosure=disclosure,
        config_path=None if error is not None else ctx.config_str,
        row_count=None if error is not None else ctx._notify_row_count,
        started_at=ctx._run_started_at,
        finished_at=datetime.now(timezone.utc),
        error_summary=summary,  # type: ignore[arg-type]
        state=ctx.state,
        record=ctx.add_cli_warning,
    )


def _record_reasons(results: list, record: Callable[[str, str], None] | None) -> None:
    """Each reason Decoy itself did not deliver for, as a warning of the run."""
    for r in results:
        if record is not None and r.reason is not None:
            record(r.reason, f"notify {r.kind} did not deliver: {r.detail}")


def _warn_outcomes(results: list, state) -> None:
    """One stderr line for each channel that did not deliver, and for a mail that went out
    unencrypted. The channel kind and fixed words only: the host is part of the target the user
    typed, and this line shows in every mode but --quiet."""
    if state.mode is OutputMode.quiet:
        return
    for r in results:
        if not r.delivered:
            detail = f": {r.detail}" if r.detail else "."
            line = f"notify {r.kind} did not deliver{detail}"
        elif r.kind == "email" and r.detail:
            line = f"notify {r.kind}: {r.detail}"
        else:
            continue
        state.err_console.print(warn("warning:"), line, markup=False)


def _dispatch_run_notifications(
    channels: list,
    *,
    notify_on: str,
    status: str,
    disclosure: Disclosure,
    config_path: str | None,
    row_count: int | None,
    started_at,
    finished_at,
    error_summary: SafeText | None,
    state,
    record: Callable[[str, str], None] | None = None,
) -> list[dict]:
    """Best-effort post-run notification fan-out (N3).

    Called AFTER the run reaches its terminal state (both the success tail
    and the failure tail call this). Never raises and never changes the
    run's own exit code: a channel failure only logs a stderr warning and
    is reflected in the returned per-channel results (D2 -- "alerting must
    never take a job down", mirrors dispatcher.py:14-17). Returns `[]`
    when no --notify channels were configured, or when --notify-on filters
    out this outcome. A restricted `disclosure` sends no config path, whatever the caller passes.
    """
    if not channels:
        return []

    from decoy.notify import SmtpConfig, build_run_event, dispatch, should_notify

    if not should_notify(notify_on, status):
        return []

    try:
        event = build_run_event(
            status=status,
            config_path=None
            if disclosure is Disclosure.RESTRICTED or config_path is None
            else _sent_name(config_path),
            row_count=row_count,
            started_at=started_at,
            finished_at=finished_at,
            error_summary=error_summary,
        )
        webhook_secret = os.environ.get("DECOY_NOTIFY_WEBHOOK_SECRET")
        smtp_port, smtp_problem = _smtp_port()
        smtp = SmtpConfig(
            host=os.environ.get("DECOY_NOTIFY_SMTP_HOST", ""),
            port=smtp_port,
            problem=smtp_problem,
            user=os.environ.get("DECOY_NOTIFY_SMTP_USER") or None,
            password=os.environ.get("DECOY_NOTIFY_SMTP_PASS") or None,
            from_addr=os.environ.get("DECOY_NOTIFY_SMTP_FROM") or None,
        )
        # The outcome is fixed: a stop from here does not change it, it only ends the send.
        stop_signals.finish_command()
        stop_signals.writing_report()
        with stop_signals.interruptible():
            results = dispatch(event, channels, webhook_secret=webhook_secret, smtp=smtp)
        _record_reasons(results, record)
        _warn_outcomes(results, state)
        entries: list[dict] = []
        for r in results:
            entry = {"kind": r.kind, "delivered": r.delivered}
            # The target host is part of the URL or address the user typed.
            if disclosure is not Disclosure.RESTRICTED:
                entry["target_host"] = r.target_host
            if r.reason is not None:
                entry["reason"] = r.reason
            entries.append(entry)
        return entries
    except SinkMissError:
        raise  # only under strict checks: a test must see the miss
    except Exception as exc:  # notify must never take the run down (D2)
        if state.mode is not OutputMode.quiet:
            # The type name only: the exception text can quote a URL, a header or a value.
            state.err_console.print(
                warn("warning:"), f"notify dispatch failed: {type(exc).__name__}", markup=False
            )
        return []
