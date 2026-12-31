"""Fixtures of the notify tests. Every server is a loopback server the test starts, and
`socket.getfqdn` is replaced, so `smtplib` looks up no name."""

from __future__ import annotations

import socket
from collections.abc import Iterator
from pathlib import Path

import pytest
from packaging_tools._test_channel import loopback_identity

from tests.e2e.notify._servers import PASSWORD, Hooks, Mail


@pytest.fixture(autouse=True)
def _env(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("HOST", "PORT", "USER", "PASS", "FROM"):
        monkeypatch.delenv(f"DECOY_NOTIFY_SMTP_{name}", raising=False)
    for name in ("SSL_CERT_FILE", "DECOY_NOTIFY_WEBHOOK_SECRET", "DECOY_MASK_SECRET"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(socket, "getfqdn", lambda *a: "localhost.localdomain")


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


@pytest.fixture
def hooks() -> Iterator:
    made: list[Hooks] = []

    def make(status: int = 200) -> Hooks:
        made.append(Hooks(status))
        return made[-1]

    yield make
    for server in made:
        server.close()
