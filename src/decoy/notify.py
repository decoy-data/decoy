"""Best-effort run-notification channels: webhook, Slack, email (N3).

Mirrors decoy-platform's `api/notifications/dispatcher.py` -- the
`job_completed` event shape (`dispatcher.py:202`) and the webhook / Slack
transport + N2c retry policy (`dispatcher.py:501` / `:624`) -- rather than
importing it: the platform's `dispatch_for_event` needs a SQLAlchemy
`Session` and `api.config.settings` / `api.models.NotificationRule`, none
of which exist in a standalone CLI run. This module parameterizes the
target and signing key directly instead of pulling them off a persisted
`NotificationRule` row. See `platform-main-merge/api/notifications/
dispatcher.py` for the mirrored source; every non-stdlib behavior below
cites its line anchor.

Deliberately NOT mirrored: the platform's `_send_email` call convention.
`dispatcher.py:600`'s `_send_email` calls
`api/auth/email.py:send_email(rule.channel_target, subject, body)` --
three positional args against the real signature
`send_email(db, *, to, subject, body, html_body=None)`. That is a
signature mismatch that raises `TypeError`, silently swallowed by
`_deliver`'s broad `except Exception`, so the platform's email channel is
effectively broken today. This module's `send_email` is a fresh stdlib
`smtplib` implementation (mirroring `api/auth/email.py`'s STARTTLS +
login pattern, which IS correct in isolation), not a port of that broken
call site.

Redaction is by construction, mirroring `_outcome_facts`'s discipline
(`dispatcher.py:129-150`, `:137-142`): `build_run_event` returns facts
only -- kind, severity, timestamp, a human `detail` string, status, row
count, timings, and the pipeline config path -- never source or output
cell values, and never a secret (webhook URL, HMAC key, SMTP password).
Log hygiene follows the same rule: `NotifyResult.target_host` is a
host/domain only, no port, never the full URL or address (see `_host_only` /
`_redact_email`).

Best-effort, always: `dispatch()` never raises. A channel failure is
recorded in its `NotifyResult` and logged via `logger.warning`; it never
propagates to the caller. This mirrors the platform's own rule
(`dispatcher.py:14-17`): "alerting must never take a job down." The CLI's
`decoy run --notify` wraps the call site in its own try/except as a second
line of defense (belt and suspenders), but this module's own contract
already guarantees it.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import smtplib
import ssl
import time
import urllib.error
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from email.mime.text import MIMEText
from typing import Any, Callable, Literal

from decoy_engine.safe_output import SafeRecordFilter, SafeText, scan_locator

from decoy import _outbound
from decoy._safe_messages import checked, render, store_text, token_text
from decoy.safe_url import safe_url_parts

logger = logging.getLogger(__name__)
# Records logged on this logger print no exception text or raw %-args; a handler-level filter
# would miss them when a host program attaches its own handler.
logger.addFilter(SafeRecordFilter())

ChannelKind = Literal["webhook", "slack", "email"]
RunStatus = Literal["success", "failure"]

_VALID_CHANNEL_KINDS: frozenset[str] = frozenset({"webhook", "slack", "email"})

# N2c retry constants, ported verbatim from
# platform-main-merge/api/notifications/dispatcher.py:86-88 so CLI webhook
# delivery behavior matches the platform's.
_WEBHOOK_MAX_RETRIES: int = 3
_WEBHOOK_BACKOFF_BASE_SECS: float = 1.0
_WEBHOOK_MAX_BACKOFF_SECS: float = 16.0

# The port whose connection is TLS from the first byte (RFC 8314); any other starts plain.
_IMPLICIT_TLS_PORT: int = 465

# What a channel says when Decoy itself decided not to deliver, and the code `--json` and the
# run result carry for it.
_NEEDS_ENCRYPTION = (
    "the mail server offers no encrypted connection, so the password was not sent "
    "and no mail was sent"
)
_BAD_CERTIFICATE = (
    "the mail server's certificate could not be checked, so the password was not sent "
    "and no mail was sent"
)
_REDIRECTED = "the server answered with a redirect, which is not followed"
_REASON_CODES: dict[str, str] = {
    _NEEDS_ENCRYPTION: "notify_password_needs_encryption",
    _BAD_CERTIFICATE: "notify_certificate_refused",
    _REDIRECTED: "notify_redirect_not_followed",
}
_UNENCRYPTED = "sent over an unencrypted connection"

# How to give each kind its secret, for the refusal of a secret in the address.
_SECRET_HINTS: dict[str, SafeText] = {
    "webhook": SafeText.const(
        "To let the receiver check the sender, set DECOY_NOTIFY_WEBHOOK_SECRET: "
        "Decoy signs each body with it."
    ),
    "slack": SafeText.const(
        "Give the incoming webhook URL as Slack shows it: its token is in the path."
    ),
}


class NotifySpecError(ValueError):
    """A `--notify` spec string did not parse.

    Raised for an unknown channel kind, a missing target or a URL scheme the channel does
    not allow. The text is fixed: a spec can hold a webhook token, so it is never echoed.
    `code` is the `--json` error code. The caller (`decoy run`) catches this BEFORE the
    pipeline runs and exits EXIT_INPUT (D3): a bad spec is a usage error, never a run
    failure.
    """

    def __init__(self, message: object, code: str = "notify_spec_invalid") -> None:
        # Typed text is kept for the run's refusal; a plain `str` still reads as before.
        if isinstance(message, str):
            super().__init__(message)
        else:
            store_text(self, message)
            super().__init__(str(message))
        self.code = code


@dataclass(frozen=True)
class NotifyChannel:
    kind: ChannelKind
    target: str  # URL for webhook/slack; address for email


@dataclass(frozen=True)
class NotifyResult:
    kind: ChannelKind
    target_host: str  # host/domain only, no port -- never the full URL or address
    delivered: bool
    detail: str | None = None  # short, non-secret diagnostic
    reason: str | None = None  # a fixed code, when Decoy itself decided not to deliver


@dataclass(frozen=True)
class SmtpConfig:
    """SMTP transport config, read from env vars by the caller (D3).

    Field names mirror the platform's `AppSettings` SMTP columns
    (`api/models.py:1271-1275`: smtp_host/smtp_port/smtp_user/smtp_pass/
    smtp_from) so the two channel models stay conceptually aligned.
    """

    host: str
    port: int = 587
    user: str | None = None
    password: str | None = None
    from_addr: str | None = None
    # A value-free message when the env settings are unusable (a bad port). The email channel
    # reports it and the other channels still send.
    problem: str | None = None

    @property
    def configured(self) -> bool:
        return bool(self.host and self.from_addr)


def parse_notify_spec(spec: str) -> NotifyChannel:
    """Parse a `kind:target` --notify spec into a NotifyChannel.

    `kind` is one of webhook/slack/email (mirrors the platform's
    `ChannelKind`, `router.py:63`); `target` is everything after the
    first colon, so a webhook/slack URL's own `://` survives the split.
    Raises NotifySpecError on an unknown kind or empty target.
    """
    if ":" not in spec:
        raise NotifySpecError(
            SafeText.const("--notify expects 'kind:target' (kind in webhook, slack, email).")
        )
    kind, target = spec.split(":", 1)
    kind = kind.strip().lower()
    target = target.strip()
    if kind not in _VALID_CHANNEL_KINDS:
        raise NotifySpecError(SafeText.const("--notify kind must be one of webhook, slack, email."))
    if not target:
        raise NotifySpecError(
            SafeText.literal_template(
                "--notify {kind}: target is empty.", texts={"kind": token_text(kind)}
            )
        )
    if kind != "email":
        purpose: _outbound.Purpose = "notify_webhook" if kind == "webhook" else "notify_slack"
        try:
            _outbound.check_scheme(target, purpose)
            refused = False
        except _outbound.OutboundRefused:
            refused = True
        if refused:
            allowed = " or ".join(_outbound.allowed_schemes(purpose))
            raise NotifySpecError(
                SafeText.literal_template(
                    "--notify {kind}: the URL scheme is not allowed (use {allowed}).",
                    texts={"kind": token_text(kind), "allowed": token_text(allowed)},
                ),
                code="notify_url_scheme_refused",
            )
        if _secret_in_address(target):
            raise NotifySpecError(
                SafeText.literal_template(
                    "--notify {kind}: the URL holds a user name or password, or a host that "
                    "cannot be read. Give the URL without it. {hint}",
                    texts={
                        "kind": token_text(kind),
                        "hint": _SECRET_HINTS[kind],
                    },
                ),
                code="notify_url_credentials_refused",
            )
    return NotifyChannel(kind=kind, target=target)  # type: ignore[arg-type]


def _secret_in_address(url: str) -> bool:
    """Whether the part of `url` before its query holds a credential, by the engine's one reading
    of a locator. A token in the path or the query is how a webhook is meant to be given."""
    scan = scan_locator(url.partition("?")[0].partition("#")[0])
    return scan.carries_credentials or scan.published is None


def should_notify(notify_on: str, status: RunStatus) -> bool:
    """Filter for --notify-on {success, failure, always} (D3).

    Mirrors the platform's job_completed `condition_args {"status": [...]}`
    filter (`dispatcher.py:677-707`): an empty/absent filter fires on both
    terminal outcomes; here "always" is the explicit spelling of that.
    """
    if notify_on == "always":
        return True
    return notify_on == status


def build_run_event(
    *,
    status: RunStatus,
    config_path: str | None,
    row_count: int | None,
    started_at: datetime | None,
    finished_at: datetime | None,
    run_id: str | None = None,
    error_summary: SafeText | None = None,
    occurred_at: datetime | None = None,
) -> dict[str, Any]:
    """Build the CLI's run-outcome event.

    Mirrors the platform's `job_completed` event
    (`dispatcher.py:202-241`) -- the terminal-outcome-agnostic shape that
    carries the actual status, so a single notification config covers
    "alert on success and/or failure" the same way a `job_completed` rule
    with a `condition_args.status` filter does on the platform. Field
    substitutions for the CLI's job-less context: `config` (the pipeline
    path) and an optional `run_id` (the local catalog run id, when one was
    recorded) replace the platform's `job_id`/`pipeline_id`/`job_url` (the
    CLI has no job id or web deep-link).

    Facts only (mirrors `_outcome_facts`, `dispatcher.py:129-150`): never
    source or output cell values, never a secret. `error_summary`, when
    given, is folded VERBATIM into the outbound `detail` string, exactly
    like the platform's `make_job_failed_event` (`dispatcher.py:101-126`).
    Because `detail` is POSTed to third-party channels, the caller passes a
    reason code, never a raw engine error string: engine exceptions can
    quote source-row cell values verbatim. `config_path` is sent as it is,
    so the caller passes a name that holds no folder of this computer.
    """
    if occurred_at is None:
        occurred_at = datetime.now(timezone.utc)
    severity = "error" if status == "failure" else "info"
    # A failure names no config: the caller passes None, so the recipient gets the outcome, the
    # counts and the fixed summary only (the path is an operand of the failed run).
    detail = f"decoy run {status}" if config_path is None else f"decoy run {status}: {config_path}"
    if row_count is not None:
        detail += f" ({row_count} rows)"
    if error_summary is not None:
        detail += f" - {render(checked(error_summary, site='notify.build_run_event'))}"
    return {
        "kind": "run_completed",
        "severity": severity,
        "occurred_at": occurred_at.isoformat(),
        "detail": detail,
        "status": status,
        "config": config_path,
        "run_id": run_id,
        "row_count": row_count,
        "started_at": started_at.isoformat() if started_at else None,
        "finished_at": finished_at.isoformat() if finished_at else None,
    }


# ── channels ─────────────────────────────────────────────────────────────


def send_webhook(
    url: str,
    event: dict[str, Any],
    *,
    secret_key: str | None = None,
    _sleep: Callable[[float], None] = time.sleep,
    _max_retries: int = _WEBHOOK_MAX_RETRIES,
) -> tuple[bool, str | None]:
    """POST `event` as JSON to `url`.

    Mirrors `_send_webhook` (`dispatcher.py:501-597`) verbatim: same
    headers (`X-Decoy-Signature`, `X-Decoy-Event-Kind`,
    `X-Decoy-Delivery-Id`), same stable per-call `delivery_id` (uuid4) for
    at-least-once dedup, same N2c retry policy (5xx / URLError retried
    with exponential backoff up to `_max_retries`; 4xx is a permanent
    rejection and is not retried).

    D3: signing is conditional on `secret_key`. The platform always signs
    (it always has `settings.secret_key`); the CLI may not have
    DECOY_NOTIFY_WEBHOOK_SECRET configured, in which case the request is
    sent unsigned and the caller is told so via the returned detail
    string (never silently). Returns (delivered, detail).
    """
    delivery_id = str(uuid.uuid4())
    body = dict(event)
    body["delivery_id"] = delivery_id
    raw = json.dumps(body, separators=(",", ":"), sort_keys=True).encode("utf-8")
    headers = {
        "Content-Type": "application/json",
        "X-Decoy-Event-Kind": event.get("kind", ""),
        "X-Decoy-Delivery-Id": delivery_id,
    }
    signed = secret_key is not None
    if signed:
        signature = hmac.new(secret_key.encode("utf-8"), raw, hashlib.sha256).hexdigest()
        headers["X-Decoy-Signature"] = f"sha256={signature}"

    for attempt in range(_max_retries):
        try:
            with _outbound.open_url(
                url, purpose="notify_webhook", data=raw, method="POST", headers=headers, timeout=8
            ) as resp:
                status_code = resp.status
                if 200 <= status_code < 300:
                    return True, (
                        None
                        if signed
                        else "delivered unsigned (DECOY_NOTIFY_WEBHOOK_SECRET not set)"
                    )
                if 400 <= status_code < 500:
                    logger.warning("webhook returned HTTP %s (4xx, not retrying)", status_code)
                    return False, f"http {status_code}"
                logger.warning(
                    "webhook returned HTTP %s (attempt %d/%d)",
                    status_code,
                    attempt + 1,
                    _max_retries,
                )
        except _outbound.OutboundRefused as exc:
            logger.warning("webhook refused: %s", exc.code)
            return False, exc.code
        except urllib.error.URLError as exc:
            if _is_redirect(exc):
                return False, _REDIRECTED
            logger.warning(
                "webhook unreachable (attempt %d/%d): %s",
                attempt + 1,
                _max_retries,
                type(exc).__name__,
            )
        if attempt < _max_retries - 1:
            delay = min(_WEBHOOK_BACKOFF_BASE_SECS * (2**attempt), _WEBHOOK_MAX_BACKOFF_SECS)
            _sleep(delay)
    return False, "delivery failed after retries"


def _is_redirect(exc: urllib.error.URLError) -> bool:
    """A 3xx answer. The request is not sent again, to the new address or the old one."""
    return isinstance(exc, urllib.error.HTTPError) and 300 <= exc.code < 400


def send_slack(url: str, event: dict[str, Any]) -> tuple[bool, str | None]:
    """POST a Slack incoming-webhook payload (`text` + `blocks`).

    Mirrors `_send_slack` (`dispatcher.py:624-663`): same transport
    (plain POST, no HMAC -- the URL itself is Slack's auth), same
    `text`/`blocks` body shape, no retry (Slack incoming webhooks are
    fire-and-forget; the platform does not retry this channel either).
    """
    sev = event.get("severity", "info")
    emoji = "[!]" if sev == "error" else ("[w]" if sev == "warning" else "[i]")
    detail = event.get("detail", "A decoy run notification fired.")
    body: dict[str, Any] = {"text": f"{emoji} Decoy: {detail}"}
    fields: list[dict[str, str]] = []
    if event.get("config"):
        fields.append({"type": "mrkdwn", "text": f"*Config:* {event['config']}"})
    if event.get("status"):
        fields.append({"type": "mrkdwn", "text": f"*Status:* {event['status']}"})
    if event.get("occurred_at"):
        fields.append({"type": "mrkdwn", "text": f"*When:* {event['occurred_at']}"})
    if fields:
        body["blocks"] = [
            {"type": "section", "text": {"type": "mrkdwn", "text": body["text"]}},
            {"type": "section", "fields": fields},
        ]
    raw = json.dumps(body).encode("utf-8")
    try:
        with _outbound.open_url(
            url,
            purpose="notify_slack",
            data=raw,
            method="POST",
            headers={"Content-Type": "application/json"},
            timeout=10,
        ) as resp:
            delivered = 200 <= resp.status < 300
            return delivered, None if delivered else f"http {resp.status}"
    except _outbound.OutboundRefused as exc:
        logger.warning("slack webhook refused: %s", exc.code)
        return False, exc.code
    except urllib.error.URLError as exc:
        if _is_redirect(exc):
            return False, _REDIRECTED
        logger.warning("slack webhook unreachable: %s", type(exc).__name__)
        return False, "unreachable"


def _mail_message(to_addr: str, from_addr: str, event: dict[str, Any]) -> MIMEText:
    sev = str(event.get("severity", "info")).upper()
    subject = f"[Decoy / {sev}] {event.get('kind', 'run')}"
    lines = [
        str(event.get("detail", "A decoy run notification fired.")),
        "",
        f"Status: {event.get('status', '')}",
    ]
    if event.get("config"):
        lines.append(f"Config: {event['config']}")
    if event.get("row_count") is not None:
        lines.append(f"Rows: {event['row_count']}")
    msg = MIMEText("\n".join(lines), "plain")
    msg["Subject"] = subject
    msg["From"] = from_addr
    msg["To"] = to_addr
    return msg


def _start_tls(server, context: ssl.SSLContext | None) -> bool:
    """Switch `server` to TLS where it offers STARTTLS. Whether the connection is now encrypted."""
    server.ehlo()
    if not server.has_extn("starttls"):
        return False
    server.starttls(context=context)  # raises unless the server switched to TLS
    server.ehlo()
    return True


def send_email(
    to_addr: str,
    event: dict[str, Any],
    *,
    smtp: SmtpConfig | None,
) -> tuple[bool, str | None]:
    """Send a plain-text email via stdlib smtplib.

    A fresh implementation (TLS where offered + optional login), NOT a
    port of the platform's broken `_send_email` call site (see module
    docstring). Mirrors `api/auth/email.py`'s send pattern, which is
    correct in isolation. Returns (delivered, detail); "email not
    configured" is a best-effort failure, not a run failure (D3).

    Port 465 is TLS from the start; any other port uses STARTTLS when the
    server advertises it. A password is sent only over TLS with a checked
    certificate. Without a user name and password nothing secret is sent, so
    the mail goes out with or without TLS, and no certificate is checked; a
    mail that went out unencrypted says so in the returned detail.
    """
    if smtp is not None and smtp.problem is not None:
        return False, smtp.problem
    if smtp is None or not smtp.configured:
        return False, "email not configured (set DECOY_NOTIFY_SMTP_HOST / DECOY_NOTIFY_SMTP_FROM)"

    msg = _mail_message(to_addr, str(smtp.from_addr), event)
    login = (smtp.user, smtp.password) if smtp.user and smtp.password else None
    implicit = smtp.port == _IMPLICIT_TLS_PORT
    try:
        # `smtplib` checks no certificate unless it is handed a context.
        context = ssl.create_default_context() if login else None
        connection = (
            smtplib.SMTP_SSL(smtp.host, smtp.port, timeout=10, context=context)
            if implicit
            else smtplib.SMTP(smtp.host, smtp.port, timeout=10)
        )
        with connection as server:
            encrypted = implicit or _start_tls(server, context)
            if login:
                if not encrypted:
                    return False, _NEEDS_ENCRYPTION
                server.login(*login)
            server.send_message(msg)
        return True, None if encrypted else _UNENCRYPTED
    except ssl.SSLCertVerificationError:
        logger.warning("SMTP certificate check failed")
        return False, _BAD_CERTIFICATE
    except Exception as exc:
        logger.warning("SMTP send failed: %s", type(exc).__name__)
        return False, "smtp send failed"


# ── fan-out ──────────────────────────────────────────────────────────────


def dispatch(
    event: dict[str, Any],
    channels: list[NotifyChannel],
    *,
    webhook_secret: str | None = None,
    smtp: SmtpConfig | None = None,
) -> list[NotifyResult]:
    """Fan `event` out to every configured channel, best-effort.

    Never raises: each channel is wrapped in its own try/except (mirrors
    `_deliver`, `dispatcher.py:473-498`, "alerting must never take a job
    down", `:14-17`). A channel failure is recorded in its NotifyResult and
    logged, not propagated. The caller (`decoy run --notify`) never has
    its own exit code changed by a channel failure.
    """
    results: list[NotifyResult] = []
    for ch in channels:
        host = (
            _host_only(ch.target) if ch.kind in ("webhook", "slack") else _redact_email(ch.target)
        )
        try:
            if ch.kind == "webhook":
                delivered, detail = send_webhook(ch.target, event, secret_key=webhook_secret)
            elif ch.kind == "slack":
                delivered, detail = send_slack(ch.target, event)
            else:
                delivered, detail = send_email(ch.target, event, smtp=smtp)
        except Exception as exc:
            logger.warning("notify channel %s failed: %s", ch.kind, type(exc).__name__)
            delivered, detail = False, "unexpected error"
        results.append(
            NotifyResult(
                kind=ch.kind,
                target_host=host,
                delivered=delivered,
                detail=detail,
                reason=None if delivered else _REASON_CODES.get(detail or ""),
            )
        )
    return results


# ── log-hygiene helpers (D3) ───────────────────────────────────────────────


def _host_only(url: str) -> str:
    """The bare host (or IPv6 literal in brackets), never the port, the full URL (which may
    carry an auth token in its path or query string, e.g. a Slack incoming-webhook URL) or
    `user:password@`."""
    parts = safe_url_parts(url)
    return parts.host if parts else "(unknown host)"


def _redact_email(addr: str) -> str:
    """Domain only, never the full address.

    The one formatter for every email target (status and SMTP log). It names a
    domain only when the target is exactly one `local@domain` address; a
    comma list, an empty part or any malformed input gets a fixed redaction, so
    no recipient can ride along in the domain part.
    """
    local, sep, domain = addr.partition("@")
    if sep and local and domain and not (set(addr) & _EMAIL_UNSAFE) and "@" not in domain:
        return "***@" + domain
    return "(redacted)"


_EMAIL_UNSAFE = frozenset(",;<>()\"' \t\r\n")


__all__ = [
    "NotifyChannel",
    "NotifyResult",
    "NotifySpecError",
    "SmtpConfig",
    "build_run_event",
    "dispatch",
    "parse_notify_spec",
    "send_email",
    "send_slack",
    "send_webhook",
    "should_notify",
]
