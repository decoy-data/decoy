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
    bodies: list[bytes]

    def do_POST(self) -> None:
        n = int(self.headers.get("Content-Length", "0"))
        self.server.bodies.append(self.rfile.read(n))  # type: ignore[attr-defined]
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
    httpd.bodies = []
    port = httpd.server_address[1]
    scenario = cell.build(root / "proj", port)
    if scenario.native and importlib.util.find_spec("decoy_engine_native") is None:
        pytest.skip("needs the compiled decoy-engine-native companion; the native lane runs it")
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
    run.bodies = list(httpd.bodies)
    h.assert_path_ran(run, scenario.exit, scenario.code)
    if scenario.listener:
        assert len(run.bodies) >= 2, f"expected a body per target, got {len(run.bodies)}"
        # The delivery warning names the bare host, never the port, path or token.
        assert b"webhook 127.0.0.1 unreachable" in run.stderr
        assert b"slack webhook 127.0.0.1 unreachable" in run.stderr
    seen = h.observe(run)
    cell_id = f"{cell.id}/{mode}"
    if any(r["cell"] == cell_id for r in TABLES["known_leak"]):
        h.assert_known_leaks(seen, cell_id, cell.command, TABLES)
    else:
        h.assert_no_marker(seen, cell.command, TABLES["deliberate"])
