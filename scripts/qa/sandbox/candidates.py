"""The host candidate step: an exported inbox in, published findings and events out (plan 10a.2
step 4, AT-10).

Everything a tester wrote is an untrusted candidate. This module groups it with `submission.py`
and sends each id to the one host choke point, `findings.write` (`write_workflow` for a
`workflow-candidate`, `results.write` for a `check-results` sheet), with the scan inputs `findings.ScanInputs` loads: the host-only needles, the
refusal set and the subscription token. A refused candidate becomes a `candidate-refused` event and
its bytes stay in the session's node-local `refused/` folder until the pass record is published.

Findings are committed first, then workflows and sheets, so a sheet that links a finding of the
same session resolves whatever the order of the ids. There is no replay: an id that already exists is a refusal, whoever wrote it. Which submission types
a tester may send comes from the session file, which is built from the trusted persona.

Messages are fixed and name no file.
"""

from __future__ import annotations

import hashlib
import os
import secrets
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path

from scripts.qa import derived_ids, findings, io, results, session_record, submission, textio
from scripts.qa.sandbox import SandboxError
from scripts.qa.sandbox.result import SessionResult
from scripts.qa.sandbox.session import Paths, Session, SessionConfig

MAX_FILE = max(limit for kind in submission.TYPES.values() for limit in kind.limits.values())


LINUX_TARGET = "linux-x86_64"  # the tester image and the bundle it runs are this target only


def checked_context(paths: Paths, source: Path) -> findings.HarnessContext:
    """The launcher's context file, read and checked before any folder is made for the tester.

    Every structural value goes through the one registry `findings.write` uses, so a value that
    would refuse each finding later refuses the session now. The platform must be the Linux target
    the sandbox runs, or the findings would carry another platform's label.
    """
    context = findings.read_context(source.read_text(encoding="utf-8"))
    if context.tester != paths.tester:
        raise SandboxError("the context file names another tester")
    problem = findings.context_problem(context)  # names a field, never a value
    if problem is not None:
        raise SandboxError(problem)
    if context.platform != LINUX_TARGET:
        raise SandboxError("the context file names a platform the sandbox does not run")
    if not context.corpus_item:
        raise SandboxError("the context file names no corpus item")  # a launch always has one
    return context


def checked_corpus(
    paths: Paths, context: findings.HarnessContext, corpus: Sequence[Path]
) -> tuple[Path, ...]:
    """The one corpus mount a launch may use: the pass's own copy of this tester's item.

    The copy is the folder `init` made and hashed, and the item is the one the context names, so a
    tester never sees another item, the folder that holds them all, or the live source folder."""
    want = paths.corpus_copy(context.corpus_item) if context.corpus_item else None
    if want is None or len(corpus) != 1 or Path(corpus[0]).resolve() != want.resolve():
        raise SandboxError("the corpus mount is not the pass copy of the tester's item")
    if not want.is_dir():
        raise SandboxError("the pass has no copy of the tester's corpus item")
    return (want,)


def allocate_ids(
    paths: Paths,
    count: int,
    *,
    token: Callable[[], str] = lambda: secrets.token_hex(derived_ids.ISSUED_HEX_BYTES),
) -> list[str]:
    """Issue `count` ids for one tester. An id is `<tester>-<random hex>`, reserved once.

    It holds nothing derived from data, and starts with the tester name so two testers cannot
    collide (`findings.write` requires that prefix). The reservation is pass-wide, so a later
    session of the same tester gets disjoint ids. A reserved name is skipped.
    """
    ids: list[str] = []
    while len(ids) < count:
        ident = derived_ids.issued_id(paths.tester, token())
        try:
            io.publish_private_once(paths.issued / ident, b"")
        except FileExistsError:
            continue
        ids.append(ident)
    return ids


@dataclass(frozen=True)
class Counts:
    published: int
    refused: int
    ids: tuple[str, ...] = field(default=(), compare=False)  # names only; the counts compare


@dataclass(frozen=True)
class Publisher:
    """What `publish` needs besides the files: the session's trusted config and the scan inputs."""

    session: Session
    config: SessionConfig
    scan: findings.ScanInputs

    @classmethod
    def load(cls, session: Session, token: str) -> Publisher:
        config = SessionConfig.loads(session.config.read_text(encoding="utf-8"))
        return cls(session, config, findings.ScanInputs.load(session.paths.pass_dir, token))

    @property
    def paths(self) -> Paths:
        return self.session.paths

    @property
    def findings_root(self) -> Path:
        return self.config.findings_root

    @property
    def issued(self) -> frozenset[str]:
        """This session's ids only, so a file for another session's id is a stray."""
        return frozenset(self.config.ids)


def record_event(pub: Publisher, event: str, step: str, count: int = 1) -> None:
    """One harness event, create-once. A taken id means an earlier session: the next free one."""
    paths = pub.paths
    n = 1
    while True:
        try:
            findings.write_event(
                pub.findings_root, paths.pass_id, derived_ids.event_id(paths.tester, event, n),
                event, paths.tester, step, count,
            )  # fmt: skip
        except FileExistsError:
            n += 1
            continue
        return


def read_inbox(inbox: Path) -> tuple[dict[str, bytes], int]:
    """The regular files of the inbox by name, and how many entries were not acceptable files.

    A listing error or a read fault stops the step and the inbox is kept: nothing is deleted on a
    doubt. Only a structural refusal (a link, a folder, an oversize file) is counted as skipped.
    """
    files: dict[str, bytes] = {}
    skipped = 0
    try:
        entries = sorted(os.scandir(inbox), key=lambda e: e.name)
    except OSError:
        raise SandboxError("the inbox cannot be listed") from None
    for entry in entries:
        try:
            files[entry.name] = textio.read_inbox_file(Path(entry.path), MAX_FILE)
        except textio.Refused:
            skipped += 1
        except OSError:
            raise SandboxError("an inbox file could not be read") from None
    return files, skipped


def remove_tree(path: Path) -> None:
    """Delete a folder of files and links; a link is removed, never followed."""
    for root, dirs, names in os.walk(path, topdown=False, followlinks=False):
        for name in names:
            os.unlink(os.path.join(root, name))
        for name in dirs:
            full = os.path.join(root, name)
            os.unlink(full) if os.path.islink(full) else os.rmdir(full)
    os.rmdir(path)


def _publish_finding(pub: Publisher, ident: str, blobs: Mapping[str, bytes]) -> None:
    text = blobs[f"{ident}{submission.RECORD_SUFFIX}"].decode("utf-8")
    candidate = findings.read_candidate(text)
    repro = blobs.get(f"{ident}{submission.REPRO_SUFFIX}")
    findings.write(
        pub.findings_root, pub.paths.pass_id, candidate, pub.scan.needles, pub.scan.refusal,
        context=pub.config.context, artifacts={findings.REPRO: repro} if repro is not None else {},
        expected_id=ident, docs=pub.paths.pass_dir / findings.DOCS_SNAPSHOT,
    )  # fmt: skip


def _publish_workflow(pub: Publisher, ident: str, blobs: Mapping[str, bytes]) -> None:
    paths = pub.paths
    findings.write_workflow(
        paths.run_root, paths.pass_id, ident, paths.tester,
        blobs[f"{ident}{submission.WORKFLOW_SUFFIX}"], pub.scan.needles, pub.scan.refusal,
    )  # fmt: skip


def sheet_scope(pub: Publisher, ident: str) -> results.Scope:
    """The trusted scope of a sheet taken in by this session: its owner is this very session."""
    owner, name = session_record.owner_of(pub.paths.pass_dir, ident)
    if name != pub.session.name or owner != pub.config:
        raise SandboxError("a sheet belongs to another session")
    return session_record.scope_for(owner, pub.paths.pass_dir, ident)


def _publish_sheet(pub: Publisher, ident: str, blobs: Mapping[str, bytes]) -> None:
    results.write(
        pub.findings_root, pub.paths.pass_id, blobs[f"{ident}{submission.RESULTS_SUFFIX}"],
        sheet_scope(pub, ident), pub.scan.needles,
    )  # fmt: skip


def _keep_refused(session: Session, blobs: Mapping[str, bytes]) -> None:
    """Keep refused bytes node-local for the pass record's owner; deleted when it is published.

    The stored name is a hash of the tester's file name and bytes, never the name itself, so a
    tester cannot choose a name that is already taken. The same bytes again are the same file.
    """
    io.make_private_dir(session.refused)
    for name, blob in blobs.items():
        key = hashlib.sha256(name.encode("utf-8", "replace") + b"\0" + blob).hexdigest()
        io.publish_or_same(session.refused / f"{key}.refused", blob)


ORDER = (submission.FINDING, submission.WORKFLOW_CANDIDATE, submission.CHECK_RESULTS)
_PUBLISHERS = {
    submission.FINDING: _publish_finding,
    submission.WORKFLOW_CANDIDATE: _publish_workflow,
    submission.CHECK_RESULTS: _publish_sheet,
}


def publish(pub: Publisher, files: Mapping[str, bytes], skipped: int = 0) -> Counts:
    """Publish every acceptable id; refuse the rest with one event each.

    `skipped` counts entries the reader could not take as files (a link, a folder, an oversize
    file); each is a refusal too. Returns the counts, and the ids of the accepted findings only: a
    sheet or a workflow counts as published but names no finding.
    """
    groups: dict[str, dict[str, bytes]] = {}
    loose: list[Mapping[str, bytes]] = []
    for name, blob in files.items():
        parts = submission.split_name(name)
        if parts is None or parts[0] not in pub.issued:
            loose.append({name: blob})
        else:
            groups.setdefault(parts[0], {})[name] = blob
    refused = skipped
    # Check each group once by type and by the saved permissions, then commit findings before
    # workflows and sheets: a sheet's links resolve against the findings already stored.
    ready: list[tuple[int, str, str, dict[str, bytes]]] = []
    for ident, blobs in sorted(groups.items()):
        try:
            kind = submission.check_files(ident, {n: len(b) for n, b in blobs.items()})
            if kind.name not in pub.config.allowed:
                raise findings.Refused("this tester may not send this submission type")
            ready.append((ORDER.index(kind.name), kind.name, ident, blobs))
        except (ValueError, OSError):
            refused += 1
            _keep_refused(pub.session, blobs)
    done: list[str] = []
    accepted: list[str] = []
    for _, kind_name, ident, blobs in sorted(ready, key=lambda r: r[:3:2]):
        try:
            _PUBLISHERS[kind_name](pub, ident, blobs)
            done.append(ident)
            if kind_name == submission.FINDING:
                accepted.append(ident)
        # A reader, size, type or id error is a refusal, and so is an id that already exists or a
        # store error for this one id, or a sheet that is not this session's own. The bytes stay in
        # `refused/`, and one candidate failing never stops the intake of the others.
        except (ValueError, OSError, SandboxError):
            refused += 1
            _keep_refused(pub.session, blobs)
    for stray in loose:
        refused += 1
        _keep_refused(pub.session, stray)
    for _ in range(refused):
        record_event(pub, "candidate-refused", "publish")
    return Counts(len(done), refused, tuple(accepted))


def handback(tester: str, session: str, issued: int, result: SessionResult) -> str:
    """One line for the coordinator: counts, the delay of a pause and ids. Names only, no record."""
    return (
        f"tester={tester} findings={len(result.ids)} issued={issued} refused={result.refused} "
        f"exit={result.state} session={session} retry_after={result.retry_after_seconds} "
        f"ids={','.join(result.ids)}"
    )
