"""Where one tester session lives on the node, and the file that fixes what it may publish
(plan 10a.2).

Every run is a new one-shot session in its own folder, made by an exclusive `mkdir` under the
tester lock:

    <run_root>/<pass>/testers/<tester>/<session>/
        session.toml   written once before the agent starts: brief, findings root, issued ids,
                       allowed submission types and the checked harness context
        inbox/         the only writable host path of the sandbox
        capture.log    node-local agent output, never read except for the usage-limit patterns
        refused/       bytes of refused candidates, node-local
        result.toml    written last; a session without it is never read again

Pass-wide files (`needles.txt`, `refusal.json`, `issued/`) stay in `<run_root>/<pass>/`.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from scripts.qa import findings, io
from scripts.qa.sandbox import argv

# The saved session format is shared data and lives in `scripts/qa/session_record.py`; the launcher
# and the host candidate step keep importing these names from here.
from scripts.qa.session_record import (  # noqa: F401
    WORKFLOW_PERSONA,
    SessionConfig,
    allowed_types,
    persona_of,
)

LOCK_KEY = "tester"  # `io.exclusive_claim` key inside the tester folder


@dataclass(frozen=True)
class Paths:
    """Where one tester's files live on the node. The ids are checked once, here."""

    run_root: Path
    pass_id: str
    tester: str

    def __post_init__(self) -> None:
        argv.check_ids(self.pass_id, self.tester)

    @property
    def pass_dir(self) -> Path:
        return self.run_root / self.pass_id

    @property
    def testers_dir(self) -> Path:
        """The parent of every tester folder. Pass-wide folders (the docs snapshot, contexts, briefs)
        sit beside it, so no tester id can name one of them."""
        return self.pass_dir / "testers"

    @property
    def tester_dir(self) -> Path:
        return self.testers_dir / self.tester

    def corpus_copy(self, item: str) -> Path:
        """The pass's verified copy of one corpus item, made by `init`."""
        return self.pass_dir / findings.CORPUS_COPY / item

    @property
    def issued(self) -> Path:
        return self.pass_dir / "issued"

    def prepare(self) -> None:
        """Make the pass and tester folders, each private. `run_root` exists."""
        for folder in (self.pass_dir, self.issued, self.testers_dir, self.tester_dir):
            io.make_private_dir(folder)


@dataclass(frozen=True)
class Session:
    paths: Paths
    name: str

    @classmethod
    def create(cls, paths: Paths) -> Session:
        """Take the next free `s<n>` folder under the tester lock. A taken name is skipped."""
        with io.exclusive_claim(paths.tester_dir / LOCK_KEY, wait=False):
            taken = [
                int(p.name[1:])
                for p in paths.tester_dir.iterdir()
                if re.fullmatch(r"s[1-9][0-9]*", p.name)
            ]
            n = max(taken, default=0) + 1
            while True:
                try:
                    io.new_private_dir(paths.tester_dir / f"s{n}")
                except FileExistsError:
                    n += 1
                    continue
                return cls(paths, f"s{n}")

    @property
    def dir(self) -> Path:
        return self.paths.tester_dir / self.name

    @property
    def inbox(self) -> Path:
        return self.dir / "inbox"

    @property
    def capture(self) -> Path:
        return self.dir / "capture.log"

    @property
    def refused(self) -> Path:
        return self.dir / "refused"

    @property
    def config(self) -> Path:
        return self.dir / "session.toml"

    @property
    def result(self) -> Path:
        return self.dir / "result.toml"

    @property
    def container(self) -> str:
        return argv.container_name(self.paths.pass_id, self.paths.tester, self.name)
