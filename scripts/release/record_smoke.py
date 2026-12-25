"""Append one canonical-smoke row to `docs/release/smoke-log.md` (REL-GATE design note 6).

    python scripts/release/record_smoke.py summary.json --candidate dist/candidate.json \\
        --run https://github.com/decoy-data/decoy/actions/runs/123 --note "first 1.0.0 candidate"

The summary is what `packaging_tools/smoke_install.py --from-dist` printed. A row is written only
when the summary is green, its schema major is known, every field has its exact type, and it
names the same CLI version, engine and `SHA256SUMS` digest as `candidate.json`. A summary of the published smoke also carries its
source, the digest of the channel document it used and the digest of the `candidate.json` it
ran with, which must be the file given here. The log is
append-only: the file must still start with its committed text at `--base-ref`, and anything
after that may only be canonical rows, so a row is never rewritten.

    python scripts/release/record_smoke.py --published-gate --candidate dist/candidate.json \\
        --channel version.json

The gate passes only when every release target has a `published` row for this candidate and
this channel document.

Exit 0 appended or gate passed, 1 refused (the code is the first word on stderr), 2 usage.
"""

from __future__ import annotations

import argparse
import datetime as _dt
import hashlib
import math
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from packaging_tools.candidate import (  # noqa: E402
    PUBLISHED_STEPS,
    SMOKE_STEPS,
    SUMMARY_SCHEMA,
    check_candidate,
    identity_matches,
    read_candidate,
    release_targets,
    strict_json,
)

LOG = ROOT / "docs" / "release" / "smoke-log.md"
CANONICAL_HEADING = "## Release candidate smoke"
# A seven-cell row has no source and means `local`; new rows add the source and channel cells.
ROW_CELLS = (7, 9)
_SOURCES = ("local", "published")
_DIGEST = re.compile(r"[0-9a-f]{64}")
_SCHEMA = re.compile(r"decoy-release-smoke/v(\d+)")
_SUMMARY_KEYS = {
    "schema",
    "platform",
    "cli_version",
    "engine_version",
    "sha256sums_sha256",
    "steps",
    "seconds",
}
# Only the published smoke writes these, and a published summary has both.
_PUBLISHED_KEYS = ("channel_sha256", "candidate_sha256")
_OPTIONAL_KEYS = {"source", *_PUBLISHED_KEYS}
_LABEL = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")
_URL = re.compile(r"https://[A-Za-z0-9.-]+(?:/[A-Za-z0-9._~%/-]*)?")
_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")
# The log is public and a summary is untrusted input: a platform cell is a supported,
# ungated target tag, never a host or user name.
PLATFORMS = release_targets()


class Refused(Exception):
    def __init__(self, code: str, detail: str = "") -> None:
        super().__init__(code)
        self.code = code
        self.detail = detail


def check_summary(summary: Any) -> dict[str, Any]:
    """The summary when its schema major is 1 and every field has its exact type."""
    schema = summary.get("schema") if isinstance(summary, dict) else None
    match = _SCHEMA.fullmatch(schema) if type(schema) is str else None
    if match is None or f"decoy-release-smoke/v{match.group(1)}" != SUMMARY_SCHEMA:
        raise Refused("smoke_schema_unknown")
    if not _SUMMARY_KEYS <= set(summary) <= _SUMMARY_KEYS | _OPTIONAL_KEYS:
        raise Refused("smoke_field_type", "fields")
    for key in ("platform", "cli_version", "engine_version", "sha256sums_sha256"):
        if type(summary[key]) is not str:
            raise Refused("smoke_field_type", key)
    seconds = summary["seconds"]
    if type(seconds) not in (int, float) or not math.isfinite(seconds) or seconds < 0:
        raise Refused("smoke_field_type", "seconds")
    steps = summary["steps"]
    if type(steps) is not dict or any(v not in ("pass", "fail") for v in steps.values()):
        raise Refused("smoke_field_type", "steps")
    if summary["platform"] not in PLATFORMS:
        raise Refused("smoke_field_type", "platform")
    source = summary.get("source", "local")
    if type(source) is not str or source not in _SOURCES:
        raise Refused("smoke_field_type", "source")
    for key in _PUBLISHED_KEYS:
        if (source == "published") != (key in summary):
            raise Refused("smoke_field_type", key)
        if key in summary:
            digest = summary[key]
            if type(digest) is not str or not _DIGEST.fullmatch(digest):
                raise Refused("smoke_field_type", key)
    return summary


def check_green(summary: dict[str, Any]) -> None:
    # Every step by name, not by order: the smoke prints its summary with sorted keys.
    steps = summary["steps"]
    wanted = PUBLISHED_STEPS if summary.get("source") == "published" else SMOKE_STEPS
    if set(steps) != set(wanted) or any(v != "pass" for v in steps.values()):
        raise Refused("smoke_not_green")


def check_match(summary: dict[str, Any], record: dict[str, str]) -> None:
    if not identity_matches(
        record,
        cli_version=summary["cli_version"],
        engine_version=summary["engine_version"],
        sha256sums_sha256=summary["sha256sums_sha256"],
    ):
        raise Refused("smoke_candidate_mismatch")


def _cells(line: str) -> list[str]:
    return [cell.strip() for cell in line.strip().strip("|").split("|")]


def _is_row(line: str) -> bool:
    return line.startswith("| ") and line.endswith(" |") and len(_cells(line)) in ROW_CELLS


def _table_rows(text: str) -> list[str] | None:
    """The lines of the canonical table after its separator, or None when there is no table."""
    table = text.split(CANONICAL_HEADING, 1)[1].splitlines()
    separator = next((i for i, line in enumerate(table) if line.startswith("|---")), None)
    return None if separator is None else [line for line in table[separator + 1 :] if line]


def check_log(current: str, committed: str) -> None:
    """Refuse unless ``current`` is ``committed`` plus canonical rows, with that table last."""
    if not current.startswith(committed) or not committed.endswith("\n"):
        raise Refused("smoke_log_edited", "committed text changed")
    if committed.count(CANONICAL_HEADING) != 1:
        raise Refused("smoke_log_edited", "canonical table missing")
    rows = _table_rows(committed)
    if rows is None or not all(map(_is_row, rows)):
        raise Refused("smoke_log_edited", "canonical table is not the last section")
    if not all(_is_row(line) for line in current[len(committed) :].splitlines()):
        raise Refused("smoke_log_edited", "uncommitted lines are not rows")


def committed_text(log: Path, base_ref: str) -> str:
    shown = subprocess.run(
        ["git", "-C", str(log.parent), "show", f"{base_ref}:./{log.name}"],
        capture_output=True,
        text=True,
    )
    if shown.returncode != 0:
        raise Refused("smoke_log_edited", f"{log.name} is not committed at {base_ref}")
    return shown.stdout


def row(summary: dict[str, Any], record: dict[str, str], *, date: str, run: str, note: str) -> str:
    cells = [
        date,
        record["cli_sha"],
        record["engine_tag"],
        summary["platform"],
        record["sha256sums_sha256"][:16],
        run,
        note or "-",
        summary.get("source", "local"),
        summary.get("channel_sha256", "-")[:16],
    ]
    return "| " + " | ".join(cells) + " |\n"


def published_gate(args: argparse.Namespace) -> None:
    """Refuse unless the log has a `published` row for every release target with this
    candidate's commit, engine tag and sums, and this channel document. A row of an earlier
    channel document does not count."""
    try:
        record = read_candidate(Path(args.candidate))
    except (OSError, ValueError):
        raise Refused("smoke_candidate_mismatch", "candidate.json is not a valid record")
    try:
        channel = hashlib.sha256(Path(args.channel).read_bytes()).hexdigest()[:16]
    except OSError:
        raise Refused("smoke_field_type", "channel file is not readable")
    log = Path(args.log)
    current = log.read_text(encoding="utf-8")
    check_log(current, committed_text(log, args.base_ref))
    wanted = [record["cli_sha"], record["engine_tag"], record["sha256sums_sha256"][:16]]
    found = set()
    for line in _table_rows(current) or []:
        cells = _cells(line) if _is_row(line) else []
        if len(cells) == 9 and cells[7:] == ["published", channel] and _written(cells):
            if [cells[1], cells[2], cells[4]] == wanted:
                found.add(cells[3])
    missing = sorted(PLATFORMS - found)
    if missing:
        raise Refused("smoke_not_green", f"no published row for {', '.join(missing)}")


def _is_run(run: str) -> bool:
    return bool(_URL.fullmatch(run) or _LABEL.fullmatch(run))


def _written(cells: list[str]) -> bool:
    """True when a row names a date and a run, as every row `record` writes does."""
    return bool(_DATE.fullmatch(cells[0])) and _is_run(cells[5])


def _usage(args: argparse.Namespace) -> str | None:
    # Empty would make `git show` read the index, so a staged edit would pass as committed.
    if not args.base_ref or args.base_ref.startswith("-"):
        return "--base-ref must be a commit, not an option or empty"
    if args.published_gate:
        if not args.channel or args.summary or args.run or args.note or args.date:
            return "--published-gate takes --candidate and --channel, and no summary"
        return None
    if not args.summary or not args.run or args.channel:
        return "recording needs a summary and --run; --channel belongs to --published-gate"
    if not _is_run(args.run):
        return "--run must be an https URL or a host label"
    # splitlines() covers every line boundary a Markdown row can be split on.
    if "|" in args.note or args.note.splitlines() not in ([], [args.note]) or len(args.note) > 200:
        return "--note must be one line of at most 200 characters with no '|'"
    if args.date is not None and not _DATE.fullmatch(args.date):
        return "--date must be YYYY-MM-DD"
    return None


def smoked_candidate(path: Path, summary: dict[str, Any]) -> dict[str, str]:
    """The record in ``path``. For a published summary the file must be, byte for byte, the one
    the smoke ran with, and that is checked before any of it is read as a record."""
    try:
        data = path.read_bytes()
        smoked = summary.get("candidate_sha256")
        if smoked is not None and hashlib.sha256(data).hexdigest() != smoked:
            raise Refused("smoke_candidate_mismatch", "candidate.json is not the one the smoke ran")
        return check_candidate(strict_json(data))
    except (OSError, ValueError):
        raise Refused("smoke_candidate_mismatch", "candidate.json is not a valid record")


def record(args: argparse.Namespace) -> str:
    try:
        summary = strict_json(Path(args.summary).read_bytes())
    except (OSError, ValueError):
        raise Refused("smoke_field_type", "summary is not strict JSON")
    summary = check_summary(summary)
    check_green(summary)
    candidate = smoked_candidate(Path(args.candidate), summary)
    check_match(summary, candidate)
    log = Path(args.log)
    current = log.read_text(encoding="utf-8")
    check_log(current, committed_text(log, args.base_ref))
    date = args.date or _dt.datetime.now(tz=_dt.timezone.utc).strftime("%Y-%m-%d")
    line = row(summary, candidate, date=date, run=args.run, note=args.note)
    with log.open("a", encoding="utf-8") as handle:
        handle.write(line)
    return line


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="record_smoke", description=__doc__.splitlines()[0])
    ap.add_argument("summary", nargs="?", help="the smoke summary JSON")
    ap.add_argument("--candidate", required=True, help="candidate.json of the smoked set")
    ap.add_argument("--run", help="the CI run URL or a host label")
    ap.add_argument("--published-gate", action="store_true", help="check the published rows")
    ap.add_argument("--channel", help="with --published-gate: the version.json to check for")
    ap.add_argument("--note", default="", help="one line, no '|'")
    ap.add_argument("--log", default=str(LOG), help="the smoke log")
    ap.add_argument("--base-ref", default="HEAD", help="the commit holding the committed log")
    ap.add_argument("--date", default=None, help="YYYY-MM-DD (default: today, UTC)")
    try:
        args = ap.parse_args(argv)
    except SystemExit as exc:
        return exc.code if isinstance(exc.code, int) else 2
    problem = _usage(args)
    if problem:
        print(f"record_smoke: usage: {problem}", file=sys.stderr)
        return 2
    try:
        if args.published_gate:
            published_gate(args)
            print("record_smoke: published gate passed", file=sys.stderr)
            return 0
        line = record(args)
    except Refused as refusal:
        detail = f" ({refusal.detail})" if refusal.detail else ""
        print(f"{refusal.code}{detail}", file=sys.stderr)
        return 1
    print(f"record_smoke: appended {line.strip()}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
