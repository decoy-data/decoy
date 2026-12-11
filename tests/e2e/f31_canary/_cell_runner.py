"""Run one cell in one mode and check it: shared by the data and the other-command test files.

A cell proves its path ran (exit code and code of its row), then asserts that no marker is on a
surface its command may not show. A cell with a ``known_leak`` row asserts the marker on exactly
the surfaces the rows name, so it fails when a leak closes or moves.
"""

from __future__ import annotations

import http.server
import threading
from pathlib import Path

import pytest

from tests.command_tree import json_leaf_commands
from tests.e2e.f31_canary import _harness as h
from tests.e2e.f31_canary._cells import CELLS, Cell
from tests.e2e.f31_canary._cells_other import OTHER_CELLS

TABLES = h.load_tables()
JSON_COMMANDS = json_leaf_commands()


class _Sink(http.server.BaseHTTPRequestHandler):
    """Records (request path, body) of every POST and answers with a failure that is not retried."""

    def do_POST(self) -> None:
        n = int(self.headers.get("Content-Length", "0"))
        self.server.requests.append((self.path, self.rfile.read(n)))  # type: ignore[attr-defined]
        self.send_response(400)  # a failure the CLI does not retry
        self.end_headers()

    def log_message(self, *args: object) -> None:
        pass


def modes(cell: Cell) -> list[str]:
    return ["human", "json"] if cell.json_ok and cell.command in JSON_COMMANDS else ["human"]


ALL_CELLS = [*CELLS, *OTHER_CELLS]


def params(cells: list[Cell]) -> list[tuple[Cell, str]]:
    """The (cell, mode) pairs of one cell list, in table order."""
    return [(c, m) for c in cells for m in modes(c)]


def ids(pairs: list[tuple[Cell, str]]) -> list[str]:
    return [f"{c.id}/{m}" for c, m in pairs]


def execute(cell: Cell, mode: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = h.make_root(tmp_path)
    httpd = http.server.HTTPServer(("127.0.0.1", 0), _Sink)
    httpd.requests = []  # type: ignore[attr-defined]
    port = httpd.server_address[1]
    scenario = cell.build(root / "proj", port)
    if scenario.listener:
        from tests.loopback_tls import secure

        secure(httpd, tmp_path, monkeypatch)
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
    argv = [*scenario.argv, *(["--json"] if mode == "json" else [])]
    try:
        run = h.run_command(argv, root, env=scenario.env)
    finally:
        if scenario.listener:
            httpd.shutdown()  # blocks unless serve_forever is running
        httpd.server_close()
    run.bodies = [body for _, body in httpd.requests]  # type: ignore[attr-defined]
    h.assert_path_ran(
        run,
        scenario.exit,
        scenario.code_human if mode == "human" and scenario.code_human else scenario.code,
    )
    if scenario.listener:
        _assert_one_delivery_per_target(httpd.requests, run.stderr)  # type: ignore[attr-defined]
    seen = h.observe(run)
    cell_id = f"{cell.id}/{mode}"
    if any(r["cell"] == cell_id for r in TABLES["known_leak"]):
        h.assert_known_leaks(seen, cell_id, TABLES)
    else:
        h.assert_no_marker(seen, cell.id, TABLES["deliberate"])


def _assert_one_delivery_per_target(requests: list[tuple[str, bytes]], stderr: bytes) -> None:
    """Each notify target got its own request, and each body names the failed job.

    The webhook retries, so it may receive several; the Slack hook is tried once. A total count
    would let one target's retries stand in for the other."""
    for prefix, warning in (
        ("/hook/", b"webhook 127.0.0.1"),
        ("/slack/", b"slack webhook 127.0.0.1"),
    ):
        bodies = [body for path, body in requests if path.startswith(prefix)]
        assert bodies, f"no request reached the {prefix} target: {[p for p, _ in requests]}"
        assert all(b"failure" in body for body in bodies), f"{prefix} body lacks the failure label"
        assert warning + b" unreachable" in stderr  # the warning names the bare host only
