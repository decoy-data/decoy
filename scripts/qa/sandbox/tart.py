"""The macOS tester lifecycle on Tart (plan 10a.3).

A guest is a clone of the pinned base image. The host preflight runs before any clone: the login
keychain must be usable and the NAT network must match the topology descriptor. After the charter
starts, the clone is never deleted until its inbox was exported as a complete tar, read as
untrusted data and published through the host candidate step. A clone whose export fails is kept
for recovery, and after the third failed recovery try it is marked `recovery-blocked` and waits
for the manual steps in `scripts/qa/nodes.md`.
"""

from __future__ import annotations

import contextlib
import io as _io
import ipaddress
import os
import re
import subprocess
import tarfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from scripts.qa import io
from scripts.qa.sandbox import (
    TIMED_OUT,
    Run,
    SandboxError,
    argv,
    candidates,
    capacity,
    check_module_copies,
)

BOOT_POLLS = 36  # 36 polls of 5 seconds: the 180 second wait of step 3
BOOT_INTERVAL = 5
EXPORT_TIMEOUT = 300
MAX_MEMBERS = 1000
MAX_TRIES = 3
VMNET_DEFAULTS = {"Shared_Net_Address": "192.168.64.1", "Shared_Net_Mask": "255.255.255.0"}
TRY_PREFIX = "recovery-try-"
BLOCKED = "recovery-blocked"
END_OF_ARCHIVE = b"\0" * 1024


class Child:
    """The `tart run` process the launcher owns. `subprocess.Popen` has this shape."""

    def poll(self) -> int | None: ...  # pragma: no cover - protocol only

    def kill(self) -> None: ...  # pragma: no cover - protocol only


Spawn = Callable[[list[str]], Child]
Sleep = Callable[[float], None]


def spawn_child(cmd: list[str]) -> Child:
    return subprocess.Popen(  # type: ignore[return-value]
        cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, cwd="/"
    )


def preflight(run: Run, topo: argv.Topology) -> None:
    """Refuse the pass before any `tart clone` unless the keychain and the NAT network are right."""
    if run(argv.keychain_probe(), timeout=10).code != 0:  # a timeout is 124: refused too
        raise SandboxError("the login keychain is locked or not usable")
    seen = {}
    for key in argv.VMNET_KEYS:
        got = run(argv.vmnet_read(key), timeout=10)
        seen[key] = (
            got.out.decode("utf-8", "replace").strip() if got.code == 0 else VMNET_DEFAULTS[key]
        )
    problem = None
    try:
        net = ipaddress.ip_network(
            f"{seen['Shared_Net_Address']}/{seen['Shared_Net_Mask']}", strict=False
        )
        same = seen["Shared_Net_Address"] == topo.mac_proxy_address and net == ipaddress.ip_network(
            topo.mac_subnet
        )
    except ValueError:
        same = False
    if not same:
        problem = "the Tart NAT network does not match the topology"
        raise SandboxError(problem)


def make_share(share: Path, bundle: Path, docs: Path, corpus: tuple[Path, ...]) -> None:
    """The one read-only share: the bundle, the docs copy and the tester's corpus items."""
    io.make_private_dir(share)
    io.copy_private_tree(bundle, share / "bundle")
    io.copy_private_tree(docs, share / "docs")
    for item in corpus:
        io.copy_private_tree(item, share / "corpus" / item.name)


def _clone_listed(run: Run, clone: str) -> bool:
    return clone.encode() in run(argv.tart_list()).out.split()


def _wait_ready(run: Run, sleep: Sleep, clone: str) -> None:
    for _ in range(BOOT_POLLS):
        if run(argv.exec_true(clone), timeout=15).code == 0:
            return
        sleep(BOOT_INTERVAL)
    raise SandboxError("the guest did not become ready")


def _install_pf(run: Run, clone: str, topo: argv.Topology, pf_sha: str) -> None:
    """Step 4: the module copies, the guest's gateway, the pf file's hash, pf on, a failed call."""
    got = run(argv.exec_module_hash(clone))
    if got.code != 0:
        raise SandboxError("the guest modules could not be hashed")
    check_module_copies(got.out)
    gateway = re.search(rb"gateway:\s*(\S+)", run(argv.exec_gateway(clone)).out)
    if gateway is None or gateway.group(1).decode() != topo.mac_proxy_address:
        raise SandboxError("the guest gateway does not match the topology")
    digest = run(argv.exec_shasum(clone)).out.split()[:1]
    if digest != [pf_sha.encode()]:
        raise SandboxError("the guest pf file is not the repository file")
    if (
        run(argv.exec_pf_enable(clone)).code != 0
        or b"Enabled" not in run(argv.exec_pf_info(clone)).out
    ):
        raise SandboxError("pf did not turn on in the guest")
    if run(argv.exec_direct_probe(clone, topo)).code == 0:
        raise SandboxError("a direct call to the model host succeeded in the guest")


def parse_export(data: bytes) -> tuple[dict[str, bytes], int]:
    """Read an exported inbox tar as untrusted data: regular files directly under `inbox/` only.

    Returns the files and the number of members refused (links, folders, nested or odd names,
    over-size files, anything past `MAX_MEMBERS`). An incomplete archive is an error.
    """
    if not data.endswith(END_OF_ARCHIVE):
        raise SandboxError("the export is not a complete archive")
    files: dict[str, bytes] = {}
    skipped = 0
    try:
        with tarfile.open(fileobj=_io.BytesIO(data), mode="r:") as tar:
            for count, member in enumerate(tar):
                parts = PurePosixPath(member.name).parts
                if member.isdir() and parts == ("inbox",):
                    continue
                ok = (
                    count < MAX_MEMBERS
                    and member.isreg()
                    and len(parts) == 2
                    and parts[0] == "inbox"
                    and parts[1] not in ("", ".", "..")
                    and member.size <= candidates.MAX_FILE
                )
                handle = tar.extractfile(member) if ok else None
                if handle is None:
                    skipped += 1
                else:
                    files[parts[1]] = handle.read()
    except tarfile.TarError:
        raise SandboxError("the export is not a readable archive") from None
    return files, skipped


@dataclass(frozen=True)
class Plan:
    """What one guest run needs besides the paths and the publisher."""

    charter: str
    ids: tuple[str, ...]
    pf_sha256: str  # SHA-256 of the repository's pf.qa.conf
    token: str
    timeout: float  # the time box plus 10 minutes


def _export(run: Run, paths: candidates.Paths, clone: str) -> bool:
    """Step 6: the `inbox` stream into `inbox.tar`. Complete means exit 0 and a closed archive."""
    with contextlib.suppress(FileNotFoundError):
        os.unlink(paths.tar)
    fd = io.open_private_capture(paths.tar)
    try:
        code = run(argv.exec_export(clone), timeout=EXPORT_TIMEOUT, stdout_fd=fd).code
    finally:
        os.close(fd)
    if code != 0:
        return False
    try:
        parse_export(paths.tar.read_bytes())
    except SandboxError:
        return False
    return True


def _publish_export(run: Run, pub: candidates.Publisher, clone: str) -> None:
    """Steps 8 and 9: validate and publish, then delete the tar and the clone."""
    paths = pub.paths
    files, skipped = parse_export(paths.tar.read_bytes())
    candidates.publish(pub, files, skipped)
    os.unlink(paths.tar)
    run(argv.tart_delete(clone))
    if _clone_listed(run, clone):
        raise SandboxError("a clone is left")


def run_guest(
    pub: candidates.Publisher,
    plan: Plan,
    topo: argv.Topology,
    share: Path,
    *,
    run: Run,
    spawn: Spawn,
    sleep: Sleep,
    attempt: int = 0,
) -> capacity.Exit:
    """Steps 1 to 9 of 10a.3. The preflight runs first; a refusal there starts nothing."""
    preflight(run, topo)
    paths = pub.paths
    clone = argv.container_name(paths.pass_id, paths.tester)
    with io.exclusive_claim(paths.tester_dir / candidates.LOCK_KEY, wait=False):
        if run(argv.tart_clone(clone)).code != 0:
            run(argv.tart_delete(clone))
            candidates.record_event(paths, "failed", "clone")
            raise SandboxError("the clone failed")
        child: Child | None = None
        started = exported = False  # started: the charter ran, so the clone may hold findings
        exit_ = capacity.Exit(capacity.FAILED)
        code = TIMED_OUT
        try:
            child = spawn(argv.tart_run(clone, share))
            _wait_ready(run, sleep, clone)
            _install_pf(run, clone, topo, plan.pf_sha256)
            started = True
            fd = io.open_private_capture(paths.capture(attempt))
            try:
                code = run(
                    argv.exec_run(clone, plan.charter, plan.ids, topo),
                    timeout=plan.timeout, stdin=plan.token.encode() + b"\n", stdout_fd=fd,
                ).code  # fmt: skip
            finally:
                os.close(fd)
            exit_ = capacity.classify(code, paths.capture(attempt).read_bytes())
        except SandboxError:
            if not started:
                candidates.record_event(paths, "failed", "setup")
            raise
        finally:
            if started:
                exported = _export(run, paths, clone)  # also after a timeout or a signal
                if not exported:
                    candidates.record_event(paths, "export-failed", "export")
            run(argv.tart_stop(clone))
            if child is not None:
                child.kill()
            if not started:
                run(argv.tart_delete(clone))  # the charter never ran: nothing to lose
            elif exported:
                _publish_export(run, pub, clone)
        if code == TIMED_OUT:
            candidates.record_event(paths, "stall", "run")
        elif exit_.state != capacity.OK:
            candidates.record_event(paths, exit_.state, "run")
    return exit_


def _tries(paths: candidates.Paths) -> int:
    return sum(1 for n in os.listdir(paths.tester_dir) if n.startswith(TRY_PREFIX))


def _recover_one(
    pub: candidates.Publisher,
    topo: argv.Topology,
    share: Path,
    *,
    run: Run,
    spawn: Spawn,
    sleep: Sleep,
) -> bool:
    paths = pub.paths
    clone = argv.container_name(paths.pass_id, paths.tester)
    child = None
    try:
        child = spawn(argv.tart_run(clone, share))
        _wait_ready(run, sleep, clone)
        if not _export(run, paths, clone):
            return False
        run(argv.tart_stop(clone))
        _publish_export(run, pub, clone)
        return True
    except SandboxError:
        return False
    finally:
        if child is not None:
            child.kill()


def recover(
    run: Run,
    spawn: Spawn,
    sleep: Sleep,
    run_root: Path,
    findings_root: Path,
    token: str,
    topo: argv.Topology,
) -> list[str]:
    """Recover the clones a kill left behind: boot, export, validate, publish, then delete.

    A boot or export failure keeps the clone and counts one try. The third failed try writes a
    `recovery-blocked` event and marker, and the clone is left to the manual steps.
    """
    done: list[str] = []
    for paths in candidates.testers(run_root, findings_root):
        clone = argv.container_name(paths.pass_id, paths.tester)
        if not _clone_listed(run, clone) or (paths.tester_dir / BLOCKED).exists():
            continue
        try:
            with io.exclusive_claim(paths.tester_dir / candidates.LOCK_KEY, wait=False):
                tries = _tries(paths) + 1
                io.publish_private_once(paths.tester_dir / f"{TRY_PREFIX}{tries}", b"")
                pub = candidates.Publisher.load(paths, token)
                if _recover_one(pub, topo, paths.share, run=run, spawn=spawn, sleep=sleep):
                    done.append(f"{paths.pass_id}/{paths.tester}")
                elif tries >= MAX_TRIES:
                    candidates.record_event(paths, "recovery-blocked", "recovery")
                    io.publish_private_once(paths.tester_dir / BLOCKED, b"")
        except BlockingIOError:
            continue
    return done
