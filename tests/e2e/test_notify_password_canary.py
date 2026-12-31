"""F31-AUDIT AC2: a webhook URL's password never reaches stdout, stderr or a log record.

A failing job notifies a closed local port, so delivery fails and the notify code logs its
warning. The URL carries a canary token in its path (a password before the host is refused
before the run); the test checks every sink for it.
"""

from __future__ import annotations

import json
import logging
import os
import socket
import subprocess
import sys
from pathlib import Path

import pytest

from decoy import notify
from tests.e2e.test_notify_live_webhook import REPO_ROOT, _write_tiny_pipeline

CANARY = "canary-pw-9f3a7c1e"


def _closed_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def test_webhook_password_absent_from_streams(tmp_path: Path) -> None:
    pipeline = _write_tiny_pipeline(tmp_path)
    (tmp_path / "in.csv").unlink()  # the job fails: its source is gone
    env = dict(os.environ)
    env["PYTHONPATH"] = str(REPO_ROOT / "src") + os.pathsep + env.get("PYTHONPATH", "")
    url = f"http://127.0.0.1:{_closed_port()}/hook/{CANARY}"
    proc = subprocess.run(
        [
            sys.executable,
            *("-m", "decoy", "run", "--no-native", str(pipeline)),
            *("--notify", f"webhook:{url}", "--notify-on", "always", "--json", "-v"),
        ],
        capture_output=True,
        text=True,
        timeout=60,
        cwd=REPO_ROOT,
        env=env,
    )
    assert proc.returncode != 0
    assert CANARY not in proc.stdout
    assert CANARY not in proc.stderr
    entries = json.loads(proc.stdout).get("notify", [])
    assert entries, "the failure must still report a notify entry"
    assert entries[0]["delivered"] is False
    # The host comes from the URL the user typed, so a failure leaves it out.
    assert entries[0] == {"kind": "webhook", "delivered": False}
    assert "127.0.0.1" not in proc.stdout and "127.0.0.1" not in proc.stderr


@pytest.mark.parametrize("scheme_url", ["http://u:{pw}@127.0.0.1:1/h", "http://u:{pw}@[::1]:1/h"])
def test_webhook_password_absent_from_log_records(
    scheme_url: str, caplog: pytest.LogCaptureFixture
) -> None:
    url = scheme_url.format(pw=CANARY)
    with caplog.at_level(logging.DEBUG):
        notify.send_webhook(url, {"kind": "run_failed"}, _max_retries=1)
    assert CANARY not in caplog.text
    assert all(CANARY not in str(r.__dict__) for r in caplog.records)
    assert notify._host_only(url) in ("127.0.0.1", "::1", "[::1]")
