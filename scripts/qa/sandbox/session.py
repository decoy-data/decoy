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
import sys
from dataclasses import dataclass
from pathlib import Path

if sys.version_info >= (3, 11):
    import tomllib
else:
    import tomli as tomllib

from scripts.qa import findings, io, submission, textio
from scripts.qa.sandbox import SandboxError, argv

LOCK_KEY = "tester"  # `io.exclusive_claim` key inside the tester folder
_CHARTER_PERSONA = re.compile(r"p([1-9][0-9]?)-")
# Which submission types a persona may send. Only the CI persona hands in a workflow.
WORKFLOW_PERSONA = "P3"


def persona_of(charter: str) -> str:
    """The persona a charter file belongs to: `p3-ci-engineer` is `P3`, a checklist has none."""
    found = _CHARTER_PERSONA.match(charter)
    return f"P{found.group(1)}" if found else ""


def allowed_types(persona: str) -> tuple[str, ...]:
    if persona == WORKFLOW_PERSONA:
        return (submission.FINDING, submission.WORKFLOW_CANDIDATE)
    return (submission.FINDING,)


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


@dataclass(frozen=True)
class SessionConfig:
    """The trusted inputs of one session, fixed before the agent starts."""

    charter: str
    findings_root: Path
    ids: tuple[str, ...]
    allowed: tuple[str, ...]
    context: findings.HarnessContext

    def __post_init__(self) -> None:
        if self.context.persona != persona_of(self.charter):
            raise SandboxError("the context persona does not match the brief")
        if self.allowed != allowed_types(self.context.persona):
            raise SandboxError("the allowed submission types do not match the persona")
        if not self.findings_root.is_absolute():
            raise SandboxError("the findings root is not an absolute path")

    @classmethod
    def for_launch(
        cls,
        charter: str,
        findings_root: Path,
        ids: tuple[str, ...],
        context: findings.HarnessContext,
    ) -> SessionConfig:
        """The config a launch writes: the allowed types come from the trusted persona."""
        return cls(
            charter, Path(findings_root).resolve(), ids, allowed_types(context.persona), context
        )

    def dumps(self) -> bytes:
        doc = {
            "charter": self.charter,
            "findings_root": str(self.findings_root),
            "ids": ",".join(self.ids),
            "allowed": ",".join(self.allowed),
            "tester": self.context.tester,
            **self.context.fields(),
        }
        return textio.render(doc, findings.SCHEMA_VERSION)

    @classmethod
    def loads(cls, text: str) -> SessionConfig:
        """Strict reader: exact string members; the context goes through its own reader."""
        try:
            doc = tomllib.loads(text)
        except tomllib.TOMLDecodeError:
            raise SandboxError("the session file is not valid") from None
        names = ("charter", "findings_root", "ids", "allowed")
        known = {*names, *findings.CONTEXT_KEYS}
        if not all(type(doc.get(k)) is str for k in names) or set(doc) - known:
            raise SandboxError("the session file is not valid")
        if argv.CHARTER.fullmatch(doc["charter"]) is None:
            raise SandboxError("the session file is not valid")
        ids = tuple(i for i in doc["ids"].split(",") if i)
        if not all(submission.ID.fullmatch(i) for i in ids):
            raise SandboxError("the session file is not valid")
        context = findings.context_from_doc(
            {k: v for k, v in doc.items() if k in findings.CONTEXT_KEYS}
        )
        allowed = tuple(doc["allowed"].split(","))
        return cls(doc["charter"], Path(doc["findings_root"]), ids, allowed, context)
