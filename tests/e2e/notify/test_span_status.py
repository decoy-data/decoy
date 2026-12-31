"""The exported root span says how the process ends: success for exit 0 and 4, else failed."""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path
from unittest import mock

import pytest

from decoy import notify
from tests.e2e.integrity._fixtures import blocked_error
from tests.e2e.integrity._fixtures import write_pipeline as integrity_pipeline
from tests.e2e.notify._servers import pipeline, root_span, run
from tests.e2e.pre_scan_run._fixtures import write_pipeline as pre_scan_pipeline
from tests.keyed_secret import TEST_MASK_SECRET, TEST_MASK_SECRET_ENV

pytest.importorskip("opentelemetry.sdk")

HOOK = ("--notify", "webhook:https://hooks.example.test/x")


@pytest.fixture
def collector() -> Iterator:
    from tests.unit.test_telemetry_exporter import Listener

    listener = Listener()
    yield listener
    listener.close()


def _exported(collector) -> tuple[int, dict]:
    assert collector.handled.wait(10)
    return root_span(collector)


def _sent(*args: object, **kwargs: object) -> tuple[bool, None]:
    return True, None


@pytest.mark.parametrize("scan", ["pre", "post"])
def test_a_blocking_scan_is_a_finished_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, collector, scan: str
) -> None:
    monkeypatch.setenv(TEST_MASK_SECRET_ENV, TEST_MASK_SECRET)
    monkeypatch.setattr(notify, "send_webhook", _sent)
    if scan == "pre":
        block = {"detectors": ["regex"], "on_findings": "fail"}
        path = pre_scan_pipeline(tmp_path, pre_scan=block, email="passthrough", ssn="passthrough")
        result = run(path, *HOOK, "--otel-endpoint", collector.url)
    else:
        path = integrity_pipeline(tmp_path, notes=True)
        with mock.patch("decoy_engine.run_pipeline", side_effect=blocked_error()):
            result = run(path, *HOOK, "--otel-endpoint", collector.url)

    assert result.exit_code == 4, result.output
    status, attributes = _exported(collector)
    assert status == 1 and attributes["decoy.outcome"] == "success", attributes


@pytest.mark.parametrize(("source", "code"), [("data.csv", 0), ("gone.csv", 1)])
def test_a_stop_during_the_notification_leaves_the_outcome(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, collector, source: str, code: int
) -> None:
    """In-process, so no signal is recorded and the run exits with its own code."""

    def stop(*args: object, **kwargs: object) -> None:
        raise KeyboardInterrupt

    monkeypatch.setattr(notify, "send_webhook", stop)
    args = (*HOOK, "--otel-endpoint", collector.url, "--json")
    result = run(pipeline(tmp_path, source=source), *args)

    assert result.exit_code == code, result.output
    (entry,) = json.loads(result.stdout)["notify"]
    assert entry["delivered"] is False and entry["reason"] == "notify_interrupted"
    status, attributes = _exported(collector)
    assert status == (1 if code == 0 else 2), attributes


def test_an_error_while_the_result_is_saved_is_a_failed_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, collector
) -> None:
    def broken(*args: object, **kwargs: object) -> None:
        raise OSError("made-up write failure")

    monkeypatch.setattr("decoy.cli.run._result.write_file", broken)
    result = run(pipeline(tmp_path), "--otel-endpoint", collector.url)

    assert result.exit_code != 0, result.output
    status, attributes = _exported(collector)
    assert status == 2 and attributes["decoy.reason"] == "decoy.unexpected_error", attributes
