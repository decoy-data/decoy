"""The host candidate step: an exported inbox in, published findings and events out (plan 10a.2
step 3, 10a.3 step 8, AT-10).

Everything a tester wrote is an untrusted candidate. This module groups it with `submission.py`
and sends each id to the one host choke point, `findings.write` (or `write_workflow` for a
`workflow-candidate`), with the host-only needles, the refusal set and the subscription token as an
in-memory needle. A refused candidate becomes a `candidate-refused` event and is kept in the
node-local `refused/` folder until the pass record is published. Both lifecycles call `publish`, so
the rule has one copy.

Node-local layout, under `run_root` (`~/decoy-qa-runs`):

    <pass>/needles.txt, refusal.json, issued/<id>   host-only, never mounted into a sandbox
    <pass>/<tester>/inbox/                          the only writable host path of a sandbox
    <pass>/<tester>/context.toml, capture-<n>.log, inbox.tar, refused/, ro/ (macOS share)

Messages are fixed and name no file.
"""

from __future__ import annotations

import contextlib
import hashlib
import os
import re
import secrets
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from scripts.qa import findings, io, submission, textio
from scripts.qa.sandbox import SandboxError, argv
from scripts.qa.sweep import RefusalSet, read_needles

LOCK_KEY = "tester"  # `io.exclusive_claim` key inside the tester folder
TRY_PREFIX = "recovery-try-"
BLOCKED = "recovery-blocked"  # marker file: automatic recovery skips this tester folder
MAX_TRIES = 3
# What one tester folder's recovery may raise. It marks the folder and the launch goes on.
RECOVERY_FAILURES = (SandboxError, OSError, ValueError)
SAFE_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}")
MAX_FILE = max(limit for kind in submission.TYPES.values() for limit in kind.limits.values())


@dataclass(frozen=True)
class Paths:
    """Where one tester's files live on the node. The ids are checked once, here."""

    run_root: Path
    findings_root: Path
    pass_id: str
    tester: str

    def __post_init__(self) -> None:
        argv.check_ids(self.pass_id, self.tester)

    @property
    def pass_dir(self) -> Path:
        return self.run_root / self.pass_id

    @property
    def tester_dir(self) -> Path:
        return self.pass_dir / self.tester

    @property
    def inbox(self) -> Path:
        return self.tester_dir / "inbox"

    @property
    def refused(self) -> Path:
        return self.tester_dir / "refused"

    @property
    def context(self) -> Path:
        return self.tester_dir / "context.toml"

    @property
    def tar(self) -> Path:
        return self.tester_dir / "inbox.tar"

    @property
    def issued(self) -> Path:
        return self.pass_dir / "issued"

    def capture(self, attempt: int) -> Path:
        return self.tester_dir / f"capture-{attempt}.log"

    @property
    def share(self) -> Path:
        """The macOS read-only share: one per tester, so a guest sees no sibling's files."""
        return self.tester_dir / "ro"

    def prepare(self, *, inbox: bool = True) -> None:
        """Make the tester's folders, each private. `run_root` exists; a sibling's pass may too.

        A Linux tester has a host inbox. A Tart tester has none: its inbox is exported as a tar.
        """
        folders = [self.pass_dir, self.issued, self.tester_dir] + ([self.inbox] if inbox else [])
        for folder in folders:
            io.make_private_dir(folder)


@dataclass(frozen=True)
class Counts:
    published: int
    refused: int


def checked_context(paths: Paths, source: Path) -> bytes:
    """The launcher's context file, read and checked before any folder is made for the tester."""
    text = source.read_text(encoding="utf-8")
    if findings.read_context(text).tester != paths.tester:
        raise SandboxError("the context file names another tester")
    return text.encode("utf-8")


def allocate_ids(
    paths: Paths,
    count: int,
    *,
    token: Callable[[], str] = lambda: secrets.token_hex(6),
) -> list[str]:
    """Issue `count` ids for one tester. An id is `<tester>-<random hex>`, reserved once.

    It holds nothing derived from data, and starts with the tester name so two testers cannot
    collide (`findings.write` requires that prefix). A reserved name is skipped.
    """
    ids: list[str] = []
    while len(ids) < count:
        ident = f"{paths.tester}-{token()}"
        try:
            io.publish_private_once(paths.issued / ident, b"")
        except FileExistsError:
            continue
        ids.append(ident)
    return ids


@dataclass(frozen=True)
class Publisher:
    """What `publish` needs besides the files: the pass's host-only inputs and the token."""

    paths: Paths
    context: findings.HarnessContext
    needles: tuple[bytes, ...]
    refusal: RefusalSet
    issued: frozenset[str]

    @classmethod
    def load(cls, paths: Paths, token: str) -> Publisher:
        needles = read_needles((paths.pass_dir / "needles.txt").read_text(encoding="utf-8"))
        refusal = RefusalSet.loads((paths.pass_dir / "refusal.json").read_text(encoding="utf-8"))
        context = findings.read_context(paths.context.read_text(encoding="utf-8"))
        issued = frozenset(n for n in os.listdir(paths.issued) if n.startswith(f"{paths.tester}-"))
        return cls(paths, context, findings.with_token(needles, token), refusal, issued)


def record_event(paths: Paths, event: str, step: str, count: int = 1) -> None:
    """One harness event, create-once. A taken id means a rerun: the next free one is used."""
    n = 1
    while True:
        try:
            findings.write_event(
                paths.findings_root, paths.pass_id, f"{paths.tester}-{event}-{n}",
                event, paths.tester, step, count,
            )  # fmt: skip
        except FileExistsError:
            n += 1
            continue
        return


def read_inbox(inbox: Path) -> tuple[dict[str, bytes], int]:
    """The regular files of the inbox by name, and how many entries were not acceptable files.

    A listing error stops the step and the inbox is kept: nothing is deleted on a doubt.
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
        except (OSError, textio.Refused):
            skipped += 1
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


def _same_record(pub: Publisher, ident: str, candidate: Mapping[str, object]) -> bool:
    """A rerun finds its own record already published: equal fields complete, others refuse."""
    # The path of the id the record is stored under, which `findings.write` took from the record.
    target = pub.paths.findings_root / pub.paths.pass_id / f"{candidate['id']}.toml"
    existing = findings.read_record(target.read_text(encoding="utf-8"))
    return all(existing.get(k) == v for k, v in candidate.items())


def _publish_finding(pub: Publisher, ident: str, blobs: Mapping[str, bytes]) -> None:
    text = blobs[f"{ident}{submission.RECORD_SUFFIX}"].decode("utf-8")
    candidate = findings.read_candidate(text)
    repro = blobs.get(f"{ident}{submission.REPRO_SUFFIX}")
    try:
        findings.write(
            pub.paths.findings_root, pub.paths.pass_id, candidate, pub.needles, pub.refusal,
            context=pub.context, artifacts={findings.REPRO: repro} if repro is not None else {},
            expected_id=ident,
        )  # fmt: skip
    except io.AlreadyPublished:
        if not _same_record(pub, ident, candidate):
            raise findings.Refused("an id was already published with other content") from None


def _publish_workflow(pub: Publisher, ident: str, blobs: Mapping[str, bytes]) -> None:
    name = f"{ident}{submission.WORKFLOW_SUFFIX}"
    paths = pub.paths
    try:
        findings.write_workflow(
            paths.run_root, paths.pass_id, ident, paths.tester, blobs[name],
            pub.needles, pub.refusal,
        )  # fmt: skip
    except FileExistsError:
        stored = paths.pass_dir / "workflows" / name
        if stored.read_bytes() != blobs[name]:
            raise findings.Refused("an id was already published with other content") from None


def _keep_refused(paths: Paths, blobs: Mapping[str, bytes]) -> None:
    """Keep refused bytes node-local for the pass record's owner; deleted when it is published.

    The stored name is a hash of the tester's file name and bytes, never the name itself, so a
    tester cannot choose a name that is already taken (an earlier attempt's file, or a refused id
    that is reissued with new content). The same bytes again are the same file.
    """
    io.make_private_dir(paths.refused)
    for name, blob in blobs.items():
        key = hashlib.sha256(name.encode("utf-8", "replace") + b"\0" + blob).hexdigest()
        io.publish_or_same(paths.refused / f"{key}.refused", blob)


def publish(pub: Publisher, files: Mapping[str, bytes], skipped: int = 0) -> Counts:
    """Publish every acceptable id; refuse the rest with one event each.

    `skipped` counts entries the reader could not take as files (a link, a folder, an oversize
    file); each is a refusal too. Returns the counts only.
    """
    paths = pub.paths
    groups: dict[str, dict[str, bytes]] = {}
    loose: list[Mapping[str, bytes]] = []
    for name, blob in files.items():
        parts = submission.split_name(name)
        if parts is None or parts[0] not in pub.issued:
            loose.append({name: blob})
        else:
            groups.setdefault(parts[0], {})[name] = blob
    published = 0
    refused = skipped
    for ident, blobs in sorted(groups.items()):
        try:
            kind = submission.check_files(ident, {n: len(b) for n, b in blobs.items()})
            if kind.name == submission.FINDING:
                _publish_finding(pub, ident, blobs)
            else:
                _publish_workflow(pub, ident, blobs)
            published += 1
        # A reader, size or id error is a refusal, and so is an id that is already published with
        # other content or a store error for this one id. The bytes stay in `refused/`, and one
        # candidate failing never stops the intake of the others.
        except (ValueError, OSError):
            refused += 1
            _keep_refused(paths, blobs)
    for stray in loose:
        refused += 1
        _keep_refused(paths, stray)
    for _ in range(refused):
        record_event(paths, "candidate-refused", "publish")
    return Counts(published, refused)


def block(paths: Paths) -> None:
    """Mark a tester folder `recovery-blocked`: an event and a marker, both best effort.

    Automatic recovery skips a marked folder, so one bad folder never stops a launch. Marking
    must not raise, or the failure it records would escape instead.
    """
    with contextlib.suppress(OSError, ValueError):
        io.publish_private_once(paths.tester_dir / BLOCKED, b"")
    with contextlib.suppress(OSError, ValueError):
        record_event(paths, "recovery-blocked", "recovery")


def recover_folder(paths: Paths, attempt: Callable[[], bool]) -> bool:
    """One recovery try for one tester folder: its lock, a try marker, then `attempt()`.

    True when `attempt` recovered the folder. A false result or any failure in `attempt` keeps
    what was left and counts one try, and the third failed try blocks the folder (`block`). A
    folder whose launcher is alive (lock held) is skipped. This never raises for a folder's own
    state, so a bad folder cannot abort the launch that runs recovery first.
    """
    try:
        with io.exclusive_claim(paths.tester_dir / LOCK_KEY, wait=False):
            tries = sum(1 for n in os.listdir(paths.tester_dir) if n.startswith(TRY_PREFIX)) + 1
            io.publish_private_once(paths.tester_dir / f"{TRY_PREFIX}{tries}", b"")
            try:
                done = attempt()
            except RECOVERY_FAILURES:
                done = False
            if not done and tries >= MAX_TRIES:
                block(paths)
            return done
    except BlockingIOError:
        return False  # its launcher is alive
    except RECOVERY_FAILURES:
        block(paths)  # the lock or the try marker could not be made
        return False


def blocked(paths: Paths) -> bool:
    return os.path.lexists(paths.tester_dir / BLOCKED)


def testers(run_root: Path, findings_root: Path) -> Iterator[Paths]:
    """Every `<pass>/<tester>` folder on the node, for recovery after a kill.

    Folder names are checked against the id grammar, so a stray name is skipped, not trusted.
    The caller keeps the ones its platform left behind (an inbox, or a clone).
    """
    for pass_dir in sorted(p for p in Path(run_root).iterdir() if p.is_dir()):
        for tester_dir in sorted(p for p in pass_dir.iterdir() if p.is_dir()):
            try:
                yield Paths(Path(run_root), Path(findings_root), pass_dir.name, tester_dir.name)
            except SandboxError:
                continue


def published_ids(paths: Paths, ids: Sequence[str]) -> list[str]:
    """The issued ids that reached the store, as a finding or as a workflow. Names only."""
    found, flows = paths.findings_root / paths.pass_id, paths.pass_dir / "workflows"
    return [
        i
        for i in ids
        if os.path.exists(found / f"{i}.toml") or os.path.exists(flows / f"{i}.workflow.yml")
    ]


def unpublished(paths: Paths, ids: Sequence[str]) -> tuple[str, ...]:
    done = set(published_ids(paths, ids))
    return tuple(i for i in ids if i not in done)


def handback(tester: str, ids: Sequence[str], paths: Paths, state: str) -> str:
    """One line of counts and ids for the coordinator. It reads file names, never a record."""
    got = published_ids(paths, ids)
    return f"tester={tester} findings={len(got)} issued={len(ids)} exit={state} ids={','.join(got)}"
