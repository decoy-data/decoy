"""A source that can be read only once: `validate` and `--explain-plan` open none of it.

Each command runs in its own process with a time limit, since a read of an idle pipe never returns.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

from tests.keyed_secret import TEST_MASK_SECRET_REF, secret_env

pytestmark = pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="needs named pipes")


def _job(tmp_path: Path, source: str) -> Path:
    config = {
        "version": 2,
        "global_settings": {"seed": 1, "mask_secret_ref": TEST_MASK_SECRET_REF},
        "sources": {"t": {"type": "file", "format": "parquet", "path": source}},
        "tables": [{"name": "t", "columns": [{"name": "id", "strategy": "redact"}]}],
        "targets": {"t": {"type": "file", "format": "parquet", "path": "out.parquet"}},
    }
    path = tmp_path / "job.yaml"
    path.write_text(yaml.safe_dump(config), encoding="utf-8")
    return path


@pytest.mark.parametrize("command", (["validate"], ["run", "--explain-plan"]))
@pytest.mark.parametrize("kind", ("fifo", "stdin"))
def test_the_command_ends_without_reading_the_pipe(
    kind: str, command: list[str], tmp_path: Path
) -> None:
    source = "/dev/stdin"
    if kind == "fifo":
        source = str(tmp_path / "t.parquet")
        os.mkfifo(source)
    with subprocess.Popen(
        [sys.executable, "-m", "decoy", command[0], str(_job(tmp_path, source)), *command[1:]],
        cwd=tmp_path,
        env={**os.environ, **secret_env()},
        stdin=subprocess.PIPE,  # open and never written
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    ) as process:
        try:
            process.wait(timeout=60)
        finally:
            process.kill()
        assert process.stderr is not None and b"Traceback" not in process.stderr.read()
    assert process.returncode != 0
