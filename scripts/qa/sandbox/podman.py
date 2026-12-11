"""The Linux tester lifecycle on rootless Podman (plan 10a.2).

One tester run is create, run, publish, delete. Every step's cleanup is in one `finally` path, so a
failure, a timeout, a signal to the launcher and a kill each end the same way: the container is
removed by name and then by its pass and tester labels, the inbox is published through the host
candidate step, and only then is the inbox deleted. The inbox is a host folder outside the
throwaway layer, so removing the container never loses a finding. Nothing is deleted on a doubt:
a container that will not go, or a publish that fails, keeps the inbox for recovery.
"""

from __future__ import annotations

import os
from pathlib import Path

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


def _remove_container(run: Run, paths: candidates.Paths) -> list[str]:
    """Stop and remove by name, then by label. Returns the ids still listed afterwards."""
    name = argv.container_name(paths.pass_id, paths.tester)
    run(argv.stop(name))
    run(argv.rm(name))
    listing = argv.ps(paths.pass_id, paths.tester)
    for ident in run(listing).out.decode("utf-8", "replace").split():
        run(argv.stop(ident))
        run(argv.rm(ident))
    return run(listing).out.decode("utf-8", "replace").split()


def finish(run: Run, pub: candidates.Publisher) -> candidates.Counts:
    """Steps 2 to 4 of 10a.2: remove the container, publish the inbox, delete it.

    The same path serves a normal exit, a timeout, a signal and recovery after a kill. Nothing is
    read or published while a container is still left: it could still be writing the inbox, so the
    inbox is kept whole for recovery.
    """
    paths = pub.paths
    if _remove_container(run, paths):
        raise SandboxError("a container is left; the inbox is kept for recovery")
    files, skipped = candidates.read_inbox(paths.inbox)
    counts = candidates.publish(pub, files, skipped)
    candidates.remove_tree(paths.inbox)
    return counts


def run_tester(
    pub: candidates.Publisher,
    spec: argv.TesterSpec,
    topo: argv.Topology,
    *,
    run: Run,
    timeout: float,
    attempt: int = 0,
) -> capacity.Exit:
    """Run one tester in its own container and return how it ended.

    `timeout` is the time box plus 10 minutes. A held tester lock raises `BlockingIOError`: another
    launcher owns this tester.
    """
    paths = pub.paths
    with io.exclusive_claim(paths.tester_dir / candidates.LOCK_KEY, wait=False):
        io.make_private_dir(paths.inbox)  # a retry starts with the first attempt's inbox deleted
        got = run(argv.image_hash(spec.image), timeout=120)
        if got.code != 0:
            raise SandboxError("the image modules could not be hashed")
        check_module_copies(got.out)
        result_code = TIMED_OUT
        exit_ = capacity.Exit(capacity.FAILED)
        try:
            fd = io.open_private_capture(paths.capture(attempt))
            try:
                result_code = run(argv.tester_run(spec, topo), timeout=timeout, stdout_fd=fd).code
            finally:
                os.close(fd)
            exit_ = capacity.classify(result_code, paths.capture(attempt).read_bytes())
        finally:
            finish(run, pub)
        _record(paths, exit_, result_code)
    return exit_


def _record(paths: candidates.Paths, exit_: capacity.Exit, code: int) -> None:
    if code == TIMED_OUT:
        candidates.record_event(paths, "stall", "run")
    elif exit_.state != capacity.OK:
        candidates.record_event(paths, exit_.state, "run")


def recover(run: Run, run_root: Path, findings_root: Path, token: str) -> list[str]:
    """Finish every stale Linux tester a kill left behind. Returns the tester folders handled.

    One folder failing is recorded and marked `recovery-blocked` (`candidates.recover_folder`); it
    never stops the others or the launch that called this.
    """
    done: list[str] = []
    for paths in candidates.testers(run_root, findings_root):
        if not paths.inbox.is_dir() or candidates.blocked(paths):
            continue  # a Tart tester has `inbox.tar` instead; a blocked one waits for a person

        def attempt(paths: candidates.Paths = paths) -> bool:
            finish(run, candidates.Publisher.load(paths, token))
            return True

        if candidates.recover_folder(paths, attempt):
            done.append(f"{paths.pass_id}/{paths.tester}")
    return done
