"""A zero-byte source is refused by name as an empty file, by `validate` and by `run`."""

from __future__ import annotations

from pathlib import Path

import pytest

from decoy.__main__ import app
from tests.e2e.delivery_sink._support import latest, project, runner


@pytest.mark.parametrize("command", ["validate", "run"])
def test_a_zero_byte_source_says_the_file_is_empty(tmp_path: Path, command: str) -> None:
    root, yml = project(tmp_path, tables=2)
    (root / "in2.csv").write_bytes(b"")
    result = runner.invoke(app, [command, str(yml)])
    assert result.exit_code == 1, result.output
    text = " ".join(result.output.split())
    assert "a source was not parsed, and the source file of t2 is empty (0 bytes)" in text
    assert "(Exception)" not in text
    assert latest(root) is None
