"""A real pass folder (`passes init`) with real sessions, for the sheet, coverage and check tests.

Nothing here is a stand-in for the code under test: the pass is made by `passes.init`, a session is
a real session folder with the launcher's `session.toml`, and a candidate goes through the real
host candidate step. The refusal set holds `1` and `0` on purpose (plan 8, AT-29): a corpus holds
small scalars, so every closed or typed field must skip the refusal-set lookup.
"""

from __future__ import annotations

from pathlib import Path

from scripts.qa import derived_ids, findings, io, passes, results, session_record
from scripts.qa.corpus import generate
from scripts.qa.sandbox import candidates
from scripts.qa.sandbox.session import Paths, Session, SessionConfig
from scripts.qa.sweep import RefusalSet
from tests.unit.qa.test_passes import ITEM, MANIFEST, SEED, SPEC_TEXT

PASS = "pass-1"
TOKEN = "tok-sheet-test"
NEEDLE = "qamark0042"
L1 = "l1-lib"
L2 = "l2-docs"
PAGE = "docs/cli-reference.md"
LIB = ("LIB-01", "LIB-02", "LIB-03", "LIB-04")


def toml_text(entries: dict[str, str | tuple[str, str]], **top: object) -> bytes:
    """A candidate sheet: `entries` maps a key to a state, or to a (state, finding id) pair."""
    lines = [f"schema_version = {top.pop('schema_version', 1)}"]
    lines += [f'{k} = "{v}"' for k, v in top.items()]
    lines.append("[results]")
    for key, entry in entries.items():
        state, link = (entry, "") if isinstance(entry, str) else entry
        body = f'state = "{state}"' + (f', finding_id = "{link}"' if link else "")
        lines.append(f'"{key}" = {{ {body} }}')
    return ("\n".join(lines) + "\n").encode()


def bug_candidate(ident: str, **over: object) -> bytes:
    rec = {
        "id": ident, "kind": "bug", "command": "decoy run shop", "config": "values removed",
        "expected": f"{PAGE}:1", "actual": "the command reported an internal error", "exit": 1,
        "signature": "internal-error", "coordinate": "c12",
    } | over  # fmt: skip
    return findings._render(rec)


class Sess:
    """One session of one tester, the way the launcher makes it."""

    def __init__(self, world: World, tester: str, n: int = 4) -> None:
        self.world, self.tester = world, tester
        paths = Paths(world.run, PASS, tester)
        paths.prepare()
        session_record.open_store(world.findings_root, paths.pass_dir, create=session_record.RUN)
        self.session = Session.create(paths)
        taken = len(list(paths.issued.iterdir()))
        self.ids = [derived_ids.issued_id(tester, f"{taken + i:012x}") for i in range(n)]
        for ident in self.ids:
            io.publish_private_once(paths.issued / ident, b"")
        saved = world.saved.testers[tester]
        context = findings.read_context((world.folder / "contexts" / f"{tester}.toml").read_text())
        self.config = SessionConfig.for_launch(
            str(saved["brief"]), world.findings_root, tuple(self.ids), context
        )
        io.publish_private_once(self.session.config, self.config.dumps())
        io.make_private_dir(self.session.inbox)
        self.pub = candidates.Publisher.load(self.session, TOKEN)

    def publish(self, files: dict[str, bytes]) -> candidates.Counts:
        return candidates.publish(self.pub, files)

    def sheet(self, ident: str, entries: dict[str, str | tuple[str, str]]) -> dict[str, bytes]:
        return {f"{ident}.results.toml": toml_text(entries)}

    def bug(self, ident: str) -> dict[str, bytes]:
        return {f"{ident}.toml": bug_candidate(ident), f"{ident}.repro.sh": b"decoy run shop\n"}

    @property
    def folder(self) -> Path:
        return self.world.findings_root / PASS


class World:
    def __init__(self, tmp: Path) -> None:
        tmp.mkdir(parents=True, exist_ok=True)
        self.run = tmp / "runs"
        self.run.mkdir(mode=0o700)
        corpus = tmp / "corpus"
        generate.generate_item(MANIFEST[ITEM], corpus, SEED)
        docs = tmp / "docs-src"
        docs.mkdir()
        (docs / "cli-reference.md").write_text("".join(f"line {n}\n" for n in range(1, 201)))
        self.folder = passes.init(passes.load_spec(SPEC_TEXT), self.run, corpus, docs)
        self.saved = passes.read_saved(self.folder)
        self.findings_root = tmp / "findings"
        # `1` and `0` are corpus-small scalars: a closed field must not be matched against them.
        refusal = RefusalSet.build([1, 0, "Zelda Quinn"])
        (self.folder / "refusal.json").write_text(refusal.dumps())
        self.refusal = refusal

    def session(self, tester: str = L1, n: int = 4) -> Sess:
        return Sess(self, tester, n)

    def scope_of(self, ident: str) -> results.Scope:
        return session_record.stored_sheet_scope(self.folder, self.findings_root, ident)
