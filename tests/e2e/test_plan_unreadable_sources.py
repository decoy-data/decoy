"""A source that can be read only once: `validate` and `--explain-plan` open none of it.

Each command runs in its own process with a time limit, since a read of an idle pipe never returns.
"""

from __future__ import annotations

import json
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


@pytest.mark.parametrize("command", (["validate"], ["run", "--explain-plan", "--no-native"]))
@pytest.mark.parametrize("kind", ("fifo", "stdin", "link"))
def test_the_command_ends_without_reading_the_pipe(
    kind: str, command: list[str], tmp_path: Path
) -> None:
    source = "/dev/stdin"
    if kind == "link":
        # `link/..` is collapsed before the link is followed, so the file read is the pipe
        # beside the job, not the regular file the link's parent holds.
        (tmp_path / "other" / "nested").mkdir(parents=True)
        (tmp_path / "other" / "input.parquet").write_bytes(b"x")
        (tmp_path / "link").symlink_to(tmp_path / "other" / "nested")
        os.mkfifo(tmp_path / "input.parquet")
        source = "link/../input.parquet"
    if kind == "fifo":
        source = str(tmp_path / "t.parquet")
        os.mkfifo(source)
    # A pipe whose write end the test holds: it never reaches its end while the command runs.
    # (`communicate` would close a `stdin=PIPE` at once.)
    read_end, write_end = os.pipe()
    try:
        with subprocess.Popen(
            [
                sys.executable,
                "-m",
                "decoy",
                command[0],
                str(_job(tmp_path, source)),
                *command[1:],
                "--json",
            ],
            cwd=tmp_path,
            env={**os.environ, **secret_env()},
            stdin=read_end,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        ) as process:
            try:
                out, _ = process.communicate(timeout=60)
            finally:
                process.kill()
    finally:
        os.close(read_end)
        os.close(write_end)
    document = json.loads(out)
    assert process.returncode == 1, document
    assert [m["code"] for m in document["messages"]] == ["source.t.is_file"]
