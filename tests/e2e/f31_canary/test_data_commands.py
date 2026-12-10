"""AC4b: the commands that read data, run with markers planted and every output searched.

Each cell proves its path ran (exit code and code of the row), then asserts that no marker is on
a surface its command may not show. A cell with a ``known_leak`` row asserts the marker on
exactly the surfaces the rows name, so it fails when a leak closes or moves.
"""

from __future__ import annotations

import http.server
import importlib.util
import threading
from pathlib import Path

import pytest

from tests.command_tree import json_leaf_commands
from tests.e2e.f31_canary import _harness as h
from tests.e2e.f31_canary._cells import CELLS, Cell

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


def _modes(cell: Cell) -> list[str]:
    return ["human", "json"] if cell.json_ok and cell.command in JSON_COMMANDS else ["human"]


PARAMS = [(c, m) for c in CELLS for m in _modes(c)]


@pytest.mark.parametrize("cell,mode", PARAMS, ids=[f"{c.id}/{m}" for c, m in PARAMS])
def test_cell(cell: Cell, mode: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = h.make_root(tmp_path)
    httpd = http.server.HTTPServer(("127.0.0.1", 0), _Sink)
    httpd.requests = []
    port = httpd.server_address[1]
    scenario = cell.build(root / "proj", port)
    if scenario.native and importlib.util.find_spec("decoy_engine_native") is None:
        pytest.skip(
            "needs the compiled decoy-engine-native companion, which no CLI venv has. Run it on "
            "the Dell with /home/louis/decoy/venv-native-spike/bin/python and the CLI venv's "
            "site-packages on PYTHONPATH (passes there); no gate lane runs it yet"
        )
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
    run.bodies = [body for _, body in httpd.requests]
    h.assert_path_ran(run, scenario.exit, scenario.code)
    if scenario.listener:
        _assert_one_delivery_per_target(httpd.requests, run.stderr)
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


def test_every_known_leak_and_deliberate_row_resolves_to_a_collected_cell() -> None:
    """A renamed or removed scenario must not leave a row that nothing consults."""
    ids = {f"{cell.id}/{mode}" for cell, mode in PARAMS}
    stranded = [r["cell"] for r in TABLES["known_leak"] if r["cell"] not in ids]
    assert stranded == []
    roots = {cell.id for cell in CELLS}
    assert [r["cell"] for r in TABLES["deliberate"] if r["cell"] not in roots] == []
    commands = {cell.id: cell.command for cell in CELLS}
    assert [r["cell"] for r in TABLES["deliberate"] if commands[r["cell"]] != r["command"]] == []
