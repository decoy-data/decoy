"""A throwaway TLS identity for loopback test servers.

The outbound purposes refuse plain `http:` for the update check and the upgrade, so a test
server that stands in for them speaks https. `secure` wraps the server socket with a fresh
self-signed certificate for 127.0.0.1 and points `SSL_CERT_FILE` at it, which the default
client context trusts.
"""

from __future__ import annotations

import http.server
import ssl
from pathlib import Path

import pytest
from packaging_tools._test_channel import loopback_identity


def _identity(pem: Path) -> None:
    cert, key = loopback_identity()
    pem.write_bytes(cert + key)


def secure(httpd: http.server.HTTPServer, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Wrap `httpd` in TLS. Every server of one test shares one identity, so one trust file."""
    pem = tmp_path / "loopback.pem"
    if not pem.exists():
        _identity(pem)
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(pem)
    httpd.socket = context.wrap_socket(httpd.socket, server_side=True)
    monkeypatch.setenv("SSL_CERT_FILE", str(pem))
