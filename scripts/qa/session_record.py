"""The saved record of one tester session, and who owns a stored sheet or record (QA-BETA S3b).

`session.toml` is shared data: the launcher writes it before the agent starts, the host candidate
step reads it, and `findings check` and `publish` read it again to prove that a stored results
sheet belongs to one session of one tester. This module holds that format and its readers, so
the sandbox package and the findings command line share one reader. It imports nothing from
`scripts/qa/sandbox/`; the sandbox imports it (and re-exports the names, so a caller of
`sandbox.session` sees no change).

It also binds a findings pass folder to its run pass folder. The launcher makes the binding when
it first pairs the two roots, and every findings read command checks it first, so one pass's
records cannot be read against another run's scan inputs.

Every refusal is a `SessionRecordError` with a fixed message that holds no value.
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

from scripts.qa import checklist, findings, io, passes, results, submission, textio
from scripts.qa.textio import Refused

CHARTER = re.compile(r"[a-z0-9][a-z0-9-]{1,63}")
_CHARTER_PERSONA = re.compile(r"p([1-9][0-9]?)-")
# Which submission types a tester may send. Only the CI persona hands in a workflow, and only the
# checklist and doc-walk charters hand in a results sheet.
WORKFLOW_PERSONA = "P3"
SHEET_CHARTERS = frozenset({"checklist-pass", "doc-walk"})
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


# The binding of a findings pass folder to its run pass folder ---------------------------------
# A findings store is either bound to one run (the launcher made it) or explicitly standalone
# (`findings write` made it, with no session behind it). The marker file says which, and names the
# run pass folder whose scan inputs the store's records were written against. No other inference
# is made: a store with no marker is a legacy one and is read only against positive ownership.

RUN, STANDALONE = "run", "standalone"


def _binding_file(findings_root: Path, pass_id: str) -> Path:
    return Path(findings_root) / pass_id / BINDING


def _stored_names(folder: Path) -> list[str]:
    """The record and sheet files of a findings pass folder: the files `owner_of` must find."""
    names = [p.name for p in folder.glob("*.toml")] if folder.is_dir() else []
    names += [p.name for p in sorted((folder / results.FOLDER).glob("*.toml"))]
    owned = (submission.RECORD_SUFFIX, submission.RESULTS_SUFFIX)  # a verdict has a dot in its stem
    return [n for n in names if (parts := submission.split_name(n)) and parts[1] in owned]


def verify_unbound(findings_root: Path, pass_dir: Path) -> None:
    """A store with no marker is read only when it holds records and every record and sheet has one
    saved owner in this run folder, and that owner saved this findings folder."""
    names = _stored_names(Path(findings_root) / Path(pass_dir).name)
    if not names:
        raise SessionRecordError("there is no findings store for this pass")
    for name in names:
        parts = submission.split_name(name)
        assert parts is not None
        config, _ = owner_of(pass_dir, parts[0])
        check_owner_root(config, findings_root, Path(pass_dir))


def _marker(kind: str, pass_dir: Path) -> bytes:
    return f"{kind} {pass_dir}".encode()


def bind(findings_root: Path, pass_dir: Path, *, standalone: bool = False) -> None:
    """Make the marker, once, before a record is stored. The launcher binds a run; the standalone
    writer marks a store it starts. The same pairing again is fine and any other is refused. A
    populated store with no marker is adopted by a run only when every file in it has its saved
    owner; a standalone writer never adopts one."""
    pass_dir = Path(pass_dir).resolve()
    target = _binding_file(Path(findings_root), pass_dir.name)
    if not target.exists():
        folder = target.parent
        if standalone and _stored_names(folder):
            raise SessionRecordError("a store with records and no marker cannot start standalone")
        if not standalone and _stored_names(folder):
            verify_unbound(findings_root, pass_dir)
    bad = None
    try:
        io.publish_or_same(target, _marker(STANDALONE if standalone else RUN, pass_dir))
    except io.AlreadyPublished:
        bad = "the findings folder is bound to another run folder or kind"
    if bad is not None:
        raise SessionRecordError(bad)


def require_binding(findings_root: Path, pass_dir: Path) -> None:
    """The read boundary, before any scan input loads. The store must exist and either carry a
    marker that names this resolved `--pass-dir`, or be a legacy store with positive ownership.
    Nothing is created."""
    pass_dir = Path(pass_dir).resolve()
    target = _binding_file(Path(findings_root), pass_dir.name)
    if not target.parent.is_dir():
        raise SessionRecordError("there is no findings store for this pass")
    try:
        saved = target.read_bytes() if target.exists() else None
    except OSError:
        raise SessionRecordError("the findings binding could not be read") from None
    if saved is None:
        verify_unbound(findings_root, pass_dir)
    elif saved not in (_marker(RUN, pass_dir), _marker(STANDALONE, pass_dir)):
        raise SessionRecordError("the findings folder is bound to another run folder")
