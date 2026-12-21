"""AC1a N1: the run failure notice carries the typed label, never the exception text."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

import pytest
from decoy_engine.safe_output import WITHHELD, SafeText, strict_checks

from decoy import notify
from decoy._safe_messages import SinkMissError, label_of
from decoy.cli.run._context import Disclosure
from decoy.cli.run._notify import _dispatch_run_notifications
from decoy.ui.output import setup_output

CANARY = "DECOY_CANARY_F31_7Q4Z"


@pytest.fixture
def sent(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, Any]]:
    """Fake webhook, Slack and SMTP transports; each delivery records its event."""
    events: list[dict[str, Any]] = []

    def deliver(kind: str):
        def send(*args: object, **kwargs: object):
            event = next(a for a in (*args, *kwargs.values()) if isinstance(a, dict))
            events.append({**event, "channel": kind})
            return True, None

        return send

    monkeypatch.setattr(notify, "send_webhook", deliver("webhook"))
    monkeypatch.setattr(notify, "send_slack", deliver("slack"))
    monkeypatch.setattr(notify, "send_email", deliver("email"))
    monkeypatch.setenv("DECOY_NOTIFY_SMTP_HOST", "smtp.example.test")
    monkeypatch.setenv("DECOY_NOTIFY_SMTP_FROM", "decoy@example.test")
    return events


def _dispatch(summary: object) -> list[dict]:
    channels = [
        notify.NotifyChannel("webhook", "https://hooks.example.test/x"),
        notify.NotifyChannel("slack", "https://hooks.example.test/y"),
        notify.NotifyChannel("email", "ops@example.test"),
    ]
    return _dispatch_run_notifications(
        channels,
        notify_on="always",
        status="failure",
        disclosure=Disclosure.RESTRICTED,
        config_path="p.yaml",
        row_count=None,
        started_at=None,
        finished_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
        error_summary=summary,  # type: ignore[arg-type]
        state=setup_output(False, False, False),
    )


def test_n1_each_channel_gets_one_delivery_with_the_label(sent: list[dict]) -> None:
    results = _dispatch(label_of(ValueError(CANARY)))
    assert sorted(r["kind"] for r in results) == ["email", "slack", "webhook"]
    assert sorted(e["channel"] for e in sent) == ["email", "slack", "webhook"]
    for event in sent:
        assert event["detail"].endswith(" - ValueError")
        assert CANARY not in str(event)


def test_n1_no_summary_adds_no_separator(sent: list[dict]) -> None:
    _dispatch(None)
    assert sent and all(" - " not in e["detail"] for e in sent)


@pytest.mark.plain_sink_text
def test_n1_a_miss_in_production_sends_the_fixed_text(sent: list[dict]) -> None:
    _dispatch(CANARY)
    assert sent and all(e["detail"].endswith(" - Operation failed.") for e in sent)
    assert CANARY not in str(sent)


def test_n1_a_strict_miss_escapes_dispatch_with_no_delivery(sent: list[dict]) -> None:
    with strict_checks(), pytest.raises(SinkMissError):
        _dispatch(WITHHELD)
    assert sent == []


def test_n1_the_summary_type_is_safe_text() -> None:
    assert isinstance(label_of(KeyError("k")), SafeText)


def test_a_restricted_run_sends_no_config_and_no_host(sent: list[dict]) -> None:
    results = _dispatch(None)
    assert all(e["config"] is None and "p.yaml" not in e["detail"] for e in sent)
    assert all("target_host" not in r for r in results)
