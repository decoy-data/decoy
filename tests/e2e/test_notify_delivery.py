"""What `decoy run --notify` sends, where it sends it, and what it says when it does not.

Every server is a loopback server the test starts. `socket.getfqdn` is replaced, so `smtplib`
looks up no name.
"""

from __future__ import annotations

import base64
import json
import socket
import socketserver
import ssl
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
from packaging_tools._test_channel import loopback_identity
from typer.testing import CliRunner

from decoy import notify
from decoy.__main__ import app
from decoy.cli.exit_codes import EXIT_INPUT

runner = CliRunner()
PASSWORD = "made-up-smtp-password-7Q4Z"
NEEDS_ENCRYPTION = (
    "the mail server offers no encrypted connection, so the password was not sent "
    "and no mail was sent"
)
BAD_CERTIFICATE = (
    "the mail server's certificate could not be checked, so the password was not sent "
    "and no mail was sent"
)
UNENCRYPTED = "sent over an unencrypted connection"
REDIRECTED = "the server answered with a redirect, which is not followed"


@pytest.fixture(autouse=True)
def _env(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("HOST", "PORT", "USER", "PASS", "FROM"):
        monkeypatch.delenv(f"DECOY_NOTIFY_SMTP_{name}", raising=False)
    for name in ("SSL_CERT_FILE", "DECOY_NOTIFY_WEBHOOK_SECRET", "DECOY_MASK_SECRET"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(socket, "getfqdn", lambda *a: "localhost.localdomain")


# ── loopback servers ─────────────────────────────────────────────────────────


class Mail:
    """A small SMTP server. `tls` is "none", "starttls" or "implicit"."""

    def __init__(self, tls: str, pem: Path) -> None:
        self.commands: list[str] = []
        self.encrypted: list[str] = []
        self.messages: list[str] = []
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(pem)
        mail = self

        class Handler(socketserver.BaseRequestHandler):
            def handle(self) -> None:
                try:
                    sock = self.request
                    if tls == "implicit":
                        sock = context.wrap_socket(sock, server_side=True)
                    sock.sendall(b"220 localhost\r\n")
                    self._serve(sock, secure=tls == "implicit")
                except (OSError, ssl.SSLError):
                    return

            def _serve(self, sock, *, secure: bool) -> None:
                lines = sock.makefile("rb")
                for raw in lines:
                    command = raw.decode().strip()
                    verb = command.split(" ", 1)[0].upper()
                    mail.commands.append(command)
                    if secure:
                        mail.encrypted.append(verb)
                    if verb == "STARTTLS":
                        sock.sendall(b"220 go\r\n")
                        self._serve(context.wrap_socket(sock, server_side=True), secure=True)
                        return
                    if verb == "DATA":
                        sock.sendall(b"354 go\r\n")
                        body = iter(lines.readline, b".\r\n")
                        mail.messages.append("".join(line.decode() for line in body))
                    offer = "250-STARTTLS\r\n" if tls == "starttls" and not secure else ""
                    reply = {
                        "EHLO": f"250-localhost\r\n{offer}250 AUTH PLAIN\r\n",
                        "AUTH": "235 ok\r\n",
                        "QUIT": "221 bye\r\n",
                    }.get(verb, "250 ok\r\n")
                    sock.sendall(reply.encode())
                    if verb == "QUIT":
                        return

        self.server = socketserver.ThreadingTCPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    @property
    def said(self) -> str:
        return "\n".join(self.commands)

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()


@pytest.fixture
def mail(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator:
    pem = tmp_path / "loopback.pem"
    cert, key = loopback_identity()
    pem.write_bytes(cert + key)
    made: list[Mail] = []

    def make(tls: str, *, login: bool = True, trusted: bool = False) -> Mail:
        made.append(Mail(tls, pem))
        monkeypatch.setenv("DECOY_NOTIFY_SMTP_HOST", "127.0.0.1")
        monkeypatch.setenv("DECOY_NOTIFY_SMTP_PORT", str(made[-1].port))
        monkeypatch.setenv("DECOY_NOTIFY_SMTP_FROM", "decoy@example.test")
        if login:
            monkeypatch.setenv("DECOY_NOTIFY_SMTP_USER", "made-up-user")
            monkeypatch.setenv("DECOY_NOTIFY_SMTP_PASS", PASSWORD)
        if trusted:
            monkeypatch.setenv("SSL_CERT_FILE", str(pem))
        return made[-1]

    yield make
    for server in made:
        server.close()


class Hooks:
    """A webhook receiver. A `status` of 3xx answers with a redirect to `/elsewhere`."""

    def __init__(self, status: int) -> None:
        self.paths: list[str] = []
        self.bodies: list[dict] = []
        hooks = self

        class Handler(BaseHTTPRequestHandler):
            def _answer(self) -> None:
                hooks.paths.append(self.path)
                size = int(self.headers.get("Content-Length") or 0)
                if size:
                    hooks.bodies.append(json.loads(self.rfile.read(size)))
                moved = status >= 300 and self.path != "/elsewhere"
                self.send_response(status if moved else 200)
                if moved:
                    self.send_header("Location", "/elsewhere")
                self.send_header("Content-Length", "0")
                self.end_headers()

            do_GET = do_POST = _answer

            def log_message(self, *args: object) -> None:
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}/hook"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()


@pytest.fixture
def hooks() -> Iterator:
    made: list[Hooks] = []

    def make(status: int = 200) -> Hooks:
        made.append(Hooks(status))
        return made[-1]

    yield make
    for server in made:
        server.close()


# ── pipelines ────────────────────────────────────────────────────────────────


def _pipeline(
    folder: Path, *, strategy: str = "redact", source: str = "data.csv", table: str = "accounts"
) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "data.csv").write_text("name\nalice\nbob\n", encoding="utf-8")
    path = folder / "pipeline.yaml"
    path.write_text(
        "version: 2\n"
        "global_settings: {seed: 1}\n"
        f"sources: {{{table}: {{type: file, format: csv, has_header: true, path: {source}}}}}\n"
        f"tables: [{{name: {table}, columns: [{{name: name, strategy: {strategy}}}]}}]\n"
        f"targets: {{{table}: {{type: file, format: csv, path: out.csv}}}}\n",
        encoding="utf-8",
    )
    return path


def _run(pipeline: Path, *args: str):
    return runner.invoke(app, ["run", str(pipeline), "--no-native", *args])


def _flat(text: str) -> str:
    return " ".join(text.split())


def _warning(code: str) -> dict:
    return {"code": code, "table": None, "column": None, "count": 1}


# ── e-mail: the password needs an encrypted connection ───────────────────────

EMAIL = ("--notify", "email:ops@example.test")


def test_no_password_and_no_mail_without_encryption(tmp_path: Path, mail) -> None:
    server = mail("none")
    result = _run(_pipeline(tmp_path), *EMAIL)

    assert result.exit_code == 0, result.output
    assert "AUTH" not in server.said and "MAIL" not in server.said, server.said
    assert base64.b64encode(PASSWORD.encode()).decode() not in server.said
    assert f"notify email did not deliver: {NEEDS_ENCRYPTION}" in _flat(result.stderr)
    assert "0/1 delivered" in _flat(result.stdout)


def test_json_and_result_name_the_refused_mail(tmp_path: Path, mail) -> None:
    mail("none")
    out = tmp_path / "result.json"
    result = _run(_pipeline(tmp_path), *EMAIL, "--json", "--result", str(out))

    assert result.exit_code == 0, result.output
    payload = json.loads(result.stdout)
    assert payload["notify"] == [
        {
            "kind": "email",
            "delivered": False,
            "target_host": "***@example.test",
            "reason": "notify_password_needs_encryption",
        }
    ]
    expected = _warning("notify_password_needs_encryption")
    assert expected in json.loads(out.read_text(encoding="utf-8"))["warnings"]
    assert expected in payload["result"]["warnings"]


def test_a_failed_run_says_why_the_mail_was_not_sent(tmp_path: Path, mail) -> None:
    server = mail("none")
    out = tmp_path / "result.json"
    pipeline = _pipeline(tmp_path, source="gone.csv")
    result = _run(pipeline, *EMAIL, "--json", "--result", str(out))

    assert result.exit_code != 0
    assert "MAIL" not in server.said
    assert json.loads(result.stdout)["notify"] == [
        {"kind": "email", "delivered": False, "reason": "notify_password_needs_encryption"}
    ]
    warnings = json.loads(out.read_text(encoding="utf-8"))["warnings"]
    assert _warning("notify_password_needs_encryption") in warnings


def test_an_unchecked_certificate_gets_no_password(tmp_path: Path, mail) -> None:
    server = mail("starttls")
    result = _run(_pipeline(tmp_path), *EMAIL, "--json")

    assert result.exit_code == 0, result.output
    assert "AUTH" not in server.said and "MAIL" not in server.said, server.said
    assert json.loads(result.stdout)["notify"][0]["reason"] == "notify_certificate_refused"
    assert f"notify email did not deliver: {BAD_CERTIFICATE}" in _flat(result.stderr)


def test_checked_starttls_logs_in_and_sends(tmp_path: Path, mail) -> None:
    server = mail("starttls", trusted=True)
    result = _run(_pipeline(tmp_path), *EMAIL)

    assert result.exit_code == 0, result.output
    assert "AUTH" in server.encrypted, server.said
    assert len(server.messages) == 1
    assert "notify" not in result.stderr
    assert "1/1 delivered" in _flat(result.stdout)


@pytest.mark.parametrize("trusted", [True, False])
def test_implicit_tls_on_its_port(
    tmp_path: Path, mail, monkeypatch: pytest.MonkeyPatch, trusted: bool
) -> None:
    server = mail("implicit", trusted=trusted)
    monkeypatch.setattr(notify, "_IMPLICIT_TLS_PORT", server.port, raising=False)
    result = _run(_pipeline(tmp_path), *EMAIL, "--json")

    assert result.exit_code == 0, result.output
    entry = json.loads(result.stdout)["notify"][0]
    assert entry["delivered"] is trusted
    assert ("AUTH" in server.encrypted) is trusted
    if not trusted:
        assert entry["reason"] == "notify_certificate_refused"


@pytest.mark.parametrize("tls", ["none", "starttls"])
def test_without_credentials_the_mail_is_sent_as_before(tmp_path: Path, mail, tls: str) -> None:
    server = mail(tls, login=False)
    result = _run(_pipeline(tmp_path), *EMAIL)

    assert result.exit_code == 0, result.output
    assert len(server.messages) == 1 and "AUTH" not in server.said
    lines = [line for line in result.stderr.splitlines() if "notify" in line]
    if tls == "none":
        assert len(lines) == 1 and f"notify email: {UNENCRYPTED}" in _flat(result.stderr)
    else:
        assert not lines


# ── a target with a secret in it is refused before the run ───────────────────


@pytest.mark.parametrize(
    "spec",
    [
        "webhook:http://alice:MadeUpPw123@127.0.0.1:9/x",
        "webhook:https://MadeUpPw123@hooks.example.test/x",
        "slack:https://MadeUpPw123@hooks.example.test/x",
        "webhook:https://alice:MadeUpPw123/y@hooks.example.test/x",
        "webhook:https://alice:MadeUpPw123#y@hooks.example.test/x",
        "webhook:https://MadeUpPw123%40hooks.example.test/x",
        "webhook:http:alice:MadeUpPw123@hooks.example.test",
    ],
)
def test_a_secret_in_the_address_is_a_usage_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, spec: str
) -> None:
    asked: list[object] = []

    def no_lookup(*args: object, **kwargs: object):
        asked.append(args)
        raise socket.gaierror("no lookups in this test")

    monkeypatch.setattr(socket, "getaddrinfo", no_lookup)
    result = _run(_pipeline(tmp_path), "--notify", spec, "--json", "-v")

    assert result.exit_code == EXIT_INPUT, result.output
    assert json.loads(result.stdout)["code"] == "notify_url_credentials_refused"
    assert "MadeUpPw123" not in result.stdout + result.stderr
    assert not asked and not (tmp_path / "out.csv").exists() and not (tmp_path / "out").exists()


def test_run_all_refuses_the_secret_before_any_pipeline_runs(tmp_path: Path) -> None:
    assert runner.invoke(app, ["project", "new", str(tmp_path)]).exit_code == 0
    _pipeline(tmp_path / "pipelines" / "members")
    spec = "webhook:https://alice:MadeUpPw123@hooks.example.test/x"
    result = runner.invoke(app, ["--project", str(tmp_path), "run", "--all", "--notify", spec])

    assert result.exit_code != 0, result.output
    assert "MadeUpPw123" not in result.stdout + result.stderr
    assert not list(tmp_path.glob("**/out.csv"))


@pytest.mark.parametrize(
    ("kind", "hint"),
    [("webhook", "DECOY_NOTIFY_WEBHOOK_SECRET"), ("slack", "incoming webhook URL")],
)
def test_the_refusal_says_how_to_give_the_secret(tmp_path: Path, kind: str, hint: str) -> None:
    result = _run(_pipeline(tmp_path), "--notify", f"{kind}:https://u:p@hooks.example.test/x")
    assert hint in _flat(result.stderr), result.stderr


@pytest.mark.parametrize("tail", ["/x?token=abc", "/a@b/x", "/x?mail=a@b.test", "/x#frag"])
def test_a_token_after_the_host_is_still_accepted(tail: str) -> None:
    url = f"https://hooks.example.test:8443{tail}"
    assert notify.parse_notify_spec(f"webhook:{url}").target == url


# ── the message ──────────────────────────────────────────────────────────────


def test_the_message_names_the_pipeline_from_the_project_root(tmp_path: Path, hooks, mail) -> None:
    server, inbox = hooks(), mail("none", login=False)
    root = tmp_path / "clientfolder"
    root.mkdir()
    assert runner.invoke(app, ["project", "new", str(root)]).exit_code == 0
    pipeline = _pipeline(root / "pipelines" / "members")

    result = _run(pipeline, "--notify", f"webhook:{server.url}", *EMAIL)

    assert result.exit_code == 0, result.output
    (body,) = server.bodies
    assert body["config"] == "pipelines/members/pipeline.yaml"
    assert body["detail"] == "decoy run success: pipelines/members/pipeline.yaml (2 rows)"
    (message,) = inbox.messages
    assert "Config: pipelines/members/pipeline.yaml" in message
    for sent in (json.dumps(body), message):
        assert "clientfolder" not in sent and str(tmp_path) not in sent


def test_a_pipeline_outside_a_project_is_named_by_its_file(tmp_path: Path, hooks) -> None:
    server = hooks()
    result = _run(_pipeline(tmp_path / "clientfolder"), "--notify", f"webhook:{server.url}")
    assert result.exit_code == 0, result.output
    assert server.bodies[0]["config"] == "pipeline.yaml"


# ── a redirect is not followed ───────────────────────────────────────────────


@pytest.mark.parametrize("status", [301, 302, 303, 307, 308])
def test_a_redirected_webhook_is_not_delivered(tmp_path: Path, hooks, status: int) -> None:
    server = hooks(status)
    result = _run(_pipeline(tmp_path), "--notify", f"webhook:{server.url}", "--json")

    assert result.exit_code == 0, result.output
    assert server.paths == ["/hook"]
    entry = json.loads(result.stdout)["notify"][0]
    assert entry["delivered"] is False and entry["reason"] == "notify_redirect_not_followed"
    assert f"notify webhook did not deliver: {REDIRECTED}" in _flat(result.stderr)


# ── a failed run is reported by its reason code ──────────────────────────────

# The check that finds the missing source has no registered code: its name holds the table's name.
FAILURES = {
    "validation": ({"strategy": "no_such_strategy"}, "config", "mask.unknown_strategy"),
    "no_secret": ({"strategy": "hash"}, "runtime", "keyed_strategy_requires_secret"),
    "no_source": ({"source": "gone.csv", "table": "patients_hiv"}, "decoy", "unregistered_reason"),
}


def _secret(case: str, monkeypatch: pytest.MonkeyPatch) -> tuple[str, ...]:
    """A mask secret, so the validation case gets past the refusal for a missing one."""
    if case != "validation":
        return ()
    monkeypatch.setenv("QA_SECRET", "ab" * 32)
    return ("--mask-secret", "env:QA_SECRET")


@pytest.mark.parametrize("case", sorted(FAILURES))
def test_a_failed_run_sends_its_reason_code(
    tmp_path: Path, hooks, monkeypatch: pytest.MonkeyPatch, case: str
) -> None:
    server = hooks()
    pipeline_args, _, code = FAILURES[case]
    args = ("--notify", f"webhook:{server.url}", *_secret(case, monkeypatch))
    result = _run(_pipeline(tmp_path, **pipeline_args), *args)

    assert result.exit_code != 0
    (body,) = server.bodies
    assert body["detail"] == f"decoy run failure - {code}"
    assert "patients_hiv" not in json.dumps(body)


def test_an_error_without_a_code_is_an_unexpected_error(
    tmp_path: Path, hooks, monkeypatch: pytest.MonkeyPatch
) -> None:
    import decoy_engine

    class SecretiveError(RuntimeError):
        pass

    def boom(*args: object, **kwargs: object) -> None:
        raise SecretiveError("cell value")

    monkeypatch.setattr(decoy_engine, "run_pipeline", boom)
    server = hooks()
    result = _run(_pipeline(tmp_path), "--notify", f"webhook:{server.url}")

    assert result.exit_code != 0
    assert server.bodies[0]["detail"] == "decoy run failure - unexpected_error"


@pytest.mark.parametrize("case", sorted(FAILURES))
def test_the_span_of_a_failed_run_carries_the_reason_code(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, case: str
) -> None:
    pytest.importorskip("opentelemetry.sdk")
    from tests.unit.test_telemetry_exporter import Listener

    collector = Listener()
    pipeline_args, namespace, code = FAILURES[case]
    try:
        args = ("--otel-endpoint", collector.url, *_secret(case, monkeypatch))
        result = _run(_pipeline(tmp_path, **pipeline_args), *args)
        assert result.exit_code != 0
        assert collector.handled.wait(10)
    finally:
        collector.close()
    sent = b"".join(collector.requests)
    assert b"decoy.reason" in sent
    assert f"{namespace}.{code}".encode() in sent
    assert b"patients_hiv" not in sent
