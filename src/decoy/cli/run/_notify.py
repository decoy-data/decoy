"""`decoy run` side channels that must never change the run: `--notify` and telemetry."""

from __future__ import annotations

import os
from typing import TYPE_CHECKING

from decoy._env_flags import env_int, whole_number_problem
from decoy._safe_messages import SafeMessageError, SinkMissError, message_of
from decoy.cli.extras import MissingExtraError, translate_missing_extra
from decoy.cli.run._context import Disclosure, RunContext, UsageRefusal
from decoy.ui.output import OutputMode
from decoy.ui.theme import warn

if TYPE_CHECKING:
    from decoy._safe_messages import SafeText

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


def _begin_trace(otel):
    """Open the `decoy.run` root span and its phase recorder; None when telemetry is off or
    the tracer fails. Telemetry never changes the run, so any failure here is swallowed."""
    if otel is None:
        return None
    try:
        from decoy import telemetry

        return telemetry.RunTrace(otel)
    except Exception:
        return None


def _end_trace(otel, trace, *, ok: bool, error_class: str | None = None) -> None:
    """Close the recorder, end the root and flush within the bounded budget. Runs on every
    exit path after the exit code is decided, and can never raise into it."""
    if otel is None:
        return
    try:
        from decoy import telemetry

        try:
            if trace is not None:
                trace.finish(ok=ok, error_class=error_class)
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
            config_path=None if disclosure is Disclosure.RESTRICTED else config_path,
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
        results = dispatch(event, channels, webhook_secret=webhook_secret, smtp=smtp)
        if state.mode is not OutputMode.quiet:
            for r in results:
                if not r.delivered:
                    detail = f": {r.detail}" if r.detail else "."
                    # The channel kind and the outcome only: the host is part of the target the
                    # user typed, and this line shows in every mode but --quiet.
                    state.err_console.print(
                        warn("warning:"), f"notify {r.kind} did not deliver{detail}", markup=False
                    )
        if disclosure is Disclosure.RESTRICTED:
            # The target host is part of the URL or address the user typed.
            return [{"kind": r.kind, "delivered": r.delivered} for r in results]
        return [
            {"kind": r.kind, "delivered": r.delivered, "target_host": r.target_host}
            for r in results
        ]
    except SinkMissError:
        raise  # only under strict checks: a test must see the miss
    except Exception as exc:  # notify must never take the run down (D2)
        if state.mode is not OutputMode.quiet:
            # The type name only: the exception text can quote a URL, a header or a value.
            state.err_console.print(
                warn("warning:"), f"notify dispatch failed: {type(exc).__name__}", markup=False
            )
        return []
