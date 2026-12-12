"""Finding records: the host-side choke point for a tester's candidate, and the one publisher
(plan 5.6, 5.7).

The command line (`write`, `publish`) is `scripts/qa/findings_cli.py`; `python -m scripts.qa.findings`
still reaches it. A tester never runs this module: it submits with `qa-submit`, which checks structure
only. After the sandbox exits, the launcher passes each candidate to `write` (or `write_workflow`).
Every write path scans with `ScanInputs.load`: the needles, the refusal set and the agent token.

Every kind rule lives in one registry, `KINDS`: a record's required, optional and forbidden fields,
its repro policy and its triage destination. `EVENTS` is the registry of harness events, which are
not findings and have no kind (`write_event`). The id grammar, the submission types, the file
suffixes and the size limits come from `submission.py`.

`write` refuses a record that holds a needle or any scalar from the pass's refusal set, in any
field or attached artifact, and an id that holds marker text. The structural fields and the tester
come from the launcher's context file (`--context`, outside the tester's inbox); a candidate that
sets one is refused. An id must start with the tester's name. Nothing is written on a refusal. A
bundle (the artifacts and the record) is published under one exclusive per-id claim
(`io.exclusive_claim`): first a durable manifest of the complete artifact-name set, then the
artifacts, then the record as the commit marker. Two writers of one id take turns: the second
finds the record and loses. A retry after a kill must name exactly the manifest's set.

A `workflow-candidate` (persona P3) is one `<id>.workflow.yml` and no record. `write_workflow`
scans it the same way and stores it under `<pass>/workflows/`; it is never triaged.

`publish` is the only QA code that writes under `docs/records` or posts to Slack. It checks every
stored record with `check_stored` and sweeps the pass record and the Slack text first. A hit stops
publication, as does a finding with no verdict or a verdict with no finding. The pass record lists
the findings, a timing table, the coverage of each assigned group and the event counts.

Every refusal is a `Refused` with a fixed message that names the field and never the value. It is
raised outside any handler, so it has no `__cause__` and no `__context__` that could carry text.
"""

from __future__ import annotations

import datetime
import os
import re
import sys
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

if sys.version_info >= (3, 11):
    import tomllib
else:
    import tomli as tomllib

from scripts.qa import checklist, derived_ids, results, submission
from scripts.qa.corpus.manifest import load_manifest
from scripts.qa.io import AlreadyPublished, exclusive_claim, publish_or_same, publish_private_once
from scripts.qa.scan import ScanInputs as ScanInputs  # the one scan-input loader (plan 5.6)
from scripts.qa.scan import with_token as with_token
from scripts.qa.sweep import (
    RefusalSet,
    hits,
    require_input,
)
from scripts.qa.textio import (
    Refused,
    decodings,
    render,
    strings,
    unencodable,
)

# The engine ships no py.typed marker, so mypy cannot type this one import.
from decoy.distribution.targets import SUPPORTED_TARGETS  # type: ignore[import-untyped]

SCHEMA_VERSION = 1
# The one descriptor of a record's fields and their types. `KINDS` below says which of them each
# kind requires, may add or may not hold. The writer and the reader both validate through it, so
# they cannot drift. Policy for members it does not list: the writer refuses them (a tester may
# not invent fields), the reader accepts and drops them (a later minor version may add some).
FIELDS: dict[str, type] = {
    **dict.fromkeys(
        (
            "id", "kind", "layer", "persona", "group", "platform", "cli_version", "engine_version",
            "bundle_digest", "corpus_item", "command", "config", "expected", "actual", "doc",
            "signature", "proposed_tier", "coordinate", "route", "tier", "checklist_group",
        ),
        str,
    ),
    "exit": int,
    "wall_seconds": float,
    "peak_rss_mib": int,
    "felt_slow": bool,
}  # fmt: skip
# Typed fields with a range: (low, high, low is exclusive). A number is metadata, never text, so
# these skip the refusal-set lookup: a timing can equal a corpus number by chance.
RANGES: dict[str, tuple[int, int, bool]] = {
    "exit": (0, 255, False),
    "wall_seconds": (0, 86_400, True),
    "peak_rss_mib": (1, 1_048_576, False),
}
METRIC_FIELDS = ("wall_seconds", "peak_rss_mib", "felt_slow")
COMMON = (
    "id", "kind", "layer", "persona", "group", "platform", "cli_version", "engine_version",
    "bundle_digest", "command",
)  # fmt: skip
COMMON_OPTIONAL = ("proposed_tier", "checklist_group")
TRIAGE_DESTINATIONS = frozenset({"group-row", "docs-row", "timing-table"})
REPRO = "repro.sh"


@dataclass(frozen=True)
class FindingKind:
    """One kind of finding: its field rules, repro policy and where triage sends it.

    `required` and `optional` list the fields beyond `COMMON` and `COMMON_OPTIONAL`. A field in
    `forbidden` is refused with its own message; any other field outside both lists is refused as
    undefined. `repro` is `"required"` (a `repro.sh` artifact) or `"none"` (no artifact).
    """

    name: str
    required: tuple[str, ...]
    optional: tuple[str, ...]
    forbidden: tuple[str, ...]
    repro: str
    triage: str

    def schema(self, *, candidate: bool = False) -> Schema:
        """The descriptor for this kind. A candidate leaves out what the harness fills."""
        optional = {*self.optional, *COMMON_OPTIONAL}
        names = [*COMMON, *self.required, *optional]
        if candidate:
            names = [n for n in names if n not in CONTEXT_FIELDS]
        return Schema({n: FIELDS[n] for n in names}, frozenset(optional & set(names)))


KINDS: dict[str, FindingKind] = {
    k.name: k
    for k in (
        FindingKind(
            "bug",
            required=("corpus_item", "config", "expected", "actual", "exit", "signature"),
            optional=("coordinate", "route", "tier"),
            forbidden=METRIC_FIELDS,
            repro="required",
            triage="group-row",
        ),
        FindingKind(
            "usability",
            required=("actual", "expected"),
            optional=("corpus_item", "config", "exit", "route", "tier"),
            forbidden=("signature", *METRIC_FIELDS),
            repro="none",
            triage="group-row",
        ),
        FindingKind(
            "docs",
            required=("doc", "actual"),
            optional=("corpus_item", "config"),
            forbidden=("signature", "exit", *METRIC_FIELDS),
            repro="none",
            triage="docs-row",
        ),
        FindingKind(
            "performance",
            required=("route", "tier", "wall_seconds", "peak_rss_mib", "felt_slow"),
            optional=("corpus_item", "config", "actual"),
            forbidden=("signature", "expected"),
            repro="none",
            triage="timing-table",
        ),
    )
}
# Harness and process events are not findings and have no kind. An event record holds the event
# name, the tester, the lifecycle step and a count, never narrative text.
EVENTS = derived_ids.EVENTS
# Events an earlier launcher wrote: no longer emitted, but a pass that holds one still publishes.
READ_ONLY_EVENTS = frozenset({"export-failed", "recovery-blocked"})
EVENT_FIELDS: dict[str, type] = {"event": str, "tester": str, "step": str, "count": int}
MAX_EVENT_COUNT = 1_000_000


# Each grammar is defined once and the structural registry points at it. The id grammar is the
# submission descriptor's, so the sandbox and the host cannot disagree.
ID_PATTERN = submission.ID_PATTERN
VERSION_PATTERN = r"[0-9]+\.[0-9]+\.[0-9]+(?:(?:a|b|rc)[0-9]+)?(?:[-+.][0-9A-Za-z.-]{1,31})?"
ID = submission.ID
VERSION = re.compile(VERSION_PATTERN)
LAYER = re.compile(r"L[1-4]")
PERSONA = re.compile(r"|P[1-9][0-9]?")
DIGEST = re.compile(r"sha256:[0-9a-f]{2,64}")
TIERS = frozenset({"V1", "V2-LOG"})
SIZE_TIERS = frozenset({"S", "M", "L"})
# The route enumeration (plan 15.2.2). A performance note's route is one of these labels, so a
# pasted line or a table separator can never reach the pass record's Markdown.
ROUTES = frozenset(
    ("pandas", "native", "chunked", "out-of-core", "subset-on", "subset-off", "bundle-linux-x86-64")
)
STEP = re.compile(r"[a-z][a-z0-9-]{0,31}")


def _corpus_ids() -> frozenset[str]:
    """The closed vocabulary of `corpus_item`: the ids in the corpus manifest."""
    return frozenset(item.id for item in load_manifest(MANIFEST))


def _groups() -> frozenset[str]:
    """The closed vocabulary of `group`: the roadmap's group keys, one file each under
    `docs/roadmap/groups/`."""
    return frozenset(p.stem for p in GROUPS_DIR.glob("*.md"))


def _fits(rx: re.Pattern[str]) -> Callable[[str], bool]:
    return lambda value: rx.fullmatch(value) is not None


# Harness-filled structural fields: typed metadata like the plan's metric fields. They come from
# the trusted `HarnessContext`, never from the tester's candidate (a candidate that holds one is
# refused). Each has a strict grammar or a closed vocabulary, is refused when it does not fit, and
# then skips the refusal-set lookup, because a version such as `1.0.0` would otherwise collide with
# a corpus value `0`. The needles scan still runs on every one. `proposed_tier` is the one tester
# field here: a two-word vocabulary. Free text (`command`, `config`, `expected`, `actual`, `repro`,
# `coordinate`) and the tester-chosen `id` keep the full lookup.
STRUCTURAL: dict[str, Callable[[str], bool]] = {
    "layer": _fits(LAYER),
    "persona": _fits(PERSONA),
    "group": lambda value: value in _groups(),
    "platform": lambda value: value in SUPPORTED_TARGETS,
    "cli_version": _fits(VERSION),
    "engine_version": _fits(VERSION),
    "bundle_digest": _fits(DIGEST),
    "proposed_tier": lambda value: value in TIERS,
    "kind": lambda value: value in KINDS,
    "tier": lambda value: value in SIZE_TIERS,
    "route": lambda value: value in ROUTES,
    "corpus_item": lambda value: value in _corpus_ids(),
    "checklist_group": lambda value: value in checklist.prefixes(),
}
CONTEXT_FIELDS = (
    "layer", "persona", "group", "platform", "cli_version", "engine_version", "bundle_digest",
    "corpus_item", "checklist_group",
)  # fmt: skip
# `corpus_item` is optional for some kinds, so the launcher sets it only when it has one.
# `checklist_group` is set for layer L1 only (`checklist_problem`).
CONTEXT_OPTIONAL = frozenset({"corpus_item", "checklist_group"})
# The invariants of `scripts/qa/invariants/`, one module each. A finding may cite one as its source.
INVARIANT_IDS = frozenset(f"I{n}" for n in range(1, 8))
DOC_REF = re.compile(r"(docs/[A-Za-z0-9_./-]+):([1-9][0-9]*)")
# The pass folder keeps a read-only copy of the public docs the testers read. A `doc` reference
# is checked against it, so a line that exists in a checkout but not in the copy is refused.
DOCS_SNAPSHOT = "docs-snapshot"
# The triager's vocabulary. A tester never writes a verdict on their own finding.
TRIAGE = ("confirmed", "not-reproduced", "duplicate", "v1", "v2-log", "docs-only")
# The verdict file's descriptor. A verdict is written and read through it, as a record is.
VERDICT_FIELDS: dict[str, type] = {"id": str, "triage": str}
COORDINATE = re.compile(r"[a-z0-9][a-z0-9/-]{0,63}")
PASS_ID = re.compile(r"[a-z0-9][a-z0-9-]{0,63}")
TESTER_ID = derived_ids.TESTER_ID  # a new tester id: every id derived from it fits the grammar
CORPUS_COPY = "corpus"  # `<pass>/corpus/<item>/`: the verified copy of each item, the only mount
MARKER_PREFIX = "qamark"
RECORDS = Path(__file__).resolve().parents[2] / "docs/records"
MANIFEST = Path(__file__).resolve().parents[2] / "docs/qa/corpus/manifest.toml"
GROUPS_DIR = Path(__file__).resolve().parents[2] / "docs/roadmap/groups"


class ReaderError(ValueError):
    """A stored record is malformed or from another major version."""


def _guard(text: str, where: str, needles: Sequence[bytes], refusal: RefusalSet | None) -> None:
    if unencodable(text):
        raise Refused(f"{where} is not valid text")
    if hits(text.encode("utf-8"), needles) or (refusal is not None and refusal.found_in(text)):
        raise Refused(f"{where} holds a needle or a scalar from the input")


class _Invalid(ValueError):
    """Internal: the descriptor check failed. Wrapped as `Refused` or `ReaderError`."""


@dataclass(frozen=True)
class Schema:
    """One descriptor for a stored file: the writer and the reader both check through it."""

    fields: Mapping[str, type]
    optional: frozenset[str] = frozenset()

    def check(self, doc: Mapping[str, object], *, reading: bool) -> None:
        version = doc.get("schema_version")
        if version is None and not reading:
            pass  # the writer stamps the version itself
        elif type(version) is not int or version != SCHEMA_VERSION:
            raise _Invalid("schema_version must be the integer 1")
        for name, kind in self.fields.items():
            if name not in doc:
                if name not in self.optional:
                    raise _Invalid(f"{name} is missing")
            elif type(doc[name]) is not kind:
                raise _Invalid(f"{name} has the wrong type")
        if not reading and set(doc) - set(self.fields) - {"schema_version"}:
            raise _Invalid("the record has a field the template does not define")


VERDICT = Schema(VERDICT_FIELDS)
EVENT = Schema(EVENT_FIELDS)
CONTEXT = Schema({"tester": str, **dict.fromkeys(CONTEXT_FIELDS, str)}, CONTEXT_OPTIONAL)


@dataclass(frozen=True)
class HarnessContext:
    """What the launcher knows about a finding, from a file outside the tester's inbox.

    It fills the record's structural fields and its id prefix. The tester's candidate may not set
    any of them, so a value from the tester's data can never reach a field that skips the
    refusal-set lookup.
    """

    tester: str
    layer: str
    persona: str
    group: str
    platform: str
    cli_version: str
    engine_version: str
    bundle_digest: str
    corpus_item: str = ""
    checklist_group: str = ""

    def fields(self) -> dict[str, object]:
        """The fields the harness sets: `corpus_item` only when the launcher has one."""
        return {
            name: getattr(self, name)
            for name in CONTEXT_FIELDS
            if name not in CONTEXT_OPTIONAL or getattr(self, name)
        }

    def dumps(self) -> bytes:
        return _render({"tester": self.tester, **self.fields()})


def _kind_of(doc: Mapping[str, object]) -> FindingKind:
    kind = doc.get("kind")
    spec = KINDS.get(kind) if type(kind) is str else None
    if spec is None:
        raise _Invalid("kind is not a known kind")
    return spec


def _in_range(name: str, value: float) -> bool:
    low, high, low_exclusive = RANGES[name]
    return (low < value if low_exclusive else low <= value) and value <= high


def checklist_problem(doc: Mapping[str, object], *, reading: bool = False) -> str | None:
    """The one rule for `checklist_group`: layer L1 has one that maps to the record's group, any
    other layer has none. A stored record read back may lack it (a pass from before the field)."""
    group = doc.get("checklist_group")
    if doc.get("layer") != "L1":
        return "checklist_group is only for layer L1" if group is not None else None
    if group is None:
        return None if reading else "checklist_group is missing for layer L1"
    if checklist.roadmap_of(str(group)) != doc.get("group"):
        return "checklist_group does not map to the group"
    return None


def context_problem(context: HarnessContext) -> str | None:
    """Why a launcher context is refused, or None. Every structural value fits its registry and
    the checklist group agrees with the layer and the roadmap group (checked before a session)."""
    fields = context.fields()
    for name, value in fields.items():
        if not STRUCTURAL[name](str(value)):
            return f"the context has a value the registry refuses: {name}"
    return checklist_problem(fields)


def docs_page(docs: Path | None, name: str) -> Path | None:
    """The file of page `name` (`docs/<path>`) in the pass docs copy, or None when there is no
    such regular file. The path must fit the grammar and may not climb out of the copy."""
    if docs is None or re.fullmatch(r"docs/[A-Za-z0-9_./-]+", name) is None:
        return None
    parts = name.split("/")[1:]
    if any(p in ("", ".", "..") for p in parts):
        return None
    page = Path(docs).joinpath(*parts)
    return page if page.is_file() and not page.is_symlink() else None


def doc_ref_ok(value: str, docs: Path | None) -> bool:
    """True for an invariant id, or `docs/<page>:<line>` where the page is in the pass docs copy
    and has that line (counting from one). The whole string must match."""
    if value in INVARIANT_IDS:
        return True
    found = DOC_REF.fullmatch(value)
    page = docs_page(docs, found.group(1)) if found else None
    if found is None or page is None:
        return False
    try:
        return int(found.group(2)) <= len(page.read_text(encoding="utf-8").splitlines())
    except (OSError, UnicodeDecodeError):
        return False


def _validate(doc: Mapping[str, object], *, reading: bool, tester: str | None = None) -> None:
    spec = _kind_of(doc)
    for name in spec.forbidden:
        if name in doc:
            raise _Invalid(f"{name} is not allowed for this kind")
    spec.schema().check(doc, reading=reading)
    for name, fits in STRUCTURAL.items():
        if name in doc and not fits(str(doc[name])):
            raise _Invalid(f"{name} does not fit its grammar")
    for name in RANGES:
        if name in doc and not _in_range(name, doc[name]):  # type: ignore[arg-type]
            raise _Invalid(f"{name} is out of range")
    problem = checklist_problem(doc, reading=reading)
    if problem is not None:
        raise _Invalid(problem)
    ident = str(doc["id"])
    if ID.fullmatch(ident) is None or (tester is not None and not derived_ids.owns(ident, tester)):
        raise _Invalid("id is not a tester-scoped id")
    for name in ("id", "coordinate"):
        if MARKER_PREFIX in str(doc.get(name, "")).lower():
            raise _Invalid(f"{name} holds marker text")
    if "coordinate" in doc and COORDINATE.fullmatch(str(doc["coordinate"])) is None:
        raise _Invalid("coordinate is not an opaque id")


def _validate_verdict(doc: Mapping[str, object], *, reading: bool) -> None:
    VERDICT.check(doc, reading=reading)
    if ID.fullmatch(str(doc["id"])) is None or doc["triage"] not in TRIAGE:
        raise _Invalid("a verdict needs a finding id and a word from the triage vocabulary")


def _validate_event(doc: Mapping[str, object], *, reading: bool) -> None:
    EVENT.check(doc, reading=reading)
    count = doc["count"]
    if (
        doc["event"] not in EVENTS | (READ_ONLY_EVENTS if reading else frozenset())
        or STEP.fullmatch(str(doc["step"])) is None
        or (TESTER_ID if not reading else PASS_ID).fullmatch(str(doc["tester"])) is None
        or not isinstance(count, int)
        or not 0 <= count <= MAX_EVENT_COUNT
    ):
        raise _Invalid("an event needs a registered name, a step, a tester and a small count")


def _render(doc: Mapping[str, object]) -> bytes:
    return render(doc, SCHEMA_VERSION)


def _check_record(record: Mapping[str, object], tester: str | None, reading: bool = False) -> None:
    bad = None
    try:
        _validate(record, reading=reading, tester=tester)
    except _Invalid as exc:
        bad = str(exc)
    if bad is not None:  # raised outside the handler so no __context__ rides along
        raise Refused(bad)


def check_record(
    record: Mapping[str, object],
    needles: Sequence[bytes],
    refusal: RefusalSet | None,
    docs: Path | None,
    *,
    tester: str | None = None,
    reading: bool = False,
) -> None:
    """The one per-field guard: `write` runs it before it stores, `check_stored` on each stored
    record (`reading`: an older L1 record may lack `checklist_group`)."""
    _check_record(record, tester, reading)
    if "doc" in record and not doc_ref_ok(str(record["doc"]), docs):
        raise Refused("doc is not an invariant id or a page and line of the pass docs")
    for name, value in record.items():
        for text in strings(value):
            # Structural fields passed their grammar above; only free text gets the scalar lookup.
            # A reference that matches the doc rule is metadata like a version: needles only.
            plain = name in STRUCTURAL or (name in ("doc", "expected") and doc_ref_ok(text, docs))
            _guard(text, name, needles, None if plain else refusal)


def scan_blob(name: str, blob: bytes, needles: Sequence[bytes], refusal: RefusalSet | None) -> None:
    """One submitted file, however it is encoded: needles on the raw bytes, then each reading."""
    # Needles are matched on the raw bytes, so a non-UTF-8 needle is still found; each text
    # reading (UTF-8, UTF-16) is then checked for needles and scalars too.
    for text in decodings(blob):
        _guard(text, name, needles, refusal)
    if hits(blob, needles):
        raise Refused(f"{name} holds a needle or a scalar from the input")


def _check_files(ident: str, sizes: Mapping[str, int]) -> submission.SubmissionType:
    bad = None
    try:
        return submission.check_files(ident, sizes)
    except submission.SubmissionError as exc:
        bad = str(exc)
    raise Refused(bad)  # outside the handler: no __context__


def write(
    root: Path,
    pass_id: str,
    candidate: Mapping[str, object],
    needles: Sequence[bytes],
    refusal: RefusalSet | None,
    *,
    context: HarnessContext,
    artifacts: Mapping[str, bytes] | None = None,
    expected_id: str | None = None,
    docs: Path | None = None,
    before_commit: Callable[[], None] | None = None,
) -> Path:
    """Publish `root/<pass>/<id>.toml`, then its `repro.sh` artifact as `<id>.repro.sh`.

    The record is the tester's `candidate` plus the structural fields from `context`. The kind
    decides whether `repro.sh` is required (`bug`) or not allowed. `needles` should already hold
    the subscription token (`with_token`). A record whose id is not `expected_id`, the id issued
    for the file it came from, is refused: no publishing under an id the tester was not given.
    `docs` is the pass's docs copy (`DOCS_SNAPSHOT`); without it no page reference can match.
    """
    artifacts = artifacts or {}
    if PASS_ID.fullmatch(pass_id) is None or TESTER_ID.fullmatch(context.tester) is None:
        raise Refused("the pass id or the tester is not valid")
    require_input(needles, refusal)  # an empty input set would let everything through
    if set(candidate) & set(CONTEXT_FIELDS):
        raise Refused("the candidate sets a field that only the harness sets")
    record = {**candidate, **context.fields()}
    check_record(record, needles, refusal, docs, tester=context.tester)
    if expected_id is not None and record["id"] != expected_id:
        raise Refused("the record id is not the issued id of its file")
    spec = KINDS[str(record["kind"])]
    if (spec.repro == "required") != (REPRO in artifacts) or set(artifacts) - {REPRO}:
        raise Refused("the artifacts do not match the kind's repro policy")
    ident = str(record["id"])
    rendered = _render(record)
    _check_files(
        ident,
        {f"{ident}{submission.RECORD_SUFFIX}": len(rendered)}
        | {f"{ident}.{name}": len(blob) for name, blob in artifacts.items()},
    )
    for name, blob in artifacts.items():
        scan_blob(f"artifact {name}", blob, needles, refusal)
    target = Path(root) / pass_id / f"{ident}.toml"
    prefix = f"{ident}."
    if before_commit is not None:
        before_commit()  # a refusal here leaves nothing stored
    with exclusive_claim(target):
        # The record is the commit marker: an id that has one is used for good, whoever wrote it.
        if os.path.lexists(target):
            raise AlreadyPublished(f"already exists: {target}")
        # The complete artifact-name set is published first and fixed for the id. A retry after a
        # kill must name exactly the same set, so a record can never commit with files missing,
        # and another writer's names are refused. The dot-led name cannot be an artifact's.
        names = "".join(f"{n}\n" for n in sorted(artifacts)).encode("utf-8")
        mismatch = False
        try:
            publish_or_same(target.with_name(f".{ident}.bundle"), names)
        except AlreadyPublished:
            mismatch = True
        if mismatch:
            raise Refused("an unfinished write of this id named other artifacts")
        for name, blob in artifacts.items():
            publish_or_same(target.with_name(f"{prefix}{name}"), blob)
        publish_private_once(target, rendered)
    return target


def write_workflow(
    root: Path,
    pass_id: str,
    ident: str,
    tester: str,
    blob: bytes,
    needles: Sequence[bytes],
    refusal: RefusalSet | None,
) -> Path:
    """Publish a `workflow-candidate` (persona P3) as `root/<pass>/workflows/<id>.workflow.yml`.

    It is one file with no record, so it is never a finding and never triaged. It is scanned like
    any other submitted file. `root` is the pass-run folder, not the findings folder.
    """
    if PASS_ID.fullmatch(pass_id) is None or TESTER_ID.fullmatch(tester) is None:
        raise Refused("the pass id or the tester is not valid")
    require_input(needles, refusal)
    name = f"{ident}{submission.WORKFLOW_SUFFIX}"
    if not blob or not derived_ids.owns(ident, tester) or MARKER_PREFIX in ident.lower():
        raise Refused("id is not a tester-scoped id, or the workflow is empty")
    if _check_files(ident, {name: len(blob)}).name != submission.WORKFLOW_CANDIDATE:
        raise Refused("the file is not a workflow candidate")
    scan_blob("workflow", blob, needles, refusal)
    target = Path(root) / pass_id / "workflows" / name
    publish_private_once(target, blob)
    return target


def write_event(
    root: Path, pass_id: str, event_id: str, event: str, tester: str, step: str, count: int
) -> Path:
    """A harness or process event as `root/<pass>/events/<event-id>.toml`, create-once.

    An event holds a name from `EVENTS`, the tester, the lifecycle step and a count. Every field
    has a closed vocabulary or a grammar, so the record can hold no narrative text and needs no
    scan. The pass record lists event counts; triage never files an event as a product row.
    """
    doc = {"event": event, "tester": tester, "step": step, "count": count}
    bad = None
    try:
        _validate_event(doc, reading=False)
    except _Invalid as exc:
        bad = str(exc)
    if bad is None and (
        PASS_ID.fullmatch(pass_id) is None
        or ID.fullmatch(event_id) is None
        or not derived_ids.owns(event_id, tester)
    ):
        bad = "the pass id or the event id is not valid"
    if bad is not None:
        raise Refused(bad)
    target = Path(root) / pass_id / "events" / f"{event_id}.toml"
    publish_private_once(target, _render(doc))
    return target


def write_triage(root: Path, pass_id: str, finding_id: str, verdict: str) -> Path:
    """The triager's verdict as `<id>.triage.toml`: one fixed word, create-once, for a finding
    that exists. A verdict with no finding is an orphan and is refused."""
    doc = {"id": finding_id, "triage": verdict}
    bad = None
    try:
        _validate_verdict(doc, reading=False)
    except _Invalid as exc:
        bad = str(exc)
    if bad is not None or PASS_ID.fullmatch(pass_id) is None:
        raise Refused(bad or "the pass id is not valid")
    folder = Path(root) / pass_id
    if not os.path.isfile(folder / f"{finding_id}.toml"):
        raise Refused("there is no finding record for this verdict")
    target = folder / f"{finding_id}.triage.toml"
    publish_private_once(target, _render(doc))
    return target


def _read(text: str, check: Callable[[dict[str, object]], None]) -> dict[str, object]:
    try:
        doc = tomllib.loads(text)
    except tomllib.TOMLDecodeError:
        doc = None
    if doc is None:
        raise ReaderError("not valid TOML")
    bad = None
    try:
        check(doc)
    except _Invalid as exc:
        bad = str(exc)
    if bad is not None:
        raise ReaderError(bad)
    return doc


def read_candidate(text: str) -> dict[str, object]:
    """The tester's file, without the structural fields the harness adds (one fails as undefined)."""
    return _read(text, lambda d: _kind_of(d).schema(candidate=True).check(d, reading=False))


CONTEXT_KEYS = frozenset({"schema_version", "tester", *CONTEXT_FIELDS})


def context_from_doc(doc: Mapping[str, object]) -> HarnessContext:
    """The context members of a parsed file, checked: exact types, no member the context does not
    define. The session file calls this with its context members only."""
    bad = None
    try:
        CONTEXT.check(doc, reading=True)
        if set(doc) - CONTEXT_KEYS:
            raise _Invalid("the context has a field it does not define")
    except _Invalid as exc:
        bad = str(exc)
    if bad is not None:
        raise ReaderError(bad)
    return HarnessContext(**{k: str(doc[k]) for k in ("tester", *CONTEXT_FIELDS) if k in doc})  # type: ignore[arg-type]


def read_context(text: str) -> HarnessContext:
    """Strict reader for the launcher's context file: the same descriptor machinery as a record."""
    return context_from_doc(_read(text, lambda _doc: None))


def read_triage(text: str) -> dict[str, object]:
    """Strict reader for a verdict: version 1, exact types, a word from the vocabulary."""
    return _read(text, lambda d: _validate_verdict(d, reading=True))


def read_event(text: str) -> dict[str, object]:
    """Strict reader for an event record."""
    return _read(text, lambda d: _validate_event(d, reading=True))


def read_record(text: str) -> dict[str, object]:
    """Strict reader: version 1, exact types. An unknown extra member (a later writer) is accepted
    and dropped, so it can never reach a printer."""
    doc = _read(text, lambda d: _validate(d, reading=True))
    known = {"schema_version", *KINDS[str(doc["kind"])].schema().fields}
    return {name: value for name, value in doc.items() if name in known}


def check_stored(
    folder: Path,
    ident: str,
    needles: Sequence[bytes],
    refusal: RefusalSet | None,
    docs: Path | None,
) -> dict[str, object]:
    """The one check of a stored finding (`check`, `publish`): needles on the original bytes, the
    writer's field rules in reading form, its repro policy, sizes and artifact scan."""
    blob = (folder / f"{ident}.toml").read_bytes()
    scan_blob("record", blob, needles, None)
    record = read_record(blob.decode("utf-8", "replace"))
    if record["id"] != ident:
        raise ReaderError("a record's id does not match its file name")
    check_record(record, needles, refusal, docs, reading=True)
    repro = folder / f"{ident}.{REPRO}"
    if (KINDS[str(record["kind"])].repro == "required") != repro.is_file():
        raise Refused("the artifacts do not match the kind's repro policy")
    sizes = {f"{ident}{submission.RECORD_SUFFIX}": len(blob)}
    if repro.is_file():
        sizes[f"{ident}{submission.REPRO_SUFFIX}"] = repro.stat().st_size
        scan_blob(f"artifact {REPRO}", repro.read_bytes(), needles, refusal)
    _check_files(ident, sizes)
    return record


def publish(
    root: Path,
    pass_id: str,
    needles: Sequence[bytes],
    refusal: RefusalSet | None,
    *,
    records_dir: Path = RECORDS,
    notify: Callable[[str], None] | None = None,
    today: datetime.date | None = None,
    docs: Path | None = None,
    assignments: Mapping[str, Mapping[str, object]] | None = None,
    scope_of: Callable[[str], results.Scope] | None = None,
) -> Path:
    """Write the pass record under `docs/records`, then send the Slack text (counts and ids).

    `assignments` add a coverage section; `scope_of` resolves each stored sheet to its owner."""
    if PASS_ID.fullmatch(pass_id) is None:
        raise Refused("the pass id is not valid")
    require_input(needles, refusal)
    folder = Path(root) / pass_id
    found = [
        check_stored(folder, p.stem, needles, refusal, docs)
        for p in sorted(folder.glob("*.toml"))
        if ID.fullmatch(p.stem)
    ]
    verdicts = {}
    for p in sorted(folder.glob("*.triage.toml")):
        doc = read_triage(p.read_text(encoding="utf-8"))
        if doc["id"] != p.name.removesuffix(".triage.toml"):
            raise ReaderError("a verdict's id does not match its file name")
        verdicts[str(doc["id"])] = str(doc["triage"])
    ids = {str(r["id"]) for r in found}
    if set(verdicts) - ids:
        raise Refused("a verdict has no finding record")
    if ids - set(verdicts):
        raise Refused("some findings are not triaged yet; publish after triage")
    sheets = results.stored_sheets(folder, needles, scope_of)
    coverage = results.coverage_lines(assignments, sheets) if assignments is not None else []
    timing = frozenset(
        str(r["id"]) for r in found if KINDS[str(r["kind"])].triage == "timing-table"
    )
    record_text = results.render_pass_record(
        pass_id, found, verdicts, timing, _event_counts(folder / "events"), coverage
    )
    slack = f"QA-BETA pass {pass_id}: {len(found)} findings. Ids: " + ", ".join(
        str(r["id"]) for r in found
    )
    # Both texts hold only checked fields and counts (a corpus `1` would match a count): needles only.
    _guard(record_text, "the pass record", needles, None)
    _guard(slack, "the Slack text", needles, None)
    day = (today or datetime.date.today()).isoformat()
    target = Path(records_dir) / f"{day}-qa-beta-{pass_id}.md"
    publish_or_same(target, record_text.encode("utf-8"))  # a rerun finds it done
    if notify is not None:
        notify(slack)
    return target


def _event_counts(events: Path) -> dict[str, int]:
    """Total count per event name over the pass's event records."""
    counts: dict[str, int] = {}
    for p in sorted(events.glob("*.toml")) if events.is_dir() else ():
        doc = read_event(p.read_text(encoding="utf-8"))
        counts[str(doc["event"])] = counts.get(str(doc["event"]), 0) + int(doc["count"])  # type: ignore[call-overload]
    return counts


if __name__ == "__main__":
    from scripts.qa.findings_cli import main

    sys.exit(main())
