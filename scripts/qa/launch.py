"""Start QA testers in throwaway sandboxes: a rootless Podman container on Linux, a Tart guest on
macOS (QA-BETA plan 5.1, 5.6 and 10a). This file is the command line; the lifecycles are in
`scripts/qa/sandbox/`.

    python -m scripts.qa.launch run p1 --brief p1-solo-developer --pass pass-1 --run-root DIR \
        --findings-root DIR --context FILE --image REF@sha256:... --bundle DIR --docs DIR
    python -m scripts.qa.launch send-token|remove-token NODE

One pass runs on a node at a time. Before a tester starts, the launcher recovers what a killed run
left behind. After a sandbox exits, every candidate goes through `findings.write` with the token as
an in-memory needle, and the coordinator gets one line of counts and ids, never a record.
"""

from __future__ import annotations

import argparse
import hashlib
import os
import signal
import sys
import time
from collections.abc import Callable, Sequence
from dataclasses import replace
from pathlib import Path

from scripts.qa import findings, io
from scripts.qa.sandbox import (
    SandboxError,
    argv,
    candidates,
    capacity,
    podman,
    run_command,
    tart,
    token,
)

PF_CONF = Path(__file__).resolve().parent / "proxy" / "pf.qa.conf"
BRIEF_DIR = Path(__file__).resolve().parents[2] / "docs" / "qa" / "briefs"
BRIEFS = (
    "p1-solo-developer", "p2-data-engineer", "p3-ci-engineer", "p4-compliance-reviewer",
    "p5-careless-user", "checklist-pass", "doc-walk",
)  # fmt: skip
MAC = sys.platform == "darwin"
GRACE = 600  # seconds past the time box


def _attempt(args, pub, ids, secret, topo, run, spawn, sleep) -> Callable[[int], capacity.Exit]:
    """The retry unit: a fresh sandbox for the ids not yet published."""
    paths, timeout = pub.paths, args.time_box * 60 + GRACE
    brief = args.briefs / f"{args.brief}.md"
    if args.platform == "mac":
        if not paths.share.exists():
            tart.make_share(paths.share, args.bundle, args.docs, tuple(args.corpus), brief)
        sha = hashlib.sha256(PF_CONF.read_bytes()).hexdigest()

        def mac(n: int) -> capacity.Exit:
            left = candidates.unpublished(paths, ids)
            plan = tart.Plan(args.brief, left, sha, secret, timeout)
            return tart.run_guest(
                pub, plan, topo, paths.share, run=run, spawn=spawn, sleep=sleep, attempt=n
            )

        return mac
    proxy = run(argv.inspect_proxy_address()).out.decode("utf-8", "replace").strip()
    base = argv.TesterSpec(
        args.pass_id, args.tester, args.image, os.getuid(), os.getgid(), proxy, ids,
        args.bundle, args.docs, tuple(args.corpus), paths.inbox, token.TOKEN_PATH,
        args.brief, brief, args.evidence, args.brief == "p5-careless-user",
    )  # fmt: skip

    def linux(n: int) -> capacity.Exit:
        left = candidates.unpublished(paths, ids)
        spec = replace(base, ids=left)
        return podman.run_tester(pub, spec, topo, run=run, timeout=timeout, attempt=n)

    return linux


def launch(
    args: argparse.Namespace, *, run=run_command, spawn=tart.spawn_child, sleep=time.sleep
) -> str:
    if os.geteuid() == 0:
        raise SandboxError("the launcher must not run as root")
    topo = argv.load_topology()
    paths = candidates.Paths(args.run_root, args.findings_root, args.pass_id, args.tester)
    secret = token.read_token()
    context = candidates.checked_context(paths, args.context)  # before anything is created
    if not (args.briefs / f"{args.brief}.md").is_file():
        raise SandboxError("the brief file is missing")
    with capacity.node_lock(args.run_root):
        podman.recover(run, args.run_root, args.findings_root, secret)
        if args.platform == "mac":
            tart.recover(run, spawn, sleep, args.run_root, args.findings_root, secret, topo)
        paths.prepare(inbox=False)  # `run_tester` makes the Linux inbox, after the context
        io.publish_or_same(paths.context, context)
        ids = tuple(candidates.allocate_ids(paths, args.ids))
        pub = candidates.Publisher.load(paths, secret)  # after the ids: it reads the issued set
        attempt = _attempt(args, pub, ids, secret, topo, run, spawn, sleep)
        result = capacity.with_retries(attempt, sleep)
    return candidates.handback(args.tester, ids, paths, result.state)


def _parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description="Start QA testers (see docs/qa/beta-program.md).")
    sub = ap.add_subparsers(dest="action", required=True)
    for name in ("send-token", "remove-token"):
        sub.add_parser(name).add_argument("node")
    run = sub.add_parser("run")
    run.add_argument("tester")
    run.add_argument("--brief", choices=BRIEFS, required=True)
    run.add_argument("--pass", dest="pass_id", required=True)
    for flag in ("run-root", "findings-root", "context", "bundle", "docs"):
        run.add_argument(f"--{flag}", type=Path, required=True)
    run.add_argument("--briefs", type=Path, default=BRIEF_DIR)
    run.add_argument("--corpus", type=Path, action="append", default=[])
    run.add_argument("--evidence", type=Path)
    run.add_argument("--platform", choices=("linux", "mac"), default="mac" if MAC else "linux")
    run.add_argument("--image")
    for flag, default in (("ids", 20), ("time-box", 30)):  # the time box is in minutes
        run.add_argument(f"--{flag}", type=int, default=default)
    return ap


def main(argv_: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv_)
    signal.signal(signal.SIGTERM, signal.default_int_handler)  # a signal runs the `finally` path
    try:
        if args.action == "send-token":
            token.copy_to_node(run_command, args.node, token.read_token())
        elif args.action == "remove-token":
            token.remove_from_node(run_command, args.node)
        else:
            print(launch(args))
    except SandboxError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    except (findings.Refused, findings.ReaderError, OSError) as exc:
        print(f"error: {type(exc).__name__}", file=sys.stderr)  # the class only, never a message
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
