"""`decoy run --notify` when something fails: the mail server's TLS, the webhook, or the run.

The loopback servers are in `_servers`, the fixtures in `conftest`.
"""

from __future__ import annotations

import gzip
import json
from pathlib import Path

import decoy_engine
import pytest

from decoy import notify
from decoy._atomic import AtomicWriteError
from decoy.cli.io import _delivery
from decoy.cli.run import _evidence
from tests.e2e.notify._servers import EMAIL, flat, pipeline, run, warning_entry

TLS_FAILED = "the encrypted connection to the mail server failed, so no mail was sent"


def _assert_refused(result, out: Path, code: str) -> None:
    assert result.exit_code == 0, result.output
    assert json.loads(result.stdout)["notify"][0]["reason"] == code
    assert warning_entry(code) in json.loads(out.read_text(encoding="utf-8"))["warnings"]


@pytest.mark.parametrize("login", [True, False])
@pytest.mark.parametrize("tls", ["refuses", "breaks"])
def test_a_failed_starttls_says_so(tmp_path: Path, mail, tls: str, login: bool) -> None:
    server = mail(tls, login=login, trusted=True)
    out = tmp_path / "result.json"
    result = run(pipeline(tmp_path), *EMAIL, "--json", "--result", str(out))

    assert "AUTH" not in server.said and "MAIL" not in server.said, server.said
    _assert_refused(result, out, "notify_tls_failed")
    assert f"notify email did not deliver: {TLS_FAILED}" in flat(result.stderr)


def test_a_server_that_speaks_plain_on_the_tls_port_says_so(
    tmp_path: Path, mail, monkeypatch: pytest.MonkeyPatch
) -> None:
    server = mail("none")
    monkeypatch.setattr(notify, "_IMPLICIT_TLS_PORT", server.port)
    out = tmp_path / "result.json"
    result = run(pipeline(tmp_path), *EMAIL, "--json", "--result", str(out))

    _assert_refused(result, out, "notify_tls_failed")


@pytest.mark.parametrize("tls", ["reset", "stall"])
def test_a_handshake_that_never_finishes_says_so(
    tmp_path: Path, mail, monkeypatch: pytest.MonkeyPatch, tls: str
) -> None:
    server = mail(tls)
    monkeypatch.setattr(notify, "_IMPLICIT_TLS_PORT", server.port)
    out = tmp_path / "result.json"
    result = run(pipeline(tmp_path), *EMAIL, "--json", "--result", str(out))

    _assert_refused(result, out, "notify_tls_failed")


def _stays_general(result) -> None:
    assert result.exit_code == 0, result.output
    (entry,) = json.loads(result.stdout)["notify"]
    assert entry["delivered"] is False and "reason" not in entry, entry
    assert "notify email did not deliver: smtp send failed" in flat(result.stderr)


def test_a_later_command_that_fails_is_not_a_tls_failure(tmp_path: Path, mail) -> None:
    server = mail("vanishes", trusted=True)
    result = run(pipeline(tmp_path), *EMAIL, "--json")

    assert "AUTH" in server.encrypted, server.said
    _stays_general(result)


def test_a_refused_connection_on_the_tls_port_is_not_a_tls_failure(
    tmp_path: Path, mail, monkeypatch: pytest.MonkeyPatch
) -> None:
    server = mail("none")
    server.close()
    monkeypatch.setattr(notify, "_IMPLICIT_TLS_PORT", server.port)
    _stays_general(run(pipeline(tmp_path), *EMAIL, "--json"))


def test_the_reason_stays_when_the_server_ends_badly(tmp_path: Path, mail) -> None:
    mail("bad-quit")
    out = tmp_path / "result.json"
    result = run(pipeline(tmp_path), *EMAIL, "--json", "--result", str(out))

    _assert_refused(result, out, "notify_password_needs_encryption")


def test_a_4xx_answer_is_not_sent_again(tmp_path: Path, hooks) -> None:
    server = hooks(404)
    result = run(pipeline(tmp_path), "--notify", f"webhook:{server.url}")

    assert result.exit_code == 0, result.output
    assert server.paths == ["/hook"]
    assert "notify webhook did not deliver: http 404" in flat(result.stderr)


@pytest.mark.parametrize("uncoded", [False, True])
@pytest.mark.parametrize("flags", [("--chunked",), ()])
def test_the_message_and_the_span_give_one_reason(
    tmp_path: Path, hooks, monkeypatch: pytest.MonkeyPatch, flags: tuple, uncoded: bool
) -> None:
    """The engine codes a damaged file it reads; a decoder error it leaves uncoded is coded by
    the CLI, and the message and the span both give that code."""
    pytest.importorskip("opentelemetry.sdk")
    from tests.unit.test_telemetry_exporter import Listener

    good = b"name\n" + b"".join(f"user{i}\n".encode() for i in range(80_000))
    path = pipeline(tmp_path, source="data.csv.gz")
    (tmp_path / "data.csv.gz").write_bytes(gzip.compress(good) + b"LEAKCELL\n")
    if uncoded:

        def boom(*args: object, **kwargs: object) -> None:
            raise gzip.BadGzipFile("Not a gzipped file (b'LEAKCELL')")

        monkeypatch.setattr(decoy_engine, "run_pipeline", boom)
    server, collector = hooks(), Listener()
    try:
        result = run(
            path, *flags, "--notify", f"webhook:{server.url}", "--otel-endpoint", collector.url
        )
        assert result.exit_code == 3, result.output
        assert collector.handled.wait(10)
    finally:
        collector.close()

    code = "chunked_passthrough_value_unrepresentable"
    assert server.bodies[0]["detail"] == f"decoy run failure - {code}"
    sent = b"".join(collector.requests)
    assert code.encode() in sent and b"unexpected_error" not in sent


def _unreadable_journal(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[str, ...]:
    out = tmp_path / "out"
    out.mkdir(mode=0o700)
    (out / ".decoy-batch.journal").write_text("not a journal", encoding="utf-8")
    return ("--out-dir", str(out))


def _unwritable_evidence(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[str, ...]:
    def fail(*args: object, **kwargs: object) -> None:
        raise AtomicWriteError("atomic_write_failed", "made-up failure")

    monkeypatch.setattr(_evidence, "_put", fail)
    return ("--chunked", "--evidence-out", str(tmp_path / "evidence.json"))


def _unwritable_evidence_after_outputs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> tuple[str, ...]:
    """A host with no strict stage writes the manifest after the outputs, outside the run's
    own error arm."""
    monkeypatch.setattr(_delivery, "strict_route", lambda root: False)
    return _unwritable_evidence(tmp_path, monkeypatch)[1:]


def _root_span(collector) -> tuple[int, dict]:
    """The status code and the attributes of the exported `decoy.run` span."""
    from opentelemetry.proto.collector.trace.v1.trace_service_pb2 import ExportTraceServiceRequest

    found = []
    for request in collector.requests:
        message = ExportTraceServiceRequest.FromString(request.split(b"\r\n\r\n", 1)[1])
        for resource in message.resource_spans:
            for scope in resource.scope_spans:
                found += [span for span in scope.spans if span.name == "decoy.run"]
    (root,) = found
    return root.status.code, {a.key: a.value.string_value for a in root.attributes}


@pytest.mark.parametrize(
    ("make", "code", "traced"),
    [
        (_unreadable_journal, "publication_failed", "decoy.publication_failed"),
        # A span holds codes of the engine's registry only, and the writer's are not in it.
        (_unwritable_evidence, "atomic_write_failed", "decoy.unregistered_reason"),
        (_unwritable_evidence_after_outputs, "atomic_write_failed", "decoy.unregistered_reason"),
    ],
)
def test_a_refusal_after_the_run_started_is_notified(
    tmp_path: Path, hooks, monkeypatch: pytest.MonkeyPatch, make, code: str, traced: str
) -> None:
    pytest.importorskip("opentelemetry.sdk")
    from tests.unit.test_telemetry_exporter import Listener

    server, collector = hooks(), Listener()
    flags = make(tmp_path, monkeypatch)
    result = run(
        pipeline(tmp_path),
        *flags,
        "--notify",
        f"webhook:{server.url}",
        "--notify-on",
        "failure",
        "--otel-endpoint",
        collector.url,
        "--json",
    )

    assert result.exit_code == 3, result.output
    assert collector.handled.wait(10)
    collector.close()
    (body,) = server.bodies
    assert body["status"] == "failure"
    assert body["detail"] == f"decoy run failure - {code}"
    payload = json.loads(result.stdout)
    assert payload["notify"] == [{"kind": "webhook", "delivered": True}]
    assert payload["code"] == code
    status, attributes = _root_span(collector)
    assert status == 2, "the root span of a run that exits 3 is an error"
    assert attributes["decoy.outcome"] == "failed"
    assert attributes["decoy.reason"] == traced, attributes


@pytest.mark.parametrize("when", ["in the engine", "while the records are written"])
def test_a_stopped_run_does_not_export_success(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, when: str
) -> None:
    pytest.importorskip("opentelemetry.sdk")
    from tests.unit.test_telemetry_exporter import Listener

    def stop(*args: object, **kwargs: object) -> None:
        raise KeyboardInterrupt

    flags: tuple[str, ...] = ()
    if when == "in the engine":
        monkeypatch.setattr(decoy_engine, "run_pipeline", stop)
    else:
        monkeypatch.setattr(_delivery, "strict_route", lambda root: False)
        monkeypatch.setattr(_evidence, "_put", stop)
        flags = ("--evidence-out", str(tmp_path / "evidence.json"))
    collector = Listener()
    try:
        result = run(pipeline(tmp_path), *flags, "--otel-endpoint", collector.url)
        assert result.exit_code == 130, result.output
        assert collector.handled.wait(10)
    finally:
        collector.close()
    status, attributes = _root_span(collector)
    assert status == 2 and attributes["decoy.outcome"] == "failed", attributes


def test_an_error_after_the_outputs_does_not_export_success(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The manifest reads the pipeline again for its fingerprint, after the outputs."""
    pytest.importorskip("opentelemetry.sdk")
    from tests.unit.test_telemetry_exporter import Listener

    def unreadable(*args: object, **kwargs: object) -> None:
        raise OSError("made-up read failure")

    monkeypatch.setattr(_delivery, "strict_route", lambda root: False)
    monkeypatch.setattr(_evidence, "_manifest", unreadable)
    collector = Listener()
    try:
        flags = ("--evidence-out", str(tmp_path / "evidence.json"))
        result = run(pipeline(tmp_path), *flags, "--otel-endpoint", collector.url)
        assert result.exit_code != 0, result.output
        assert collector.handled.wait(10)
    finally:
        collector.close()
    status, attributes = _root_span(collector)
    assert status == 2 and attributes["decoy.outcome"] == "failed", attributes
    assert attributes["decoy.reason"] == "decoy.unexpected_error"


def test_a_run_with_findings_exports_a_finished_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Exit 4 leaves by an exception after the records; the pipeline itself ran."""
    pytest.importorskip("opentelemetry.sdk")
    from tests.unit.test_telemetry_exporter import Listener

    monkeypatch.setattr("decoy.cli.run._deliver.blocking_failed", lambda ctx: True)
    collector = Listener()
    try:
        result = run(pipeline(tmp_path), "--otel-endpoint", collector.url)
        assert result.exit_code == 4, result.output
        assert collector.handled.wait(10)
    finally:
        collector.close()
    status, attributes = _root_span(collector)
    assert status == 1 and attributes["decoy.outcome"] == "success", attributes


def test_a_plan_exports_a_finished_run(tmp_path: Path) -> None:
    """A plan returns with no record to write."""
    pytest.importorskip("opentelemetry.sdk")
    from tests.unit.test_telemetry_exporter import Listener

    collector = Listener()
    try:
        result = run(pipeline(tmp_path), "--explain-plan", "--otel-endpoint", collector.url)
        assert result.exit_code == 0, result.output
        assert collector.handled.wait(10)
    finally:
        collector.close()
    status, attributes = _root_span(collector)
    assert status == 1 and attributes["decoy.outcome"] == "success", attributes
