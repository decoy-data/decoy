"""Start one QA tester in a throwaway rootless Podman container (QA-BETA plan 5.1, 5.6 and 10a).
This file is the command line; the lifecycle is in `scripts/qa/sandbox/`.

    python -m scripts.qa.launch run p1 --brief p1-solo-developer --pass pass-1 --run-root DIR \
        --findings-root DIR --context FILE --image REF@sha256:... --bundle DIR --docs DIR \
        --time-box MINUTES [--dist DIR]
    python -m scripts.qa.launch send-token|remove-token NODE
    python -m scripts.qa.launch preflight --pass ID --run-root DIR ...   (see sandbox/preflight.py)

Each run is a one-shot session: the launcher sweeps old tester containers under the per-user node
lock, runs the tester, takes its inbox in only after the container is gone, and writes one result.
The exit code is that result's: 0 only when the agent finished and intake completed, 3 for a usage
limit pause (the hand-back line carries `retry_after`), 1 for a failed run, 2 when it did not start.
The coordinator gets one line of counts and ids, never a record.
"""

from __future__ import annotations

import argparse
import os
import signal
import sys
from collections.abc import Sequence
from pathlib import Path

from scripts.qa import findings, io, session_record, tokenfile
from scripts.qa.sandbox import (
    SandboxError,
    argv,
    candidates,
    capacity,
    podman,
    preflight,
    result,
    run_command,
    token,
)
from scripts.qa.sandbox.session import Paths, Session, SessionConfig, persona_of
from scripts.qa.sweep import NothingRead, RefusalSetError

BRIEF_DIR = Path(__file__).resolve().parents[2] / "docs" / "qa" / "briefs"
BRIEFS = (
    "p1-solo-developer", "p2-data-engineer", "p3-ci-engineer", "p4-compliance-reviewer",
    "p5-careless-user", "checklist-pass", "doc-walk",
)  # fmt: skip
GRACE = 600  # seconds past the time box


def launch(args: argparse.Namespace, *, run=run_command) -> tuple[str, result.SessionResult]:
    """One session: the hand-back line and the result that sets the exit code."""
    if os.geteuid() == 0:
        raise SandboxError("the launcher must not run as root")
    topo = argv.load_topology()
    paths = Paths(args.run_root, args.pass_id, args.tester)
    secret = token.read_token()
    context = candidates.checked_context(paths, args.context)  # before anything is created
    brief = args.briefs / f"{args.brief}.md"
    if not brief.is_file():
        raise SandboxError("the brief file is missing")
    SessionConfig.for_launch(args.brief, args.findings_root, (), context)  # persona vs brief, early
    if persona_of(args.brief) == "P1" and args.dist is None:
        raise SandboxError("P1 needs --dist: the signed release inputs")
    with capacity.node_lock():
        podman.sweep(run)
        paths.prepare()
        session_record.bind(args.findings_root, paths.pass_dir)  # before any submission is taken
        session = Session.create(paths)
        ids = tuple(candidates.allocate_ids(paths, args.ids))
        config = SessionConfig.for_launch(args.brief, args.findings_root, ids, context)
        io.publish_private_once(session.config, config.dumps())
        pub = candidates.Publisher.load(session, secret)  # the scan inputs, before the agent runs
        proxy = run(argv.inspect_proxy_address()).out.decode("utf-8", "replace").strip()
        spec = argv.TesterSpec(
            args.pass_id, args.tester, args.image, os.getuid(), os.getgid(), proxy, ids,
            args.bundle, args.docs, candidates.checked_corpus(paths, context, args.corpus), session.inbox, token.TOKEN_PATH,
            args.brief, brief, session.name, context.cli_version, args.dist, args.evidence,
            args.brief == "p5-careless-user",
        )  # fmt: skip
        done = podman.run_session(pub, spec, topo, run=run, timeout=args.time_box * 60 + GRACE)
    line = candidates.handback(args.tester, session.name, len(ids), done)
    return line, done


def _parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description="Start a QA tester (see docs/qa/beta-program.md).")
    sub = ap.add_subparsers(dest="action", required=True)
    for name in ("send-token", "remove-token"):
        sub.add_parser(name).add_argument("node")
    preflight.add_arguments(sub)
    run = sub.add_parser("run")
    run.add_argument("tester")
    run.add_argument("--brief", choices=BRIEFS, required=True)
    run.add_argument("--pass", dest="pass_id", required=True)
    for flag in ("run-root", "findings-root", "context", "bundle", "docs"):
        run.add_argument(f"--{flag}", type=Path, required=True)
    run.add_argument("--briefs", type=Path, default=BRIEF_DIR)
    run.add_argument("--corpus", type=Path, action="append", default=[])
    run.add_argument("--evidence", type=Path)
    run.add_argument("--dist", type=Path, help="signed release inputs, mounted at /qa/dist (P1)")
    run.add_argument("--image")
    run.add_argument("--ids", type=int, default=20)
    # Required: the coordinator states the charter's budget (a 2-hour charter is 120), so a
    # forgotten flag cannot cut a session short.
    run.add_argument("--time-box", type=int, required=True, help="minutes of agent time")
    return ap


def main(argv_: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv_)
    signal.signal(signal.SIGTERM, signal.default_int_handler)  # a signal runs the `finally` path
    try:
        if args.action == "send-token":
            token.copy_to_node(run_command, args.node, token.read_token())
        elif args.action == "remove-token":
            token.remove_from_node(run_command, args.node)
        elif args.action == "preflight":
            return preflight.run_cli(args)
        else:
            line, done = launch(args)
            print(line)
            return done.exit_code()
    except (SandboxError, tokenfile.TokenError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    except (findings.Refused, findings.ReaderError, NothingRead, RefusalSetError, OSError) as exc:
        print(f"error: {type(exc).__name__}", file=sys.stderr)  # the class only, never a message
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
