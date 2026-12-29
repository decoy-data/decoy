"""End-to-end exercise of `decoy run --notify` (N3, Sprint 5).

Command-surface acceptance tests (Slice 2, acceptance 1-5 of the sprint
guide): bad --notify spec exits pre-run usage error; --notify-on filters
which terminal outcome fires; a channel failure never changes the run's
exit code (best-effort); the --json envelope carries per-channel
{kind, delivered, target_host} only. The real-socket webhook round trip
("proven to send", not mocked) lives in
tests/e2e/test_notify_live_webhook.py (Slice 3). Redaction / log-hygiene
sentries live in tests/sentry/test_notify_redaction.py.
"""

from __future__ import annotations

import json as _json
from pathlib import Path
from unittest import mock

import pandas as pd
import pytest
import yaml
from typer.testing import CliRunner

from decoy.__main__ import app
from decoy.cli.exit_codes import EXIT_INPUT
from tests.csv_sources import csv_source
from tests.keyed_secret import TEST_MASK_SECRET_REF

# Keyed strategies need an admitted mask secret (engine 0.17.0); see tests/keyed_secret.py.
pytestmark = pytest.mark.usefixtures("mask_secret")

runner = CliRunner()


def _write_mask_config(tmp_path: Path) -> Path:
    src = tmp_path / "in.csv"
    pd.DataFrame({"customer_id": ["1", "2"], "name": ["a", "b"]}).to_csv(src, index=False)
    cfg = {
        "version": 2,
        "global_settings": {"seed": 42, "mask_secret_ref": TEST_MASK_SECRET_REF},
        "sources": {"customers": csv_source(src)},
        "tables": [
            {
                "name": "customers",
                "columns": [
                    {
                        "name": "customer_id",
                        "strategy": "faker",
                        "provider": "person_email",
                        "deterministic": True,
                        "namespace": "customer_identity",
                    },
                    {"name": "name", "strategy": "passthrough"},
                ],
            }
        ],
        "targets": {
            "customers": {"type": "file", "format": "csv", "path": str(tmp_path / "out.csv")}
        },
    }
    p = tmp_path / "pipeline.yaml"
    p.write_text(yaml.dump(cfg), encoding="utf-8")
    return p


def _write_bad_config(tmp_path: Path) -> Path:
    """A config that fails at run time (config-level plan-compile error)."""
    cfg = {
        "version": 2,
        "global_settings": {"seed": 1, "mask_secret_ref": TEST_MASK_SECRET_REF},
        "sources": {"t": csv_source("./missing.csv")},
        "tables": [
            {
                "name": "t",
                "columns": [{"name": "x", "strategy": "faker", "provider": "no_such_provider"}],
            }
        ],
        "targets": {"t": {"type": "file", "format": "csv", "path": str(tmp_path / "out.csv")}},
    }
    p = tmp_path / "bad.yaml"
    p.write_text(yaml.dump(cfg), encoding="utf-8")
    return p


# ---------------------------------------------------------------------------
# --notify absent: byte-identical existing behavior (no regression).
# ---------------------------------------------------------------------------


def test_run_without_notify_unaffected(tmp_path: Path):
    cfg = _write_mask_config(tmp_path)
    result = runner.invoke(app, ["run", str(cfg), "--json"])
    assert result.exit_code == 0, result.output
    payload = _json.loads(result.stdout)
    assert "notify" not in payload


# ---------------------------------------------------------------------------
# Bad --notify spec -> EXIT_INPUT, pre-run.
# ---------------------------------------------------------------------------


def test_run_bad_notify_spec_exits_usage_before_running(tmp_path: Path):
    cfg = _write_mask_config(tmp_path)
    out_path = tmp_path / "out.csv"

    result = runner.invoke(app, ["run", str(cfg), "--notify", "sms:+15551234567"])
    assert result.exit_code == EXIT_INPUT
    assert not out_path.exists(), "a bad --notify spec must be caught before the run executes"


# Off a TTY Rich folds at 80 columns and parses `[...]` as markup, so each notify print of
# user or remote text is verbatim and unfolded. Mutation: drop `markup=False` from the print
# each cell names (markup), or `soft_wrap=stderr` from `_make_console` (fold).
_LONG = "x" * 120


def test_a_bad_notify_spec_is_refused_without_quoting_it(tmp_path: Path):
    """AT-S6c: the refusal holds fixed text and a code, never the spec (a webhook token)."""
    cfg = _write_mask_config(tmp_path)
    spec = _LONG + "[bold]tail[/bold]"
    result = runner.invoke(app, ["run", str(cfg), "--notify", spec])
    assert result.exit_code == EXIT_INPUT
    assert "tail" not in result.stderr and _LONG not in result.stderr, result.stderr


@pytest.mark.parametrize(
    "spec", ["webhook:file:///x", "slack:http://hooks.example.com/SECRETTOKEN"]
)
def test_a_refused_notify_scheme_exits_usage_with_a_code(tmp_path: Path, spec: str):
    cfg = _write_mask_config(tmp_path)
    result = runner.invoke(app, ["run", str(cfg), "--notify", spec, "--json"])
    assert result.exit_code == EXIT_INPUT
    payload = _json.loads(result.stdout)
    assert payload["code"] == "notify_url_scheme_refused"
    assert "SECRETTOKEN" not in result.stdout + result.stderr
    assert not (tmp_path / "out.csv").exists()


def test_a_long_undelivered_detail_is_printed_whole_and_verbatim(tmp_path: Path):
    """The did-not-deliver warning carries the channel's detail."""
    cfg = _write_mask_config(tmp_path)
    detail = f"endpoint {_LONG} answered [503]"
    with mock.patch("decoy.notify.send_webhook", return_value=(False, detail)):
        result = runner.invoke(
            app, ["run", str(cfg), "--notify", "webhook:https://hooks.example.com/x"]
        )
    assert result.exit_code == 0, result.output
    assert detail in result.stderr, result.stderr


def test_a_long_dispatch_failure_is_printed_whole_and_verbatim(tmp_path: Path):
    """The dispatch-failed warning names the exception type, printed whole.

    Plan CL4 G5b: the outer dispatch catch passes only the type name, so the exception text
    never reaches the warning. A long type name keeps the no-fold check.
    """
    cfg = _write_mask_config(tmp_path)
    text = f"transport {_LONG} closed [eof]"
    long_type = type(f"Transport{_LONG}Error", (RuntimeError,), {})
    with mock.patch("decoy.notify.dispatch", side_effect=long_type(text)):
        result = runner.invoke(
            app, ["run", str(cfg), "--notify", "webhook:https://hooks.example.com/x"]
        )
    assert result.exit_code == 0, result.output
    assert f"notify dispatch failed: {long_type.__name__}" in result.stderr, result.stderr
    assert text not in result.stderr, result.stderr


# ---------------------------------------------------------------------------
# --notify-on filtering.
# ---------------------------------------------------------------------------


def test_run_notify_on_success_fires_on_success(tmp_path: Path):
    cfg = _write_mask_config(tmp_path)
    with mock.patch("decoy.notify.send_webhook", return_value=(True, None)) as spy:
        result = runner.invoke(
            app,
            [
                "run",
                str(cfg),
                "--notify",
                "webhook:https://hooks.example.com/x",
                "--notify-on",
                "success",
                "--json",
            ],
        )
    assert result.exit_code == 0, result.output
    assert spy.call_count == 1
    payload = _json.loads(result.stdout)
    assert payload["notify"] == [
        {"kind": "webhook", "delivered": True, "target_host": "hooks.example.com"}
    ]


def test_run_notify_on_success_does_not_fire_on_failure(tmp_path: Path):
    cfg = _write_bad_config(tmp_path)
    with mock.patch("decoy.notify.send_webhook", return_value=(True, None)) as spy:
        result = runner.invoke(
            app,
            [
                "run",
                str(cfg),
                "--notify",
                "webhook:https://hooks.example.com/x",
                "--notify-on",
                "success",
                "--json",
            ],
        )
    assert result.exit_code != 0
    assert spy.call_count == 0, "a failing run with --notify-on success must not notify"


def test_run_notify_on_failure_fires_on_failure(tmp_path: Path):
    cfg = _write_bad_config(tmp_path)
    with mock.patch("decoy.notify.send_webhook", return_value=(True, None)) as spy:
        result = runner.invoke(
            app,
            [
                "run",
                str(cfg),
                "--notify",
                "webhook:https://hooks.example.com/x",
                "--notify-on",
                "failure",
                "--json",
            ],
        )
    assert result.exit_code != 0
    assert spy.call_count == 1
    payload = _json.loads(result.stdout)
    assert payload["notify"][0]["delivered"] is True


def test_run_notify_on_always_fires_on_both_outcomes(tmp_path: Path):
    good_cfg = _write_mask_config(tmp_path)
    with mock.patch("decoy.notify.send_webhook", return_value=(True, None)) as spy:
        ok_result = runner.invoke(
            app,
            ["run", str(good_cfg), "--notify", "webhook:https://hooks.example.com/x"],
        )
    assert ok_result.exit_code == 0
    assert spy.call_count == 1


# ---------------------------------------------------------------------------
# Best-effort: a channel failure never changes the run's exit code.
# ---------------------------------------------------------------------------


def test_run_notify_channel_failure_does_not_change_successful_run_exit_code(tmp_path: Path):
    cfg = _write_mask_config(tmp_path)
    with mock.patch("decoy.notify.send_webhook", side_effect=RuntimeError("unreachable")):
        result = runner.invoke(
            app,
            [
                "run",
                str(cfg),
                "--notify",
                "webhook:https://unreachable.example.invalid/x",
                "--json",
            ],
        )
    assert result.exit_code == 0, (
        f"a channel failure must never change the run's own exit code. output: {result.output}"
    )
    payload = _json.loads(result.stdout)
    assert payload["status"] == "ok"


def test_run_notify_channel_returns_false_is_reported_but_does_not_fail_run(tmp_path: Path):
    cfg = _write_mask_config(tmp_path)
    with mock.patch(
        "decoy.notify.send_webhook", return_value=(False, "delivery failed after retries")
    ):
        result = runner.invoke(
            app,
            ["run", str(cfg), "--notify", "webhook:https://hooks.example.com/x", "--json"],
        )
    assert result.exit_code == 0
    payload = _json.loads(result.stdout)
    assert payload["notify"][0]["delivered"] is False


# ---------------------------------------------------------------------------
# Multiple channels; --json envelope shape.
# ---------------------------------------------------------------------------


def test_run_notify_multiple_channels_all_reported(tmp_path: Path):
    cfg = _write_mask_config(tmp_path)
    with (
        mock.patch("decoy.notify.send_webhook", return_value=(True, None)),
        mock.patch("decoy.notify.send_slack", return_value=(True, None)),
    ):
        result = runner.invoke(
            app,
            [
                "run",
                str(cfg),
                "--notify",
                "webhook:https://hooks.example.com/x",
                "--notify",
                "slack:https://hooks.slack.com/services/x",
                "--json",
            ],
        )
    assert result.exit_code == 0, result.output
    payload = _json.loads(result.stdout)
    kinds = {entry["kind"] for entry in payload["notify"]}
    assert kinds == {"webhook", "slack"}


_RECIPIENT_LIST = "ops@example.org,person@example.net"
_RECIPIENT_PARTS = ("ops", "person", "example.org", "example.net")


def test_run_notify_email_list_is_fully_redacted_in_json(tmp_path: Path, monkeypatch):
    monkeypatch.delenv("DECOY_NOTIFY_SMTP_HOST", raising=False)
    cfg = _masked_names(tmp_path)
    result = runner.invoke(app, ["run", str(cfg), "--notify", f"email:{_RECIPIENT_LIST}", "--json"])
    assert result.exit_code == 0, result.output
    entry = _json.loads(result.stdout)["notify"][0]
    assert entry["target_host"] == "(redacted)"
    for part in _RECIPIENT_PARTS:
        assert part not in result.stdout


def _masked_names(tmp_path: Path) -> Path:
    """The mask config with `name` masked: the kept column would print "person name", which holds
    a part of the recipient list these tests search the output for."""
    cfg = _write_mask_config(tmp_path)
    raw = yaml.safe_load(cfg.read_text(encoding="utf-8"))
    raw["tables"][0]["columns"][1]["strategy"] = "redact"
    cfg.write_text(yaml.safe_dump(raw), encoding="utf-8")
    return cfg


def test_run_notify_email_list_is_fully_redacted_in_warning(tmp_path: Path, monkeypatch):
    monkeypatch.delenv("DECOY_NOTIFY_SMTP_HOST", raising=False)
    cfg = _masked_names(tmp_path)
    result = runner.invoke(app, ["run", str(cfg), "--notify", f"email:{_RECIPIENT_LIST}"])
    assert result.exit_code == 0, result.output
    assert "did not deliver" in result.output
    for part in _RECIPIENT_PARTS:
        assert part not in result.output


def test_run_notify_single_email_keeps_domain_only(tmp_path: Path, monkeypatch):
    monkeypatch.delenv("DECOY_NOTIFY_SMTP_HOST", raising=False)
    cfg = _write_mask_config(tmp_path)
    result = runner.invoke(app, ["run", str(cfg), "--notify", "email:ops@example.org", "--json"])
    assert result.exit_code == 0, result.output
    assert _json.loads(result.stdout)["notify"][0]["target_host"] == "***@example.org"
    assert "ops@" not in result.stdout


def test_run_notify_human_mode_shows_delivery_summary(tmp_path: Path):
    cfg = _write_mask_config(tmp_path)
    with mock.patch("decoy.notify.send_webhook", return_value=(True, None)):
        result = runner.invoke(
            app, ["run", str(cfg), "--notify", "webhook:https://hooks.example.com/x"]
        )
    assert result.exit_code == 0, result.output
    assert "Notify" in result.output
    assert "1/1 delivered" in result.output
