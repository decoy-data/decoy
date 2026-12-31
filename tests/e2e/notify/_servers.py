"""Loopback SMTP and webhook servers, and the small pipelines the notify tests run."""

from __future__ import annotations

import json
import os
import signal
import socket
import socketserver
import ssl
import struct
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from typer.testing import CliRunner

from decoy.__main__ import app

runner = CliRunner()
EMAIL = ("--notify", "email:ops@example.test")
PASSWORD = "made-up-smtp-password-7Q4Z"


# ── loopback servers ─────────────────────────────────────────────────────────


class _Smtp(socketserver.BaseRequestHandler):
    """One connection to a `Mail` server."""

    def handle(self) -> None:
        self.mail: Mail = self.server.mail  # type: ignore[attr-defined]
        implicit = self.mail.tls == "implicit"
        try:
            sock = self.request
            if self.mail.tls in ("reset", "stall"):
                self._drop(sock)
                return
            if implicit:
                sock = self.mail.context.wrap_socket(sock, server_side=True)
            sock.sendall(b"220 localhost\r\n")
            self._serve(sock, secure=implicit)
        except (OSError, ssl.SSLError):
            return

    def _drop(self, sock) -> None:
        """A server on the implicit TLS port that never finishes the handshake."""
        sock.recv(1)  # the client's first TLS bytes: the connection itself worked
        if self.mail.tls == "stall":
            time.sleep(12)  # past the 10 seconds Decoy waits
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0))
        os.close(sock.detach())

    def _serve(self, sock, *, secure: bool) -> None:
        lines = sock.makefile("rb")
        for raw in lines:
            command = raw.decode().strip()
            verb = command.split(" ", 1)[0].upper()
            self.mail.commands.append(command)
            if secure:
                self.mail.encrypted.append(verb)
            if verb == "STARTTLS":
                self._start_tls(sock)
                if self.mail.tls != "refuses":
                    return
                continue
            if verb == "MAIL" and self.mail.tls == "vanishes":
                return  # a later command fails, after TLS was set up
            if verb == "DATA":
                sock.sendall(b"354 go\r\n")
                body = iter(lines.readline, b".\r\n")
                self.mail.messages.append("".join(line.decode() for line in body))
                if self.mail.tls == "slow-ack":  # a stop while the client waits for the answer
                    signal.pthread_kill(threading.main_thread().ident, signal.SIGINT)
                    time.sleep(0.5)
            sock.sendall(self._reply(verb, secure))
            if verb == "QUIT":
                return

    def _start_tls(self, sock) -> None:
        if self.mail.tls == "refuses":
            sock.sendall(b"454 not now\r\n")
        elif self.mail.tls == "breaks":
            sock.sendall(b"220 go\r\nthis is not a TLS record\r\n")
        else:
            sock.sendall(b"220 go\r\n")
            self._serve(self.mail.context.wrap_socket(sock, server_side=True), secure=True)

    def _reply(self, verb: str, secure: bool) -> bytes:
        offers = self.mail.tls in ("starttls", "refuses", "breaks", "vanishes") and not secure
        offer = "250-STARTTLS\r\n" if offers else ""
        replies = {
            "EHLO": f"250-localhost\r\n{offer}250 AUTH PLAIN\r\n",
            "AUTH": "235 ok\r\n",
            "QUIT": "250 ok\r\n" if self.mail.tls == "bad-quit" else "221 bye\r\n",
        }
        return replies.get(verb, "250 ok\r\n").encode()


class Mail:
    """A small SMTP server. `tls` is "none", "starttls" or "implicit"; "refuses" and "breaks"
    offer STARTTLS and then fail it, and "bad-quit" answers QUIT with the wrong code."""

    def __init__(self, tls: str, pem: Path) -> None:
        self.tls = tls
        self.commands: list[str] = []
        self.encrypted: list[str] = []
        self.messages: list[str] = []
        self.context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        self.context.load_cert_chain(pem)
        self.server = socketserver.ThreadingTCPServer(("127.0.0.1", 0), _Smtp)
        self.server.mail = self  # type: ignore[attr-defined]
        self.server.daemon_threads = True
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    @property
    def said(self) -> str:
        return "\n".join(self.commands)

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()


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


# ── pipelines ────────────────────────────────────────────────────────────────


def pipeline(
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


def run(pipeline: Path, *args: str):
    return runner.invoke(app, ["run", str(pipeline), "--no-native", *args])


def flat(text: str) -> str:
    return " ".join(text.split())


def warning_entry(code: str) -> dict:
    return {"code": code, "table": None, "column": None, "count": 1}


def root_span(collector) -> tuple[int, dict]:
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
