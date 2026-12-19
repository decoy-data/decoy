"""AC1a B1: each of the five boundaries runs the check, and a miss under strict names the site."""

from __future__ import annotations

from datetime import datetime, timezone
from types import SimpleNamespace

import pytest
from decoy_engine.safe_output import WITHHELD, strict_checks

from decoy._safe_messages import SinkMissError, legacy_text
from decoy.cli.gate._layers import GateFinding
from decoy.cli.gate._run import _message
from decoy.cli.preflight._result import _CheckResult
from decoy.cli.run import _result
from decoy.notify import build_run_event
from decoy.ui.output import emit_error, setup_output


def _site_of(call) -> str:
    with strict_checks(), pytest.raises(SinkMissError) as caught:
        call()
    return caught.value.site


def test_emit_error_checks_message_and_hint() -> None:
    state = setup_output(False, False, False)
    assert _site_of(lambda: emit_error(state, "x", WITHHELD)) == "ui.emit_error"  # type: ignore[arg-type]
    assert (
        _site_of(lambda: emit_error(state, "x", "ok", hint=WITHHELD))  # type: ignore[arg-type]
        == "ui.emit_error"
    )


def test_report_error_checks_before_it_writes_anything(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[object] = []
    monkeypatch.setattr(_result, "_write_file", lambda ctx, doc: calls.append(doc) or doc)
    ctx = SimpleNamespace(state=setup_output(False, False, False))
    site = _site_of(lambda: _result.report_error(ctx, {}, WITHHELD))  # type: ignore[arg-type]
    assert site == "run.report_error"
    assert calls == []


def test_build_run_event_checks_the_summary() -> None:
    def build(summary: object) -> object:
        return build_run_event(
            status="failure",
            config_path="p.yaml",
            row_count=None,
            started_at=None,
            finished_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
            error_summary=summary,
        )

    assert _site_of(lambda: build(WITHHELD)) == "notify.build_run_event"
    assert _site_of(lambda: build("plain")) == "notify.build_run_event"
    assert build(None)  # None adds nothing and never enters the check


def test_gate_message_checks_the_finding_text() -> None:
    finding = GateFinding("config", "error", "x.code", WITHHELD)  # type: ignore[arg-type]
    assert _site_of(lambda: _message(finding)) == "gate.message"


def test_preflight_check_result_checks_the_message() -> None:
    assert (
        _site_of(lambda: _CheckResult(name="n", status="fail", message=WITHHELD))  # type: ignore[arg-type]
        == "preflight.check_result"
    )


def test_a_marked_text_is_a_sink_miss_at_the_boundaries() -> None:
    with strict_checks():
        with pytest.raises(SinkMissError):
            _CheckResult(name="n", status="pass", message=legacy_text("fine"))  # type: ignore[arg-type]
        with pytest.raises(SinkMissError):
            emit_error(setup_output(True, False, False), "x", legacy_text("fine"))  # type: ignore[arg-type]
