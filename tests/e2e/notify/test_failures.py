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


@pytest.mark.parametrize(
    ("make", "code"),
    [
        (_unreadable_journal, "publication_failed"),
        (_unwritable_evidence, "atomic_write_failed"),
        (_unwritable_evidence_after_outputs, "atomic_write_failed"),
    ],
)
def test_a_refusal_after_the_run_started_is_notified(
    tmp_path: Path, hooks, monkeypatch: pytest.MonkeyPatch, make, code: str
) -> None:
    server = hooks()
    flags = make(tmp_path, monkeypatch)
    result = run(
        pipeline(tmp_path),
        *flags,
        "--notify",
        f"webhook:{server.url}",
        "--notify-on",
        "failure",
        "--json",
    )

    assert result.exit_code == 3, result.output
    (body,) = server.bodies
    assert body["status"] == "failure"
    assert body["detail"].startswith("decoy run failure - "), body
    assert json.loads(result.stdout)["notify"] == [{"kind": "webhook", "delivered": True}]
