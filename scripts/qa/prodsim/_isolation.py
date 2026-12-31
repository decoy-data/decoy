"""Whether the jobs of one pass kept out of each other's way.

Each check reads what the pass left behind and names the jobs it concerns. The facts it compares
with are the documented ones: a run writes its files to its own `out/<name>/<run-id>/`, `LATEST`
names the newest clean run and `current` links to it (`docs/project-layout.md`), and a successful
run stores one evidence record and one run-result record (`decoy run --help`), the second linked to
the first.

A failed check adds one fixed word to its jobs. No path, id or record content is reported. A job
that did not end cleanly fails for that. It owes no run folder and no records, so what is missing
says nothing new, but it may not reuse the ids of another job.
"""

from __future__ import annotations

import json
import os
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from pathlib import Path

from scripts.qa.prodsim._judge import Job, Verdict, mapping
from scripts.qa.prodsim._outputs import RECORD_SURFACES

from decoy.cli.io import is_run_id

# What the CLI itself keeps in a run folder, beside the run's data files.
CONTROL_FILES = frozenset({"_decoy_publication.json", ".decoy-publication-stage"})
RECORD_KINDS = tuple(RECORD_SURFACES)


@dataclass(frozen=True)
class LibraryState:
    """The library of one project after the pass."""

    sound: bool  # `decoy library fsck` exited 0
    stored: Sequence[object] | None  # what `stored_objects` read; None when it could not


def _invocation(verdict: Verdict) -> str | None:
    ident = mapping(verdict.envelope, "result").get("invocation_id")
    return ident if isinstance(ident, str) else None


def stored_objects(project: Path) -> list[object] | None:
    """Every record of a project's library, read from the object files: they are the truth, and
    `fsck` checks the index against them (`docs/library.md`). None when one cannot be read."""
    try:
        return [
            json.loads(path.read_text(encoding="utf-8"))
            for path in sorted((project / ".decoy/library/objects").rglob("*.json"))
        ]
    except (OSError, ValueError):
        return None


def _ended(verdict: Verdict) -> bool:
    return "exit" not in verdict.failed


def _has_foreign_folder(verdict: Verdict) -> bool:
    """A run folder is named by a run id, which ends with the start of its own run's invocation
    id."""
    if verdict.folder is None:
        return False
    name = verdict.folder.name
    ident = (_invocation(verdict) or "").replace("-", "")
    return not is_run_id(name) or not ident.startswith(name.rpartition("-")[2])


def shared_ids(verdicts: Mapping[str, Verdict]) -> set[str]:
    """The jobs of a pass whose run folder name or invocation id is missing or not theirs alone, or
    whose folder carries another run's id."""
    found: set[str] = set()
    for read in (lambda v: v.folder.name if v.folder else None, _invocation):
        ids = {job: read(verdict) for job, verdict in verdicts.items()}
        uses = Counter(ids.values())
        found |= {
            job
            for job, ident in ids.items()
            if (_ended(verdicts[job]) if ident is None else uses[ident] > 1)
        }
    return found | {job for job, verdict in verdicts.items() if _has_foreign_folder(verdict)}


def _files_below(folder: Path) -> set[str]:
    return {
        (Path(where) / name).relative_to(folder).as_posix()
        for where, _, names in os.walk(folder)
        for name in names
    }


def _foreign_files(job: Job, verdict: Verdict) -> bool:
    if verdict.folder is None:
        return True
    return _files_below(verdict.folder) - CONTROL_FILES != set(job.outputs.values())


def _stray_folders(verdicts: Mapping[str, Verdict], project: Path) -> bool:
    """True when `out/` lacks a run folder that a job reported, or holds one that is nobody's. A
    job that failed may leave a folder that it does not report."""
    present = {
        entry.resolve()
        for name in (project / "out").glob("*/")
        for entry in name.iterdir()
        if entry.is_dir() and not entry.is_symlink()
    }
    reported = {v.folder for v in verdicts.values() if v.folder}
    return not reported <= present or (
        present != reported and all(_ended(v) for v in verdicts.values())
    )


def _latest_is_wrong(verdicts: Mapping[str, Verdict]) -> bool:
    """Clean runs have files here. The newest one has the greatest run id, which starts with a
    fixed-width time: a run that started earlier may not take `LATEST` back when it ends later."""
    clean = [v.folder for v in verdicts.values() if v.folder and v.files]
    if not clean:
        return False  # no run could move it, and every job fails already
    newest = max(clean, key=lambda folder: folder.name)
    try:
        latest = (newest.parent / "LATEST").read_text(encoding="utf-8").strip()
        current = os.readlink(newest.parent / "current")
    except (OSError, ValueError):
        return True
    return (latest, current) != (newest.name, newest.name)


def _is_pair(rows: Sequence[Mapping[object, object]]) -> bool:
    """One record of each kind, and the run result links to this evidence record."""
    by_kind = {str(row.get("kind")): row for row in rows}
    if len(rows) != len(RECORD_KINDS) or set(by_kind) != set(RECORD_KINDS):
        return False
    evidence, result = (by_kind[kind] for kind in RECORD_KINDS)
    ident = evidence.get("id")
    return isinstance(ident, str) and result.get("links") == [{"rel": "evidence", "id": ident}]


def by_invocation(stored: Sequence[object]) -> dict[str, list[Mapping[object, object]]]:
    """The records of a library by the invocation that wrote each. The pair this check verifies
    for a run is the one that is searched for values."""
    found: dict[str, list[Mapping[object, object]]] = {}
    for row in stored:
        fields = row if isinstance(row, Mapping) else {}
        found.setdefault(str(fields.get("invocation_id")), []).append(fields)
    return found


def own_records(project: Path, verdict: Verdict) -> list[Mapping[object, object]]:
    """The records that one run of `project` stored; none when the library cannot be read."""
    return by_invocation(stored_objects(project) or []).get(str(_invocation(verdict)), [])


def _record_problems(verdicts: Mapping[str, Verdict], library: LibraryState) -> set[str]:
    """The clean jobs without their own linked pair of records; every job when a record is
    nobody's."""
    if library.stored is None:
        return set(verdicts)
    owners = {job: _invocation(verdict) for job, verdict in verdicts.items()}
    stored = by_invocation(library.stored)
    if set(stored) - set(owners.values()):
        return set(verdicts)
    return {
        job
        for job, ident in owners.items()
        if _ended(verdicts[job]) and not _is_pair(stored.get(str(ident), []))
    }


def project_problems(
    jobs: Mapping[str, Job], verdicts: Mapping[str, Verdict], project: Path, library: LibraryState
) -> dict[str, list[str]]:
    """The failed checks per job of one project. `jobs` and `verdicts` hold that project's jobs."""
    everyone = set(verdicts)
    clean = {job for job, verdict in verdicts.items() if _ended(verdict)}
    strays = everyone if _stray_folders(verdicts, project) else set()
    failed = {
        "run-files": strays | {job for job in clean if _foreign_files(jobs[job], verdicts[job])},
        "latest": everyone if _latest_is_wrong(verdicts) else set(),
        "library": set() if library.sound else everyone,
        "record-pair": _record_problems(verdicts, library),
    }
    return {job: [name for name, found in failed.items() if job in found] for job in verdicts}


def judge_pass(
    jobs: Sequence[Job],
    verdicts: Mapping[str, Verdict],
    pass_folder: Path,
    libraries: Mapping[str, LibraryState],
) -> dict[str, Verdict]:
    """The verdicts of one pass with every failed isolation check added to the jobs it concerns."""
    shared = shared_ids(verdicts)
    problems = {job: ["run-id"] if job in shared else [] for job in verdicts}
    for name, library in libraries.items():
        mine = {job.id: job for job in jobs if job.project_folder == name}
        found = project_problems(
            mine, {job: verdicts[job] for job in mine}, pass_folder / name / "project", library
        )
        for job, words in found.items():
            problems[job] += words
    return {
        job: replace(verdict, failed=(*verdict.failed, *problems[job]))
        for job, verdict in verdicts.items()
    }
