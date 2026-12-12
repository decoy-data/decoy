"""The findings command line over `scripts/qa/findings.py`.

    python -m scripts.qa.findings write --root DIR --pass ID --pass-dir DIR --record R \
        --context C [--artifact repro.sh=PATH]
    python -m scripts.qa.findings publish --root DIR --pass ID --pass-dir DIR
    python -m scripts.qa.findings list --root DIR --pass ID --pass-dir DIR
    python -m scripts.qa.findings show --root DIR --pass ID --pass-dir DIR --id ID
    python -m scripts.qa.findings triage --root DIR --pass ID --pass-dir DIR --id ID --verdict WORD
    python -m scripts.qa.findings check --root DIR --pass ID --pass-dir DIR --run-root DIR

`--root` is the findings store and `--pass-dir` is the run pass folder with `needles.txt` and
`refusal.json`. Every action except `write` first opens the store through
`session_record.open_store`, which requires the findings folder and the run folder to be paired with
each other; `write` pairs them just before it commits. The actions that read or write field values
(`write`, `publish`, `show`, `check`) then load the scan inputs with `ScanInputs.load`. The record
rules live in `findings.py` and the sheet rules in `results.py`. `check` is the pre-publish check of
the whole pass: every stored record goes through `findings.check_stored` and every stored sheet
through `results.check_sheet`.
Exits: 0 done, 1 a hit or a refused record, 2 refused before the check. A pairing refusal exits 2
for every action, `write` included; `list`, `show`, `triage` and `check` use 2 for every refusal.
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path

from scripts.qa import derived_ids, passes, results, session_record, submission, tokenfile
from scripts.qa.findings import (
    DOCS_SNAPSHOT,
    ID,
    RECORDS,
    TESTER_ID,
    ReaderError,
    ScanInputs,
    check_stored,
    publish,
    read_candidate,
    read_context,
    read_record,
    read_triage,
    write,
    write_event,
    write_triage,
)
from scripts.qa.session_record import Store
from scripts.qa.sweep import NothingRead, RefusalSetError
from scripts.qa.textio import Refused, read_inbox_file, utf8

ACTIONS = ("write", "publish", "list", "show", "triage", "check")
STRICT = ("list", "show", "triage", "check")  # a refusal here exits 2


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
    ap.add_argument("action", choices=ACTIONS)
    ap.add_argument("--root", type=Path, required=True)
    ap.add_argument("--pass", dest="pass_id", required=True)
    ap.add_argument("--pass-dir", type=Path, help="the run pass folder")
    ap.add_argument("--run-root", type=Path, help="the run folder that holds the pass (check)")
    ap.add_argument("--id", dest="ident")
    ap.add_argument("--verdict")
    ap.add_argument("--record", type=Path)
    ap.add_argument("--context", type=Path, help="the launcher's context file (write)")
    ap.add_argument("--artifact", action="append", default=[], metavar="repro.sh=PATH")
    ap.add_argument("--records-dir", type=Path, default=RECORDS)
    ap.add_argument("--no-slack", action="store_true", help="publish without posting to Slack")
    args = ap.parse_args(argv)
    refused = 2 if args.action in STRICT else 1
    try:
        if args.pass_dir is None or args.pass_dir.resolve().name != args.pass_id:
            raise Refused("--pass-dir is not the run folder of --pass")  # the needles are its own
        # Every action but `write` opens its store first: a store that is not paired with this run
        # is never listed, shown, checked, triaged or published. `write` pairs just before it commits.
        if args.action == "write":
            return _write_cli(args, ScanInputs.load(args.pass_dir, _agent_token()))
        store = session_record.open_store(args.root, args.pass_dir)
        if args.action == "list":
            return _list_cli(store)
        if args.action == "triage":
            return _triage_cli(args, store)
        scan = ScanInputs.load(args.pass_dir, _agent_token())
        if args.action == "show":
            return _show_cli(args, store, scan)
        if args.action == "check":
            return _check_cli(args, store, scan)
        return _publish_cli(args, store, scan)
    except NothingRead as exc:
        sys.stderr.write(f"not run: {exc}\n")
        return 2
    except OSError as exc:
        if isinstance(exc, FileExistsError):
            sys.stderr.write(f"refused: {exc}\n")
            return refused if args.action in STRICT else 1
        sys.stderr.write("not run: an input file could not be read\n")
        return 2
    except session_record.SessionRecordError as exc:  # no store, or not this run's: never a result
        sys.stderr.write(f"refused: {exc}\n")
        return 2
    except (Refused, ReaderError, RefusalSetError) as exc:
        sys.stderr.write(f"refused: {exc}\n")
        return refused


def _agent_token() -> str:
    """The checked token file."""
    try:
        return tokenfile.read_token()
    except tokenfile.TokenError:
        raise NothingRead("the agent token file is not usable") from None


def _publish_cli(args: argparse.Namespace, store: Store, scan: ScanInputs) -> int:
    # Fail closed: a pass nobody was told about is a pass that did not happen.
    if not args.no_slack and not os.environ.get("QA_SLACK_SCRIPT"):
        sys.stderr.write("refused: QA_SLACK_SCRIPT is not set (use --no-slack)\n")
        return 1
    status: list[str] = []
    notify = None if args.no_slack else lambda t: status.append(_slack(t))
    saved = store.pass_dir / passes.SAVED
    publish(
        store.root, store.pass_id, scan.needles, scan.refusal, records_dir=args.records_dir,
        notify=notify, docs=store.pass_dir / DOCS_SNAPSHOT,
        assignments=passes.read_assignments(store.pass_dir) if saved.exists() else None,
        scope_of=lambda ident: session_record.stored_sheet_scope(
            store.pass_dir, store.root, ident
        ),
    )  # fmt: skip
    sys.stdout.write(f"slack: {'not sent' if args.no_slack else status[0]}\n")
    return 1 if not args.no_slack and status[0] != "posted" else 0


def _write_cli(args: argparse.Namespace, scan: ScanInputs) -> int:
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

    def pair() -> None:
        session_record.open_store(args.root, args.pass_dir, create=session_record.STANDALONE)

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
        scan.needles,
        scan.refusal,
        context=context,
        artifacts=arts,
        docs=args.pass_dir / DOCS_SNAPSHOT,
        before_commit=pair,
    )
    return 0


def _record_ids(folder: Path) -> list[str]:
    """The ids of the stored records: only `<id>.toml` is one, a verdict has a dot in its stem."""
    return [p.stem for p in sorted(folder.glob("*.toml")) if ID.fullmatch(p.stem)]


def _verdict(folder: Path, ident: str) -> str:
    path = folder / f"{ident}.triage.toml"
    return (
        str(read_triage(path.read_text(encoding="utf-8"))["triage"])
        if path.is_file()
        else "untriaged"
    )


def _list_cli(store: Store) -> int:
    """One line per stored record: its id, kind and triage state, all from closed fields."""
    folder = store.folder
    for ident in _record_ids(folder):
        record = read_record((folder / f"{ident}.toml").read_text(encoding="utf-8"))
        sys.stdout.write(f"{record['id']} {record['kind']} {_verdict(folder, ident)}\n")
    return 0


def _triage_cli(args: argparse.Namespace, store: Store) -> int:
    if args.ident is None or args.verdict is None:
        raise Refused("triage needs --id and --verdict")
    write_triage(store.root, store.pass_id, args.ident, args.verdict)
    return 0


def _show_cli(args: argparse.Namespace, store: Store, scan: ScanInputs) -> int:
    """One record, checked as `check` checks it before any byte is printed."""
    if args.ident is None or ID.fullmatch(args.ident) is None:
        raise Refused("show needs --id")
    folder = store.folder
    if not (folder / f"{args.ident}.toml").is_file():
        raise Refused("there is no finding record with this id")
    record = check_stored(
        folder, args.ident, scan.needles, scan.refusal, store.pass_dir / DOCS_SNAPSHOT
    )
    sys.stdout.write("".join(f"{k} = {v!r}\n" for k, v in sorted(record.items())))
    return 0


def _hit_event(store: Store, ident: str) -> None:
    """One `publish-hit` event for a stored file that failed `check`: the saved owner's tester, or
    the id's own tester prefix. No event when neither fits the tester grammar."""
    tester = ""
    try:
        tester = session_record.owner_of(store.pass_dir, ident)[0].context.tester
    except (session_record.SessionRecordError, OSError):
        tester = ident.rpartition("-")[0]
    if not TESTER_ID.fullmatch(tester):
        return
    for n in range(1, derived_ids.EVENT_COUNTER_MAX + 1):
        try:
            write_event(
                store.root, store.pass_id, derived_ids.event_id(tester, "publish-hit", n),
                "publish-hit", tester, "check", 1,
            )  # fmt: skip
        except FileExistsError:
            continue
        return


def _check_cli(args: argparse.Namespace, store: Store, scan: ScanInputs) -> int:
    """Pre-publish check of a whole pass. A hit names the id and the field, never the value."""
    if args.run_root is None or (args.run_root / store.pass_id).resolve() != store.pass_dir:
        raise Refused("--run-root does not hold the pass folder of --pass-dir")
    folder = store.folder
    problems: list[tuple[str, str]] = []
    for ident in _record_ids(folder):
        try:
            check_stored(folder, ident, scan.needles, scan.refusal, store.pass_dir / DOCS_SNAPSHOT)
        except (Refused, ReaderError) as exc:
            problems.append((ident, str(exc)))
    for sheet in sorted((folder / results.FOLDER).glob(f"*{submission.RESULTS_SUFFIX}")):
        ident = sheet.name.removesuffix(submission.RESULTS_SUFFIX)
        try:
            scope = session_record.stored_sheet_scope(store.pass_dir, store.root, ident)
            results.read_stored(sheet.read_bytes(), scope, scan.needles)
        except (Refused, session_record.SessionRecordError) as exc:
            problems.append((ident, str(exc)))
    for ident, message in problems:
        sys.stderr.write(f"check: {ident}: {message}\n")
        _hit_event(store, ident)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
