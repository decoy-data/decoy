"""The findings command line: `write` and `publish` over `scripts/qa/findings.py`.

    python -m scripts.qa.findings write --root DIR --pass ID --pass-dir DIR --record R \
        --context C [--artifact repro.sh=PATH]
    python -m scripts.qa.findings publish --root DIR --pass ID --pass-dir DIR

`--root` is the findings store and `--pass-dir` is the run pass folder with `needles.txt` and
`refusal.json`. Every action loads the scan inputs with `ScanInputs.load`: the needles, the refusal
set and the agent token. The record rules live in `findings.py`; this module only parses arguments
and reports. `findings.py` keeps a two-line entry point so `python -m scripts.qa.findings` still works.
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path

from scripts.qa import submission, tokenfile
from scripts.qa.findings import (
    DOCS_SNAPSHOT,
    RECORDS,
    ReaderError,
    ScanInputs,
    publish,
    read_candidate,
    read_context,
    write,
)
from scripts.qa.sweep import NothingRead, RefusalSet, RefusalSetError
from scripts.qa.textio import Refused, read_inbox_file, utf8


def _slack(text: str) -> str:
    """Post and say what happened: `posted`, `skipped (...)` or `failed`."""
    script = os.environ.get("QA_SLACK_SCRIPT")
    if not script:
        return "skipped (QA_SLACK_SCRIPT is not set)"
    try:
        done = subprocess.run([script, "manual", text], check=False, timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        return "failed"
    return "posted" if done.returncode == 0 else "failed"


def main(argv: Sequence[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("action", choices=("write", "publish"))
    ap.add_argument("--root", type=Path, required=True)
    ap.add_argument("--pass", dest="pass_id", required=True)
    ap.add_argument("--pass-dir", type=Path, required=True, help="the run pass folder")
    ap.add_argument("--record", type=Path)
    ap.add_argument("--context", type=Path, help="the launcher's context file (write)")
    ap.add_argument("--artifact", action="append", default=[], metavar="repro.sh=PATH")
    ap.add_argument("--records-dir", type=Path, default=RECORDS)
    ap.add_argument("--no-slack", action="store_true", help="publish without posting to Slack")
    args = ap.parse_args(argv)
    try:
        if args.pass_dir.resolve().name != args.pass_id:  # the needles must be this pass's own
            raise Refused("--pass-dir is not the run folder of --pass")
        scan = ScanInputs.load(args.pass_dir, _agent_token())
        if args.action == "publish":
            return _publish_cli(args, scan.needles, scan.refusal)
        return _write_cli(args, scan.needles, scan.refusal)
    except NothingRead as exc:
        sys.stderr.write(f"not run: {exc}\n")
        return 2
    except OSError as exc:
        if isinstance(exc, FileExistsError):
            sys.stderr.write(f"refused: {exc}\n")
            return 1
        sys.stderr.write("not run: an input file could not be read\n")
        return 2
    except (Refused, ReaderError, RefusalSetError) as exc:
        sys.stderr.write(f"refused: {exc}\n")
        return 1


def _agent_token() -> str:
    """The checked token file."""
    try:
        return tokenfile.read_token()
    except tokenfile.TokenError:
        raise NothingRead("the agent token file is not usable") from None


def _publish_cli(args: argparse.Namespace, needles: Sequence[bytes], refusal: RefusalSet) -> int:
    # Fail closed: a pass nobody was told about is a pass that did not happen.
    if not args.no_slack and not os.environ.get("QA_SLACK_SCRIPT"):
        sys.stderr.write("refused: QA_SLACK_SCRIPT is not set (use --no-slack)\n")
        return 1
    status: list[str] = []
    notify = None if args.no_slack else lambda t: status.append(_slack(t))
    publish(args.root, args.pass_id, needles, refusal, records_dir=args.records_dir, notify=notify)
    sys.stdout.write(f"slack: {'not sent' if args.no_slack else status[0]}\n")
    return 1 if not args.no_slack and status[0] != "posted" else 0


def _write_cli(args: argparse.Namespace, needles: Sequence[bytes], refusal: RefusalSet) -> int:
    """The submission entry point. The structural fields and the tester come from the launcher's
    context file, which must sit outside the tester's record folder and the pass root."""
    if args.context is None or args.record is None:
        sys.stderr.write("refused: write needs --context and --record\n")
        return 1
    here = args.context.resolve().parent
    fenced = (args.record.resolve().parent, args.root.resolve())
    if any(here == d or d in here.parents for d in fenced):
        sys.stderr.write("refused: the context file must be outside the record and pass folders\n")
        return 1
    context = read_context(args.context.read_text(encoding="utf-8"))
    names = [a.partition("=")[0] for a in args.artifact]
    if any("=" not in a for a in args.artifact) or len(set(names)) != len(names):
        sys.stderr.write("refused: each --artifact is NAME=PATH and each name appears once\n")
        return 1
    finding = submission.TYPES[submission.FINDING]
    text = read_inbox_file(args.record, finding.limits[submission.RECORD_SUFFIX])
    candidate = read_candidate(utf8(text))
    arts = {}
    for name, _, path in (a.partition("=") for a in args.artifact):
        if f".{name}" not in finding.limits or name == "toml":
            raise Refused("an artifact name is not valid")
        arts[name] = read_inbox_file(Path(path), finding.limits[f".{name}"])
    write(
        args.root,
        args.pass_id,
        candidate,
        needles,
        refusal,
        context=context,
        artifacts=arts,
        docs=args.pass_dir / DOCS_SNAPSHOT,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
