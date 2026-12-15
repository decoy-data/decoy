"""The saved record of one tester session, and who owns a stored sheet or record (QA-BETA S3b).

`session.toml` is shared data: the launcher writes it before the agent starts, the host candidate
step reads it, and `findings check` and `publish` read it again to prove that a stored results
sheet belongs to one session of one tester. This module holds that format and its readers, so
the sandbox package and the findings command line share one reader. It imports nothing from
`scripts/qa/sandbox/`; the sandbox imports it (and re-exports the names, so a caller of
`sandbox.session` sees no change).

It also pairs a findings pass folder with its run pass folder: one pairing text on both sides, one
`open_store` that every findings action goes through, and no read of an unmarked store, so one
pass's records are never read against another run's scan inputs or published from a second root.

Every refusal is a `SessionRecordError` with a fixed message that holds no value.
"""

from __future__ import annotations

import os
import re
import stat
import sys
from dataclasses import dataclass
from pathlib import Path

if sys.version_info >= (3, 11):
    import tomllib
else:
    import tomli as tomllib

from scripts.qa import checklist, findings, io, passes, results, submission, textio
from scripts.qa.matrix import cases
from scripts.qa.textio import Refused

CHARTER = re.compile(r"[a-z0-9][a-z0-9-]{1,63}")
_CHARTER_PERSONA = re.compile(r"p([1-9][0-9]?)-")
# Which submission types a tester may send. Only the CI persona hands in a workflow, and only the
# checklist and doc-walk charters hand in a results sheet.
WORKFLOW_PERSONA = "P3"
SHEET_CHARTERS = frozenset({"checklist-pass", "doc-walk", "matrix-runner"})
BINDING = ".run-pass-dir"  # in the findings pass folder: the run pass folder it belongs to
SESSION_FILE = "session.toml"


class SessionRecordError(Exception):
    """A session file, an owner or a binding is refused. The message is fixed and holds no value."""


def persona_of(charter: str) -> str:
    """The persona a charter file belongs to: `p3-ci-engineer` is `P3`, a checklist has none."""
    found = _CHARTER_PERSONA.match(charter)
    return f"P{found.group(1)}" if found else ""


def allowed_types(charter: str, persona: str) -> tuple[str, ...]:
    """The submission types the trusted charter and persona may send: today's policy."""
    if persona == WORKFLOW_PERSONA:
        return (submission.FINDING, submission.WORKFLOW_CANDIDATE)
    if not persona and charter in SHEET_CHARTERS:
        return (submission.FINDING, submission.CHECK_RESULTS)
    return (submission.FINDING,)


@dataclass(frozen=True)
class SessionConfig:
    """The trusted inputs of one session, fixed before the agent starts.

    `allowed` is the saved permission list. A new session saves the whole policy. A session saved
    by an older launcher may hold a subset of today's policy (a checklist session saved before
    sheets existed holds `finding` only); that saved list stays the authority for the session.
    """

    charter: str
    findings_root: Path
    ids: tuple[str, ...]
    allowed: tuple[str, ...]
    context: findings.HarnessContext

    def __post_init__(self) -> None:
        if self.context.persona != persona_of(self.charter):
            raise SessionRecordError("the context persona does not match the brief")
        policy = allowed_types(self.charter, self.context.persona)
        if (
            not self.allowed
            or len(set(self.allowed)) != len(self.allowed)
            or not set(self.allowed) <= set(policy)
            or submission.FINDING not in self.allowed
        ):
            raise SessionRecordError("the allowed submission types do not match the persona")
        if not self.findings_root.is_absolute():
            raise SessionRecordError("the findings root is not an absolute path")

    @classmethod
    def for_launch(
        cls,
        charter: str,
        findings_root: Path,
        ids: tuple[str, ...],
        context: findings.HarnessContext,
    ) -> SessionConfig:
        """The config a launch writes: the allowed types come from the trusted charter and persona."""
        return cls(
            charter,
            Path(findings_root).resolve(),
            ids,
            allowed_types(charter, context.persona),
            context,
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
            raise SessionRecordError("the session file is not valid") from None
        names = ("charter", "findings_root", "ids", "allowed")
        known = {*names, *findings.CONTEXT_KEYS}
        if not all(type(doc.get(k)) is str for k in names) or set(doc) - known:
            raise SessionRecordError("the session file is not valid")
        if CHARTER.fullmatch(doc["charter"]) is None:
            raise SessionRecordError("the session file is not valid")
        ids = tuple(i for i in doc["ids"].split(",") if i)
        if not all(submission.ID.fullmatch(i) for i in ids):
            raise SessionRecordError("the session file is not valid")
        context = findings.context_from_doc(
            {k: v for k, v in doc.items() if k in findings.CONTEXT_KEYS}
        )
        allowed = tuple(doc["allowed"].split(","))
        return cls(doc["charter"], Path(doc["findings_root"]), ids, allowed, context)


# Who owns a stored file ----------------------------------------------------------------------


def _committed_finding(folder: Path, ident: str, config: SessionConfig) -> bool:
    """True for a finding of this session that is stored whole: a valid record whose id and
    trusted stamps match the session's context, and its repro artifact when the kind needs one."""
    record_file = folder / f"{ident}.toml"
    bad = None
    try:
        record = findings.read_record(record_file.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        record, bad = {}, True
    if bad or record.get("id") != ident:
        return False
    stamps = config.context.fields()
    # An older L1 record may lack `checklist_group` (the reading rule of `findings.read_record`).
    if any(
        record.get(name) != value
        for name, value in stamps.items()
        if name in record or name != "checklist_group"
    ):
        return False
    if "checklist_group" not in stamps and "checklist_group" in record:
        return False
    kind = findings.KINDS[str(record["kind"])]
    return kind.repro == "required" and (folder / f"{ident}.{findings.REPRO}").is_file()


def sheet_scope(
    config: SessionConfig,
    pass_dir: Path,
    ident: str,
    pages: tuple[str, ...],
    checks: tuple[str, ...],
) -> results.Scope:
    """What a sheet of this session may hold. The keys come from the saved assignment (`checks` for
    an L1 tester, `pages` for L2), the linkable ids from the session's committed bug findings."""
    context = config.context
    folder = config.findings_root / pass_dir.name
    linkable = frozenset(
        i for i in config.ids if i != ident and _committed_finding(folder, i, config)
    )
    return results.Scope(
        ident, context.tester, context.layer, context.group, context.checklist_group,
        frozenset(checks if context.layer == "L1" else pages), linkable,
    )  # fmt: skip


def read_session(session_file: Path) -> SessionConfig:
    try:
        return SessionConfig.loads(session_file.read_text(encoding="utf-8"))
    except OSError:
        raise SessionRecordError("a session file could not be read") from None


def owner_of(pass_dir: Path, ident: str) -> tuple[SessionConfig, str]:
    """The one saved session whose issued ids hold `ident`, and its folder name (`s<N>`).

    It reads every `<pass>/testers/<tester>/s<N>/session.toml` with the one session reader. A
    missing owner, two owners and a session folder that belongs to another tester are refused.
    """
    found: list[tuple[SessionConfig, str]] = []
    testers = Path(pass_dir) / "testers"
    for session_file in sorted(testers.glob(f"*/s*/{SESSION_FILE}")):
        config = read_session(session_file)
        if session_file.parent.parent.name != config.context.tester:
            raise SessionRecordError("a session folder does not belong to its tester")
        if ident in config.ids:
            found.append((config, session_file.parent.name))
    if len(found) != 1:
        raise SessionRecordError("a stored file has no unique saved owner")
    return found[0]


def check_owner_root(config: SessionConfig, findings_root: Path, pass_dir: Path) -> None:
    """The owner saved this findings folder, and no other, for this pass."""
    if (config.findings_root / pass_dir.name).resolve() != (
        Path(findings_root) / pass_dir.name
    ).resolve():
        raise SessionRecordError("a stored file belongs to another findings folder")


def stored_sheet_scope(pass_dir: Path, findings_root: Path, ident: str) -> results.Scope:
    """The scope of a stored sheet, from its unique saved owner (plan 4.2). The owner must allow
    sheets and must have saved this findings folder."""
    config, _ = owner_of(pass_dir, ident)
    check_owner_root(config, findings_root, pass_dir)
    if submission.CHECK_RESULTS not in config.allowed:
        raise SessionRecordError("the saved owner of this sheet may not send sheets")
    return scope_for(config, pass_dir, ident)


def scope_for(config: SessionConfig, pass_dir: Path, ident: str) -> results.Scope:
    """Keys from the tester's saved assignment, which must agree with the trusted context. A pass
    saved before assignments existed keys an L1 sheet on the context's checklist group."""
    context = config.context
    if submission.CHECK_RESULTS not in config.allowed:
        raise SessionRecordError("this session may not send sheets")
    if context.layer == "L4":  # the keys are the cells of the run list the runner pinned
        return sheet_scope(config, Path(pass_dir), ident, cases.pinned_cells(pass_dir), ())
    bad = None
    try:
        assignments = (
            passes.read_assignments(pass_dir) if (pass_dir / passes.SAVED).exists() else None
        )
    except Refused:
        assignments, bad = {}, "the saved assignments are not valid"
    if bad is not None:
        raise SessionRecordError(bad)
    if assignments is None:  # legacy pass
        if context.layer != "L1":
            raise SessionRecordError("a sheet needs the saved assignment of its tester")
        return sheet_scope(
            config, pass_dir, ident, (), checklist.checks_of(context.checklist_group)
        )
    saved = assignments.get(context.tester)
    if (
        saved is None
        or (saved.get("layer"), saved.get("group")) != (context.layer, context.group)
        or saved.get("checklist_group", "") != context.checklist_group
    ):
        raise SessionRecordError("the saved assignment does not match the session")
    checks = tuple(str(c) for c in saved.get("checks", ()))  # type: ignore[attr-defined]
    pages = tuple(str(p) for p in saved.get("pages", ()))  # type: ignore[attr-defined]
    return sheet_scope(config, Path(pass_dir), ident, pages, checks)


# The pairing of a findings pass folder with its run pass folder ------------------------------
# One text, stored as the same bytes on both sides, says which two folders belong together and
# whether a launcher (`run`) or the standalone writer (`standalone`) made the pair. One function
# opens a store, and every action gets its store from it and from nowhere else. No unmarked
# store is read, and a folder that holds any file is never paired.

RUN, STANDALONE = "run", "standalone"
PAIRED = ".findings-folder"  # in the run pass folder: the findings pass folder it is paired with


@dataclass(frozen=True)
class Store:
    root: Path  # the findings root as given
    pass_dir: Path  # the resolved run pass folder
    kind: str

    @property
    def pass_id(self) -> str:
        return self.pass_dir.name

    @property
    def folder(self) -> Path:
        return self.root / self.pass_id


def _pairing(kind: str, pass_dir: Path, folder: Path) -> bytes:
    return f"qa-pairing 1\n{kind}\n{pass_dir}\n{folder}\n".encode()


def _read_marker(path: Path) -> bytes | None:
    """The marker's bytes, None when it is not there, and a refusal for any other read error or
    for anything that is not a regular file (a FIFO opens at once and is refused, never read)."""
    bad = False
    try:
        fd = io.open_read_nofollow(path)
        try:
            if not stat.S_ISREG(os.fstat(fd).st_mode):
                bad = True
            else:
                chunks = []
                while chunk := os.read(fd, 65536):
                    chunks.append(chunk)
                return b"".join(chunks)
        finally:
            os.close(fd)
    except (FileNotFoundError, NotADirectoryError):
        return None
    except OSError:
        bad = True
    if bad:
        raise SessionRecordError("the pairing could not be read")
    return None


def open_store(findings_root: Path, pass_dir: Path, *, create: str | None = None) -> Store:
    """The one way to a findings store. Every check runs before any write.

    1. A pairing is committed only when BOTH markers exist, are equal and name exactly this run
       folder and this findings folder. Any other state is not a pairing, and a read refuses it.
    2. `create` only ever adds. It writes the store marker, then the run marker last, under a claim
       on the run side. It never removes or replaces a marker, so a failed attempt cannot hurt a
       retry and a marker that names another folder is always refused.
    3. A read error other than "not there" refuses: an unreadable marker is never taken for none.
    A missing or empty findings folder is paired; a folder that holds any other file is refused
    (a leftover staging name of our own marker excepted). There is no adoption."""
    pass_dir = Path(pass_dir).resolve()
    if not pass_dir.is_dir():
        raise SessionRecordError("there is no run folder for this pass")
    folder = (Path(findings_root) / pass_dir.name).resolve()
    wanted = {k: _pairing(k, pass_dir, folder) for k in (RUN, STANDALONE)}

    def paired() -> tuple[Store | None, bytes | None, bytes | None]:
        store_side, run_side = _read_marker(folder / BINDING), _read_marker(pass_dir / PAIRED)
        kind = next((k for k, text in wanted.items() if text == store_side), None)
        if kind is not None and store_side == run_side and create in (None, kind):
            return Store(Path(findings_root), pass_dir, str(kind)), store_side, run_side
        return None, store_side, run_side

    store, store_side, run_side = paired()
    if store is not None:
        return store
    if create is None:
        raise SessionRecordError(
            "the findings folder and the run folder are not paired with each other"
            if folder.is_dir()
            else "there is no findings store for this pass"
        )
    with io.exclusive_claim(pass_dir / PAIRED):  # one creator at a time for this run
        store, store_side, run_side = paired()  # a peer may have finished while we waited
        if store is not None:
            return store
        return _create(
            findings_root, pass_dir, folder, wanted[create], create, store_side, run_side
        )


def _create(
    findings_root: Path,
    pass_dir: Path,
    folder: Path,
    text: bytes,
    kind: str,
    store_side: bytes | None,
    run_side: bytes | None,
) -> Store:
    """The create step of `open_store`, under its claim. It only adds markers."""
    if store_side not in (None, text):
        raise SessionRecordError("this findings folder belongs to another run folder or kind")
    if run_side not in (None, text):
        raise SessionRecordError("this run folder is paired with another findings folder")
    bad = None
    try:
        try:
            names = os.listdir(folder)
        except FileNotFoundError:
            names = []
        left = [
            n
            for n in names
            if not (n == BINDING and store_side == text) and not io.is_staging_name(n, BINDING)
        ]
        if left:
            bad = "a findings folder that holds files cannot be paired"
        else:
            io.publish_or_same(folder / BINDING, text)  # the store side first, the run side last
            io.publish_or_same(pass_dir / PAIRED, text)
    except io.AlreadyPublished:
        bad = "the pairing was changed while it was being made"
    except OSError:
        bad = "the pairing cannot be made there"
    if bad is not None:
        raise SessionRecordError(bad)
    return Store(Path(findings_root), pass_dir, kind)
