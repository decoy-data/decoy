"""A project on disk, and a CLI process that a test holds, signals and waits for."""

from __future__ import annotations

import json
import os
import select
import signal
import subprocess
import sys
import time
from collections.abc import Sequence
from pathlib import Path

from tests.child_env import child_env

CHILD = Path(__file__).with_name("_child.py")
TIMEOUT = 120.0
ROWS = "a\nsynthetic-one\nsynthetic-two\nsynthetic-three\n"

# The points a test can hold at, each a function the run calls while it holds scratch.
SNAPSHOT = {"target": "decoy.cli.run._prepare:acquire_relation", "label": "snapshot"}
# A command's one output file, written under its temporary name and not yet published.
STAGED = {"target": "decoy._atomic:_publish", "when": "before", "label": "staged"}
# The same for a `run`, which publishes small layout files before its outputs.
WRITTEN = {"target": "decoy.cli.io._targets:_write_csv", "label": "written"}
# The removal of the run's engine scratch, the `--duckdb-source` snapshot included.
CLEANUP = {
    "target": "decoy_engine.fileaccess._scratch:_reclaim",
    "when": "before",
    "label": "cleanup",
}


class Project:
    """A project folder with one mask pipeline per name, a private TMPDIR and DECOY_HOME."""

    def __init__(self, root: Path, *names: str) -> None:
        self.root = root
        self.tmp = root / "tmp"
        for folder in (self.tmp, root / "home"):
            folder.mkdir(parents=True)
        (root / "data.csv").write_text(ROWS, encoding="utf-8")
        self.env = child_env()
        for unused in ("DECOY_DEBUG", "DECOY_PROJECT", "TEMP", "TMP"):
            self.env.pop(unused, None)
        self.env.update(TMPDIR=str(self.tmp), DECOY_HOME=str(root / "home"), QA_SECRET="s3" * 32)
        made = [sys.executable, "-m", "decoy", "--no-update-check", "project", "new", "."]
        subprocess.run(
            made, cwd=root, env=self.env, check=True, capture_output=True, timeout=TIMEOUT
        )
        for name in names or ("p",):
            self.pipeline(name)

    def pipeline(self, name: str) -> None:
        folder = self.root / "pipelines" / name
        folder.mkdir(parents=True)
        (folder / "pipeline.yaml").write_text(
            "version: 2\n"
            "global_settings: {mask_secret_ref: 'env:QA_SECRET'}\n"
            "sources: {t: {type: file, format: csv, has_header: true, path: ../../data.csv}}\n"
            "tables: [{name: t, columns: [{name: a, strategy: redact}]}]\n"
            f"targets: {{t: {{type: file, format: csv, path: {name}.csv}}}}\n",
            encoding="utf-8",
        )

    def duckdb(self) -> str:
        """A DuckDB file with the source rows; returns the `--duckdb-source` value."""
        import duckdb

        path = self.root / "t.duckdb"
        con = duckdb.connect(str(path))
        try:
            con.execute(
                "create table t as select 'synthetic-' || i::varchar as a from range(9) r(i)"
            )
        finally:
            con.close()
        return f"t={path}"

    def scratch(self) -> list[str]:
        """Every entry under TMPDIR, as relative paths."""
        return sorted(str(p.relative_to(self.tmp)) for p in self.tmp.rglob("*"))

    def files(self) -> list[str]:
        """Every file in the project that a run could have made: outputs and staged files."""
        skip = {"tmp", "home", "pipelines", ".decoy"}
        fixed = {"data.csv", "decoy.yaml", "t.duckdb"}
        found = []
        for path in self.root.rglob("*"):
            relative = path.relative_to(self.root)
            if path.is_file() and relative.parts[0] not in skip and str(relative) not in fixed:
                if path.name in (".gitignore", "PIPELINE"):
                    continue
                found.append(str(relative))
        return sorted(found)


class Cli:
    """One `decoy` process in its own process group, with the holds of its spec."""

    def __init__(
        self,
        project: Project,
        args: Sequence[str],
        holds: Sequence[dict] = (),
        *,
        in_children: Sequence[dict] = (),
        ignore: Sequence[int] = (),
        terminal: int | None = None,
        stdout: int | None = None,
        closed: int | None = None,
        run_as: Sequence[str] | None = None,
        env: dict[str, str] | None = None,
    ) -> None:
        channel = project.root / "home"
        self.ready, self.release = channel / "ready", channel / "release"
        for fifo in (self.ready, self.release):
            if not fifo.exists():
                os.mkfifo(fifo)
        self._ready_fd = os.open(self.ready, os.O_RDONLY | os.O_NONBLOCK)
        self._keep_open = os.open(self.ready, os.O_WRONLY)  # no end of file between writers
        self._buffer = b""
        spec = {
            "ready": str(self.ready),
            "release": str(self.release),
            "holds": list(holds),
            "hold_in_children": list(in_children),
        }

        def set_signals() -> None:
            os.umask(0o022)  # so the mode of a finished file is the same on every node
            # A test runner may itself run with SIGINT or SIGHUP ignored, which a child inherits.
            for signum in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
                signal.signal(signum, signal.SIG_IGN if signum in ignore else signal.SIG_DFL)
            if closed is not None:
                os.close(closed)

        streams = (
            {"stdout": subprocess.PIPE, "stderr": subprocess.PIPE}
            if terminal is None
            else {"stdin": terminal, "stdout": terminal, "stderr": terminal}
        )
        if stdout is not None:
            streams["stdout"] = stdout
        if args[0] in ("run",):
            args = [*args, "--no-native"]  # the nodes carry no native companion
        self.proc = subprocess.Popen(
            [*(run_as or [sys.executable, str(CHILD), json.dumps(spec)]), *args],
            cwd=project.root,
            env=env or project.env,
            start_new_session=True,
            preexec_fn=set_signals,
            **streams,
        )
        self.out = self.err = ""

    def held(self, label: str) -> int:
        """Wait until a process says it is at `label`; return its pid."""
        deadline = time.monotonic() + TIMEOUT
        while b"\n" not in self._buffer:
            assert time.monotonic() < deadline, f"nothing reached {label}"
            assert select.select([self._ready_fd], [], [], 0.1)[0] or self.proc.poll() is None, (
                f"the process ended before {label}: {self._drain()}"
            )
            if select.select([self._ready_fd], [], [], 0)[0]:
                self._buffer += os.read(self._ready_fd, 4096)
        line, self._buffer = self._buffer.split(b"\n", 1)
        found, pid = line.decode().split()
        assert found == label
        return int(pid)

    def let_go(self) -> None:
        # Non-blocking: a process that ended instead of waiting fails the test, never hangs it.
        fd = os.open(self.release, os.O_WRONLY | os.O_NONBLOCK)
        os.write(fd, b"x")
        os.close(fd)

    def signal(self, signum: int) -> None:
        os.kill(self.proc.pid, signum)

    def signal_group(self, signum: int) -> None:
        os.killpg(self.proc.pid, signum)

    def _drain(self) -> str:
        self.out, self.err = (
            (s or b"").decode(errors="replace") for s in self.proc.communicate(timeout=TIMEOUT)
        )
        return f"exit {self.proc.returncode}\n{self.out}\n{self.err}"

    def wait(self) -> int:
        self._drain()
        return self.proc.returncode

    def left_running(self) -> bool:
        try:
            os.killpg(self.proc.pid, 0)
        except (ProcessLookupError, PermissionError):
            return False
        return True

    def close(self) -> None:
        """Never leave a process behind, whatever the test found."""
        if self.left_running():
            os.killpg(self.proc.pid, signal.SIGKILL)
        self.proc.wait(timeout=TIMEOUT)
        for pipe in (self.proc.stdout, self.proc.stderr):
            if pipe is not None:
                pipe.close()
        os.close(self._ready_fd)
        os.close(self._keep_open)
