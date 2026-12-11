"""The Linux tester lifecycle on rootless Podman (plan 10a.2).

One tester run is one-shot: sweep, run, remove the container, intake, write the result. There is
no recovery, no retry and no replay. Intake runs only in the launcher process that started the
tester, and only after the final `podman ps -a` for the session exits 0 with no match, because a
container that could still write the inbox must not be raced. Any other state publishes nothing,
leaves no `result.toml` and raises. A session without `result.toml` is never read again.
"""

from __future__ import annotations

import contextlib
import os

from scripts.qa import io
from scripts.qa.sandbox import (
    TIMED_OUT,
    Run,
    SandboxError,
    argv,
    candidates,
    check_module_copies,
    result,
)
from scripts.qa.sandbox.session import Session


def sweep(run: Run) -> None:
    """Remove every tester container of this user before a launch. Call it under the node lock.

    A nonzero `podman` exit refuses the launch: an unknown state is not an empty one. The second
    listing must also exit 0 and be empty. Old inboxes are never touched.
    """
    listing = argv.ps_labelled()
    first = run(listing)
    if first.code != 0:
        raise SandboxError("the container list could not be read; the launch is refused")
    for ident in first.out.decode("utf-8", "replace").split():
        run(argv.stop(ident))
        run(argv.rm(ident))
    again = run(listing)
    if again.code != 0 or again.out.strip():
        raise SandboxError("a tester container is left after the sweep; the launch is refused")


def _remove_session_container(run: Run, session: Session) -> bool:
    """Stop and remove this session's container. True only when the final listing exits 0, empty."""
    name = session.container
    run(argv.stop(name))
    run(argv.rm(name))
    listing = argv.ps(session.paths.pass_id, session.paths.tester, session.name)
    for ident in run(listing).out.decode("utf-8", "replace").split():
        run(argv.stop(ident))
        run(argv.rm(ident))
    final = run(listing)
    return final.code == 0 and not final.out.strip()


def run_session(
    pub: candidates.Publisher,
    spec: argv.TesterSpec,
    topo: argv.Topology,
    *,
    run: Run,
    timeout: float,
) -> result.SessionResult:
    """Run one tester in its own container, take its inbox in and return the session result.

    `timeout` is the time box plus 10 minutes. Raises `SandboxError` when the container cannot be
    shown to be gone; nothing is then read or published.
    """
    session = pub.session
    got = run(argv.image_hash(spec.image), timeout=120)
    if got.code != 0:
        raise SandboxError("the image modules could not be hashed")
    check_module_copies(got.out)
    io.make_private_dir(session.inbox)
    cleared = False
    try:
        fd = io.open_private_capture(session.capture)
        try:
            code = run(argv.tester_run(spec, topo), timeout=timeout, stdout_fd=fd).code
        finally:
            os.close(fd)
        agent = result.classify(code, session.capture.read_bytes())
        cleared = _remove_session_container(run, session)
    finally:
        if not cleared:  # a signal or an error: best effort, and nothing is published
            with contextlib.suppress(Exception):
                _remove_session_container(run, session)
    if not cleared:
        raise SandboxError("a container is left or could not be listed; nothing was published")
    files, skipped = candidates.read_inbox(session.inbox)
    counts = candidates.publish(pub, files, skipped)
    if code == TIMED_OUT:
        candidates.record_event(pub, "stall", "run")
    elif agent.state != result.OK:
        candidates.record_event(pub, agent.state, "run")
    candidates.remove_tree(session.inbox)
    done = result.SessionResult(
        agent.state, counts.published, counts.refused, counts.ids, agent.retry_after_seconds
    )
    io.publish_private_once(session.result, done.dumps())
    return done
