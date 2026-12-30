"""Loopback SMTP and webhook servers, and the small pipelines the notify tests run."""

from __future__ import annotations

import json
import socketserver
import ssl
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from typer.testing import CliRunner

from decoy.__main__ import app

runner = CliRunner()
EMAIL = ("--notify", "email:ops@example.test")
PASSWORD = "made-up-smtp-password-7Q4Z"


# ── loopback servers ─────────────────────────────────────────────────────────


class Mail:
    """A small SMTP server. `tls` is "none", "starttls" or "implicit"; "refuses" and "breaks"
    offer STARTTLS and then fail it, and "bad-quit" answers QUIT with the wrong code."""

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
                    if verb == "STARTTLS" and tls == "refuses":
                        sock.sendall(b"454 not now\r\n")
                        continue
                    if verb == "STARTTLS" and tls == "breaks":
                        sock.sendall(b"220 go\r\nthis is not a TLS record\r\n")
                        return
                    if verb == "STARTTLS":
                        sock.sendall(b"220 go\r\n")
                        self._serve(context.wrap_socket(sock, server_side=True), secure=True)
                        return
                    if verb == "DATA":
                        sock.sendall(b"354 go\r\n")
                        body = iter(lines.readline, b".\r\n")
                        mail.messages.append("".join(line.decode() for line in body))
                    offers = tls in ("starttls", "refuses", "breaks") and not secure
                    offer = "250-STARTTLS\r\n" if offers else ""
                    reply = {
                        "EHLO": f"250-localhost\r\n{offer}250 AUTH PLAIN\r\n",
                        "AUTH": "235 ok\r\n",
                        "QUIT": "250 ok\r\n" if tls == "bad-quit" else "221 bye\r\n",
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
