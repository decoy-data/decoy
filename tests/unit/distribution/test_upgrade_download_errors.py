"""`decoy upgrade` refuses a failed download with its own code and text.

A local TLS server stands in for the release host. Nothing is installed and `current` stays.
"""

from __future__ import annotations

import http.server
import threading

import pytest
from tests.loopback_tls import secure
from tests.unit.distribution._channel import Channel

from decoy.cli import upgrade as upgrade_mod
from decoy.cli.exit_codes import EXIT_RUNTIME

CANARY = "CANARY-path-91ab"
_REAL_FETCH = upgrade_mod._fetch


class _Host(http.server.BaseHTTPRequestHandler):
    mode: str = "404"
    base: str = ""

    def do_GET(self) -> None:
        if self.mode == "drop":
            self.close_connection = True
            return
        if self.mode == "cut":
            self.send_response(200)
            self.send_header("Content-Length", "1000")
            self.end_headers()
            self.wfile.write(b"short")
            self.close_connection = True
            return
        self.send_error(int(self.mode))

    def log_message(self, *args: object) -> None:
        pass


@pytest.fixture
def host(channel: Channel, tmp_path, monkeypatch: pytest.MonkeyPatch):
    """A channel whose release files come from a server that fails as `host.mode` says."""
    httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Host)
    secure(httpd, tmp_path, monkeypatch)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    base = f"https://127.0.0.1:{httpd.server_address[1]}/{CANARY}"
    monkeypatch.setenv("DECOY_BUNDLE_BASE", base)
    for name in ("http_proxy", "https_proxy", "HTTP_PROXY", "HTTPS_PROXY"):
        monkeypatch.delenv(name, raising=False)

    def fetch(url: str, purpose: str = "upgrade_artifact") -> bytes:
        if url.startswith(base):
            return _REAL_FETCH(url, purpose)
        return channel.fetch(url, purpose)

    monkeypatch.setattr(upgrade_mod, "_fetch", fetch)
    monkeypatch.setattr(_Host, "base", base)
    channel.publish(channel.pins.k1)
    yield _Host
    httpd.shutdown()
    httpd.server_close()


@pytest.mark.parametrize(
    ("mode", "code", "said"),
    [
        ("404", "upgrade_version_not_found", "that version was not found"),
        ("403", "upgrade_download_refused", "refused the request"),
        ("500", "upgrade_server_error", "server error"),
        ("503", "upgrade_server_error", "server error"),
        ("410", "upgrade_download_failed", "could not be downloaded"),
        ("drop", "upgrade_connection_lost", "connection"),
        ("cut", "upgrade_connection_lost", "connection"),
    ],
)
def test_a_failed_download_has_its_own_code_and_text(
    channel: Channel, host, monkeypatch: pytest.MonkeyPatch, mode: str, code: str, said: str
) -> None:
    monkeypatch.setattr(host, "mode", mode)
    # A release is installed first, from the channel itself, so there is a version to keep.
    monkeypatch.delenv("DECOY_BUNDLE_BASE")
    assert channel.run().exit_code == 0
    monkeypatch.setenv("DECOY_BUNDLE_BASE", host.base)
    before = channel.snapshot()
    assert before[1] == "99.0.0"

    error = channel.error("--version", "98.0.0")
    human = channel.run("--version", "98.0.0")

    assert error["code"] == code
    assert said in error["error"]
    assert "The installed version is unchanged." in error["error"]
    assert human.exit_code == EXIT_RUNTIME
    for shown in (human.output, str(error)):
        assert CANARY not in shown
        assert "127.0.0.1" not in shown
        assert "Traceback" not in shown
        assert "internal error" not in shown
    assert channel.snapshot() == before


def test_a_missing_latest_release_does_not_blame_a_typed_version(
    channel: Channel, host, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(host, "mode", "404")

    error = channel.error()

    assert error["code"] == "upgrade_version_not_found"
    assert "latest release" in error["error"]
