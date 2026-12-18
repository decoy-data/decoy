"""The results sheet and the pass-record text (QA-BETA S3b, plan 4.2).

A checklist-pass or doc-walk tester hands back one `check-results` submission at the end of its
session: for each check or page it was given, one state (`pass`, `fail`, `blocked`, `not-run`).
A `fail` names one accepted finding of the same session that carries its repro. The sheet has no
other field and no free text, so the host proves it by vocabulary: every key and every state is
a member of a closed set, and a link is one of the session's own committed findings.

`check_sheet` is the one check of a sheet. `write` calls it before it stores one, and
`findings check` and `findings publish` call it again on every stored sheet. The trusted facts it
needs (the tester, the layer, the groups, the allowed keys and the linkable finding ids) come in
as a `Scope` built from the saved session and the saved assignment, never from the sheet. This
module imports neither `findings.py` nor the sandbox, so both can use it.

`coverage_lines` and `render_pass_record` build the text of the pass record. A check that no sheet
names is `not-run`.

Every refusal is a `Refused` with a fixed message that never holds the offending text. It is
raised outside any handler, so it carries no `__cause__` or `__context__`.
"""

from __future__ import annotations

import json
import sys
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

if sys.version_info >= (3, 11):
    import tomllib
else:
    import tomli as tomllib

from scripts.qa import io, submission
from scripts.qa.sweep import hits
from scripts.qa.textio import Refused, decodings

SCHEMA_VERSION = 1
FOLDER = "results"  # `<findings>/<pass>/results/<id>.results.toml`
PASS, FAIL, BLOCKED, NOT_RUN = "pass", "fail", "blocked", "not-run"
STATES = (PASS, FAIL, BLOCKED, NOT_RUN)
WORST_FIRST = (FAIL, BLOCKED, NOT_RUN, PASS)  # the effective state of a key two sheets name
_CANDIDATE = frozenset({"schema_version", "results"})


@dataclass(frozen=True)
class Scope:
    """What the host knows about a sheet, from the trusted session and assignment.

    `keys` are the checks (L1), pages (L2) or cell ids (L4) this tester may report. `linkable` are
    the finding ids a `fail` may name: bug findings of the same session, stored whole with their
    repro. The sheet's own id is never in it.
    """

    ident: str
    tester: str
    layer: str
    group: str
    checklist_group: str
    keys: frozenset[str]
    linkable: frozenset[str]

    def stamps(self) -> dict[str, str]:
        found = {"tester": self.tester, "layer": self.layer, "group": self.group}
        return {**found, "checklist_group": self.checklist_group} if self.checklist_group else found


def _limit() -> int:
    return submission.TYPES[submission.CHECK_RESULTS].limits[submission.RESULTS_SUFFIX]


def _parse(blob: bytes) -> dict[str, object] | None:
    try:
        doc = tomllib.loads(blob.decode("utf-8"))
    except (UnicodeDecodeError, tomllib.TOMLDecodeError):
        return None
    return doc


def _entry_problem(key: str, entry: object, scope: Scope) -> str | None:
    """Why one sheet entry is refused, or None. Names no value."""
    if key not in scope.keys:
        return "the sheet names a key that is not assigned to this tester"
    if not isinstance(entry, dict) or set(entry) - {"state", "finding_id"}:
        return "a sheet entry has a member it does not define"
    state, link = entry.get("state"), entry.get("finding_id")
    if type(state) is not str or state not in STATES:
        return "a sheet entry has a state outside the closed set"
    if (state == FAIL) != (link is not None):
        return "a fail needs exactly one finding link, and no other state has one"
    if link is not None and (type(link) is not str or link not in scope.linkable):
        return "a sheet link is not an accepted finding with a repro of this session"
    return None


def check_sheet(
    blob: bytes, scope: Scope, needles: Sequence[bytes], *, stored: bool = False
) -> dict[str, tuple[str, str]]:
    """Check one sheet and return its entries as `key -> (state, finding id or "")`.

    `stored` is a sheet the host wrote: it must also carry exactly the stamps of `scope`. A
    candidate carries none. The raw bytes get the needles scan last; no refusal-set lookup runs,
    because after the closed-set checks the sheet holds only members of closed sets.
    """
    if len(blob) > _limit():
        raise Refused("the results sheet is over its size limit")
    doc = _parse(blob)
    bad = None if doc is not None else "the results sheet is not valid TOML"
    if doc is not None:
        stamps = scope.stamps() if stored else {}
        table = doc.get("results")
        version = doc.get("schema_version")
        if set(doc) != _CANDIDATE | set(stamps):
            bad = "the results sheet has a member it does not define, or lacks one"
        elif type(version) is not int or version != SCHEMA_VERSION:
            bad = "schema_version must be the integer 1"
        elif any(doc[k] != v for k, v in stamps.items()):
            bad = "the sheet stamps are not those of its session"
        elif not isinstance(table, dict):
            bad = "results must be a table"
        else:
            for key, entry in table.items():
                bad = bad or _entry_problem(key, entry, scope)
    if bad is None:
        assert doc is not None
        for text in decodings(blob):
            if hits(text.encode("utf-8"), needles):
                bad = "the results sheet holds a needle"
        if hits(blob, needles):
            bad = "the results sheet holds a needle"
    if bad is not None:
        raise Refused(bad)
    assert doc is not None  # `bad` is set whenever the document did not parse
    entries: dict[str, dict[str, str]] = doc["results"]  # type: ignore[assignment]
    return {k: (e["state"], e.get("finding_id", "")) for k, e in entries.items()}


def _entry_lines(entries: Mapping[str, tuple[str, str]]) -> list[str]:
    """The `[results]` table: the one renderer of an entry, shared by a stored sheet and by a
    sheet the host builds itself (`candidate`)."""
    lines = ["[results]"]
    for key in sorted(entries):
        state, link = entries[key]
        body = f'state = "{state}"' + (f", finding_id = {json.dumps(link)}" if link else "")
        lines.append(f"{json.dumps(key)} = {{ {body} }}")
    return lines


def candidate(entries: Mapping[str, tuple[str, str]]) -> bytes:
    """A sheet as a tester hands it in: the version and the entries, no stamps."""
    lines = [f"schema_version = {SCHEMA_VERSION}", *_entry_lines(entries)]
    return ("\n".join(lines) + "\n").encode("utf-8")


def render(entries: Mapping[str, tuple[str, str]], scope: Scope) -> bytes:
    """The stored sheet: fresh TOML from checked fields only, so candidate comments never stay."""
    lines = [f"schema_version = {SCHEMA_VERSION}"]
    lines += [f"{k} = {json.dumps(v)}" for k, v in scope.stamps().items()]
    lines += _entry_lines(entries)
    return ("\n".join(lines) + "\n").encode("utf-8")


def write(root: Path, pass_id: str, blob: bytes, scope: Scope, needles: Sequence[bytes]) -> Path:
    """Store one checked sheet as `root/<pass>/results/<id>.results.toml`, create-once.

    The one place a sheet is stored. `root` is the findings folder.
    """
    entries = check_sheet(blob, scope, needles)
    target = Path(root) / pass_id / FOLDER / f"{scope.ident}{submission.RESULTS_SUFFIX}"
    io.publish_private_once(target, render(entries, scope))
    return target


def read_stored(blob: bytes, scope: Scope, needles: Sequence[bytes]) -> dict[str, tuple[str, str]]:
    """A stored sheet, checked again with the same function and its stamps."""
    return check_sheet(blob, scope, needles, stored=True)


def stored_sheets(
    folder: Path, needles: Sequence[bytes], scope_of: Callable[[str], Scope] | None
) -> dict[str, list[dict[str, tuple[str, str]]]]:
    """Every stored sheet of a pass folder, checked again by `read_stored`, grouped by tester.

    `scope_of` resolves a sheet id to its trusted scope (its unique saved owner). A pass that holds
    a sheet and has no resolver is refused: a sheet is never read on trust."""
    found: dict[str, list[dict[str, tuple[str, str]]]] = {}
    for p in sorted((folder / FOLDER).glob(f"*{submission.RESULTS_SUFFIX}")):
        parts = submission.split_name(p.name)
        if parts is None or parts[1] != submission.RESULTS_SUFFIX or scope_of is None:
            raise Refused("a stored results sheet cannot be checked")
        scope = scope_of(parts[0])
        found.setdefault(scope.tester, []).append(read_stored(p.read_bytes(), scope, needles))
    return found


# The pass record ------------------------------------------------------------------------------


def _worst(states: Sequence[str]) -> str:
    return min(states, key=WORST_FIRST.index) if states else NOT_RUN


def coverage_lines(
    assignments: Mapping[str, Mapping[str, object]],
    sheets: Mapping[str, Sequence[Mapping[str, tuple[str, str]]]],
) -> list[str]:
    """The coverage section: for each assigned tester, every assigned key with its effective state.

    `assignments` are the saved ones (every group of the pass, even one with no sheet) and `sheets`
    maps a tester id to its checked sheets. The effective state of a key is the worst state any
    sheet reports for it, and a key no sheet names is `not-run`.
    """
    lines: list[str] = []
    for tester in sorted(assignments):
        saved = assignments[tester]
        keys = [str(k) for k in saved.get("checks", ()) or saved.get("pages", ())]  # type: ignore[attr-defined]
        if not keys:
            continue
        label = str(saved.get("checklist_group") or saved.get("group"))
        effective = {k: _worst([s[k][0] for s in sheets.get(tester, ()) if k in s]) for k in keys}
        counts = ", ".join(f"{n} {s}" for s in STATES if (n := list(effective.values()).count(s)))
        lines += [f"Coverage {label} ({tester}): {counts}", "", "| Key | State |", "|---|---|"]
        lines += [f"| {k} | {effective[k]} |" for k in keys]
        lines.append("")
    return lines


def render_pass_record(
    pass_id: str,
    found: Sequence[Mapping[str, object]],
    verdicts: Mapping[str, str],
    timing_ids: frozenset[str],
    event_counts: Mapping[str, int],
    coverage: Sequence[str] = (),
) -> str:
    """The text of the pass record: findings table, timing notes, coverage and event counts."""
    rows = [
        f"| {r['id']} | {r['kind']} | {r['group']} | {r.get('proposed_tier', '-')} "
        f"| {verdicts[str(r['id'])]} |"
        for r in found
    ]
    body = [f"# QA-BETA pass {pass_id}", "", f"Findings: {len(found)}", ""]
    if rows:
        body += [
            "| Id | Kind | Group | Proposed tier | Triage |",
            "|---|---|---|---|---|",
            *rows,
            "",
        ]
    timing = [
        f"| {r['id']} | {r['route']} | {r['tier']} | {r['wall_seconds']} | {r['peak_rss_mib']} "
        f"| {str(r['felt_slow']).lower()} |"
        for r in found
        if str(r["id"]) in timing_ids
    ]
    if timing:
        body += ["Timing notes (never pass or fail):", ""]
        body += ["| Id | Route | Tier | Wall seconds | Peak RSS MiB | Felt slow |"]
        body += ["|---|---|---|---|---|---|", *timing, ""]
    body += list(coverage)
    if event_counts:
        body += ["Events:", "", "| Event | Count |", "|---|---|"]
        body += [f"| {name} | {total} |" for name, total in sorted(event_counts.items())]
    return "\n".join(body) + "\n"
