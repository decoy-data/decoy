"""`decoy upgrade` refuses a failed download with its own code and text.

Each required file fails on its own: the version document, its signature, the bundle and the
bundle signature. A local TLS server stands in for the failing host. `current` stays.
"""

from __future__ import annotations

import http.server
import threading

import pytest
from tests.loopback_tls import secure
from tests.unit.distribution._channel import DOC_URL, Channel

from decoy.cli import upgrade as upgrade_mod
from decoy.cli.exit_codes import EXIT_RUNTIME

CANARY = "CANARY-path-91ab"
_REAL_FETCH = upgrade_mod._fetch


class _Host(http.server.BaseHTTPRequestHandler):
    mode: str = "404"
    broken: str = "bundle"

    def do_GET(self) -> None:
        if self.mode == "drop":
            self.close_connection = True
            return
        if self.mode in ("cut", "not-ascii", "not-base64"):
            body = {"cut": b"short", "not-ascii": b"\xff\xfe", "not-base64": b"<html>"}[self.mode]
            self.send_response(200)
            self.send_header("Content-Length", "1000" if self.mode == "cut" else str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            self.close_connection = True
            return
        self.send_response(int(self.mode))
        self.end_headers()

    def log_message(self, *args: object) -> None:
        pass


def _file_of(url: str) -> str:
    if url == DOC_URL:
        return "document"
    if url == DOC_URL + ".sig":
        return "document_signature"
    if url.endswith(".sig"):
        return "bundle_signature"
    return "sidecar" if url.endswith(".sha256") else "bundle"


@pytest.fixture
def host(channel: Channel, tmp_path, monkeypatch: pytest.MonkeyPatch):
    """An installed 99.0.0, a newer release, and a server that fails for the file `broken`."""
    httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Host)
    secure(httpd, tmp_path, monkeypatch)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    base = f"https://127.0.0.1:{httpd.server_address[1]}/{CANARY}"
    for name in ("http_proxy", "https_proxy", "HTTP_PROXY", "HTTPS_PROXY"):
        monkeypatch.delenv(name, raising=False)
    channel.publish(channel.pins.k1)
    assert channel.run().exit_code == 0
    channel.publish(channel.pins.k1, version="100.0.0", serial=6, also_bundle="98.0.0")

    def fetch(url: str, purpose: str = "upgrade_artifact") -> bytes:
        if _file_of(url) == _Host.broken:
            return _REAL_FETCH(f"{base}/file", purpose)
        return channel.fetch(url, purpose)

    monkeypatch.setattr(upgrade_mod, "_fetch", fetch)
    yield _Host
    httpd.shutdown()
    httpd.server_close()


_PINNED = ("--version", "98.0.0")


@pytest.mark.parametrize(
    ("broken", "mode", "args", "code", "said"),
    [
        ("bundle", "404", _PINNED, "upgrade_version_not_found", "that version was not found"),
        ("bundle", "404", (), "upgrade_version_not_found", "the latest release was not found"),
        ("bundle", "403", _PINNED, "upgrade_download_refused", "check the version number"),
        ("bundle", "500", _PINNED, "upgrade_server_error", "server error"),
        ("bundle", "599", _PINNED, "upgrade_server_error", "server error"),
        ("bundle", "600", _PINNED, "upgrade_download_failed", "the download failed"),
        ("bundle", "410", _PINNED, "upgrade_download_failed", "the download failed"),
        ("bundle", "drop", _PINNED, "upgrade_connection_lost", "connection"),
        ("bundle", "cut", _PINNED, "upgrade_connection_lost", "connection"),
        ("bundle_signature", "404", _PINNED, "upgrade_signature_invalid", "the bundle signature"),
        ("bundle_signature", "404", (), "upgrade_signature_invalid", "the bundle signature"),
        ("bundle_signature", "not-ascii", (), "upgrade_signature_invalid", "the bundle signature"),
        ("bundle_signature", "not-base64", (), "upgrade_signature_invalid", "the bundle signature"),
        ("bundle_signature", "403", _PINNED, "upgrade_download_refused", "proxy or mirror"),
        ("bundle_signature", "503", (), "upgrade_server_error", "server error"),
        ("document", "404", (), "upgrade_endpoint_unreachable", "version document was not found"),
        ("document", "403", _PINNED, "upgrade_download_refused", "proxy or mirror"),
        ("document", "503", (), "upgrade_server_error", "server error"),
        ("document", "drop", (), "upgrade_endpoint_unreachable", "could not be downloaded"),
        ("document", "cut", (), "upgrade_endpoint_unreachable", "could not be downloaded"),
        ("document_signature", "cut", (), "upgrade_endpoint_unreachable", "or its signature"),
        (
            "document_signature",
            "404",
            (),
            "upgrade_signature_invalid",
            "version-document signature",
        ),
        (
            "document_signature",
            "not-ascii",
            (),
            "upgrade_signature_invalid",
            "version-document signature",
        ),
        (
            "document_signature",
            "not-base64",
            (),
            "upgrade_signature_invalid",
            "version-document signature",
        ),
        ("document_signature", "403", (), "upgrade_download_refused", "refused the request"),
    ],
)
def test_a_failed_download_has_its_own_code_and_text(
    channel: Channel,
    host,
    monkeypatch: pytest.MonkeyPatch,
    broken: str,
    mode: str,
    args: tuple[str, ...],
    code: str,
    said: str,
) -> None:
    monkeypatch.setattr(host, "broken", broken)
    monkeypatch.setattr(host, "mode", mode)

    error = channel.error(*args)
    human = channel.run(*args)

    assert error["code"] == code, error
    assert said in error["error"]
    assert "The installed version is unchanged." in error["error"]
    if broken != "bundle" and args == _PINNED:
        assert "version number" not in error["error"]
    assert human.exit_code == EXIT_RUNTIME
    for shown in (human.output, str(error)):
        assert CANARY not in shown
        assert "127.0.0.1" not in shown
        assert "Traceback" not in shown
        assert "internal error" not in shown
    assert channel.current() == "99.0.0"
