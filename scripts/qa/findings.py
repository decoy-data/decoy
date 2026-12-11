"""Finding records: the host-side choke point for a tester's candidate, and the one publisher
(plan 5.6, 5.7).

    python -m scripts.qa.findings write --root DIR --pass ID --pass-dir DIR --record R \
        --context C [--artifact repro.sh=PATH]
    python -m scripts.qa.findings publish --root DIR --pass ID --pass-dir DIR

`--root` is the findings store and `--pass-dir` is the run pass folder with `needles.txt` and
`refusal.json`. A tester never runs this module: it submits with `qa-submit`, which checks structure
only. After the sandbox exits, the launcher passes each candidate to `write` (or `write_workflow`).
Every write path scans with `ScanInputs.load`: the needles, the refusal set and the agent token.

Every kind rule lives in one registry, `KINDS`: a record's required, optional and forbidden fields,
its repro policy and its triage destination. `EVENTS` is the registry of harness events, which are
not findings and have no kind (`write_event`). The id grammar, the submission types, the file
suffixes and the size limits come from `submission.py`.

`write` refuses a record that holds a needle or any scalar from the pass's refusal set, in any
field or attached artifact, and an id that holds marker text. The structural fields (layer,
group, platform, versions, digest, corpus item) and the tester come from the launcher's context
file (`--context`, outside the tester's inbox); a candidate that sets one is refused. An id must
start with the tester's name, so two testers cannot collide. Nothing is written on a refusal. A
bundle (the artifacts and the record) is published under one exclusive per-id claim
(`io.exclusive_claim`): first a durable manifest of the complete artifact-name set, then the
artifacts, then the record as the commit marker. Two writers of one id take turns: the second
finds the record and loses. A retry after a kill must name exactly the manifest's set or it is
refused, so a record never commits with an artifact missing or beside another writer's files.

A `workflow-candidate` (persona P3) is one `<id>.workflow.yml` and no record. `write_workflow`
scans it the same way and stores it under `<pass>/workflows/`, outside the findings, and it is
never triaged.

`publish` is the only QA code that writes under `docs/records` or posts to Slack. It sweeps the
pass record and the Slack text first. A hit stops publication. It also refuses a pass whose
findings are not all triaged, and a triage record with no finding, so it can be run again after
triage and a pass record never commits an `untriaged` row. The pass record lists the findings, a
timing table for `performance` notes and the event counts.

Every refusal is a `Refused` with a fixed message that names the field and never the value. It is
raised outside any handler, so it has no `__cause__` and no `__context__` that could carry text.
"""

from __future__ import annotations

import argparse
import datetime
import os
import re
import subprocess
import sys
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

if sys.version_info >= (3, 11):
    import tomllib
else:
    import tomli as tomllib

from scripts.qa import submission, tokenfile
from scripts.qa.corpus.manifest import load_manifest
from scripts.qa.io import AlreadyPublished, exclusive_claim, publish_or_same, publish_private_once
from scripts.qa.scan import ScanInputs as ScanInputs  # the one scan-input loader (plan 5.6)
from scripts.qa.scan import with_token as with_token
from scripts.qa.sweep import (
    NothingRead,
    RefusalSet,
    RefusalSetError,
    hits,
    require_input,
)
from scripts.qa.textio import (
    Refused,
    decodings,
    read_inbox_file,
    render,
    strings,
    unencodable,
    utf8,
)

# The engine ships no py.typed marker, so mypy cannot type this one import.
from decoy.distribution.targets import SUPPORTED_TARGETS  # type: ignore[import-untyped]

SCHEMA_VERSION = 1
# The one descriptor of a record's fields and their types. `KINDS` below says which of them each
# kind requires, may add or may not hold. The writer and the reader both validate through it, so
# they cannot drift. Policy for members it does not list: the writer refuses them (a tester may
# not invent fields), the reader keeps them (a later minor version may add some).
FIELDS: dict[str, type] = {
    **dict.fromkeys(
        (
            "id", "kind", "layer", "persona", "group", "platform", "cli_version", "engine_version",
            "bundle_digest", "corpus_item", "command", "config", "expected", "actual", "doc",
            "signature", "proposed_tier", "coordinate", "route", "tier",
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
COMMON_OPTIONAL = ("proposed_tier",)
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
EVENTS = frozenset({"stall", "paused", "failed", "candidate-refused", "publish-hit"})
# Events an earlier launcher wrote. They are no longer emitted, but a pass that holds one still reads
# and publishes.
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
}
CONTEXT_FIELDS = (
    "layer", "persona", "group", "platform", "cli_version", "engine_version", "bundle_digest",
    "corpus_item",
)  # fmt: skip
# `corpus_item` is optional for some kinds, so the launcher sets it only when it has one.
CONTEXT_OPTIONAL = frozenset({"corpus_item"})
# The triager's vocabulary. A tester never writes a verdict on their own finding.
TRIAGE = ("confirmed", "not-reproduced", "duplicate", "v1", "v2-log", "docs-only")
# The verdict file's descriptor. A verdict is written and read through it, as a record is.
VERDICT_FIELDS: dict[str, type] = {"id": str, "triage": str}
COORDINATE = re.compile(r"[a-z0-9][a-z0-9/-]{0,63}")
PASS_ID = re.compile(r"[a-z0-9][a-z0-9-]{0,63}")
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
    ident = str(doc["id"])
    if ID.fullmatch(ident) is None or (tester is not None and not ident.startswith(f"{tester}-")):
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
        or PASS_ID.fullmatch(str(doc["tester"])) is None
        or not isinstance(count, int)
        or not 0 <= count <= MAX_EVENT_COUNT
    ):
        raise _Invalid("an event needs a registered name, a step, a tester and a small count")


def _render(doc: Mapping[str, object]) -> bytes:
    return render(doc, SCHEMA_VERSION)


def _check_record(record: Mapping[str, object], tester: str | None) -> None:
    bad = None
    try:
        _validate(record, reading=False, tester=tester)
    except _Invalid as exc:
        bad = str(exc)
    if bad is not None:  # raised outside the handler so no __context__ rides along
        raise Refused(bad)


def _scan_blob(
    name: str, blob: bytes, needles: Sequence[bytes], refusal: RefusalSet | None
) -> None:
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
) -> Path:
    """Publish `root/<pass>/<id>.toml`, then its `repro.sh` artifact as `<id>.repro.sh`.

    The record is the tester's `candidate` plus the structural fields from `context`. The kind
    decides whether `repro.sh` is required (`bug`) or not allowed. `needles` should already hold
    the subscription token (`with_token`). A record whose id is not `expected_id`, the id issued
    for the file it came from, is refused: no publishing under an id the tester was not given.
    """
    artifacts = artifacts or {}
    if PASS_ID.fullmatch(pass_id) is None or PASS_ID.fullmatch(context.tester) is None:
        raise Refused("the pass id or the tester is not valid")
    require_input(needles, refusal)  # an empty input set would let everything through
    if set(candidate) & set(CONTEXT_FIELDS):
        raise Refused("the candidate sets a field that only the harness sets")
    record = {**candidate, **context.fields()}
    _check_record(record, context.tester)
    if expected_id is not None and record["id"] != expected_id:
        raise Refused("the record id is not the issued id of its file")
    spec = KINDS[str(record["kind"])]
    if (spec.repro == "required") != (REPRO in artifacts) or set(artifacts) - {REPRO}:
        raise Refused("the artifacts do not match the kind's repro policy")
    for name, value in record.items():
        for text in strings(value):
            # Structural fields passed their grammar above; only free text gets the scalar lookup.
            _guard(text, name, needles, None if name in STRUCTURAL else refusal)
    ident = str(record["id"])
    rendered = _render(record)
    _check_files(
        ident,
        {f"{ident}{submission.RECORD_SUFFIX}": len(rendered)}
        | {f"{ident}.{name}": len(blob) for name, blob in artifacts.items()},
    )
    for name, blob in artifacts.items():
        _scan_blob(f"artifact {name}", blob, needles, refusal)
    target = Path(root) / pass_id / f"{ident}.toml"
    prefix = f"{ident}."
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
    if PASS_ID.fullmatch(pass_id) is None or PASS_ID.fullmatch(tester) is None:
        raise Refused("the pass id or the tester is not valid")
    require_input(needles, refusal)
    name = f"{ident}{submission.WORKFLOW_SUFFIX}"
    if not blob or not ident.startswith(f"{tester}-") or MARKER_PREFIX in ident.lower():
        raise Refused("id is not a tester-scoped id, or the workflow is empty")
    if _check_files(ident, {name: len(blob)}).name != submission.WORKFLOW_CANDIDATE:
        raise Refused("the file is not a workflow candidate")
    _scan_blob("workflow", blob, needles, refusal)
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
        or not event_id.startswith(f"{tester}-")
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
    """The tester's file: the record's fields without the structural ones, which the harness
    adds. A candidate that holds a structural field fails here, as an undefined field."""
    return _read(text, lambda d: _kind_of(d).schema(candidate=True).check(d, reading=False))


def read_context(text: str) -> HarnessContext:
    """Strict reader for the launcher's context file: the same descriptor machinery as a record."""
    doc = _read(text, lambda d: CONTEXT.check(d, reading=True))
    return HarnessContext(**{k: str(doc[k]) for k in ("tester", *CONTEXT_FIELDS) if k in doc})  # type: ignore[arg-type]


def read_triage(text: str) -> dict[str, object]:
    """Strict reader for a verdict: version 1, exact types, a word from the vocabulary."""
    return _read(text, lambda d: _validate_verdict(d, reading=True))


def read_event(text: str) -> dict[str, object]:
    """Strict reader for an event record."""
    return _read(text, lambda d: _validate_event(d, reading=True))


def read_record(text: str) -> dict[str, object]:
    """Strict reader: version 1 only, exact primitive types, unknown extra members allowed."""
    return _read(text, lambda d: _validate(d, reading=True))


def publish(
    root: Path,
    pass_id: str,
    needles: Sequence[bytes],
    refusal: RefusalSet | None,
    *,
    records_dir: Path = RECORDS,
    notify: Callable[[str], None] | None = None,
    today: datetime.date | None = None,
) -> Path:
    """Write the pass record under `docs/records`, then send the Slack text (counts and ids)."""
    if PASS_ID.fullmatch(pass_id) is None:
        raise Refused("the pass id is not valid")
    require_input(needles, refusal)
    folder = Path(root) / pass_id
    # Only `<id>.toml` is a record: an artifact or a verdict has a dot in its stem.
    found = []
    for p in sorted(folder.glob("*.toml")):
        if ID.fullmatch(p.stem):
            record = read_record(p.read_text(encoding="utf-8"))
            if record["id"] != p.stem:
                raise ReaderError("a record's id does not match its file name")
            if (
                KINDS[str(record["kind"])].repro == "required"
                and not (folder / f"{p.stem}.{REPRO}").is_file()
            ):
                raise Refused("a record is missing its repro artifact")
            found.append(record)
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
        if KINDS[str(r["kind"])].triage == "timing-table"
    ]
    if timing:
        body += ["Timing notes (never pass or fail):", ""]
        body += ["| Id | Route | Tier | Wall seconds | Peak RSS MiB | Felt slow |"]
        body += ["|---|---|---|---|---|---|", *timing, ""]
    counts = _event_counts(folder / "events")
    if counts:
        body += ["Events:", "", "| Event | Count |", "|---|---|"]
        body += [f"| {name} | {total} |" for name, total in sorted(counts.items())]
    record_text = "\n".join(body) + "\n"
    slack = f"QA-BETA pass {pass_id}: {len(found)} findings. Ids: " + ", ".join(
        str(r["id"]) for r in found
    )
    # Both texts hold only grammar-checked fields and counts, so a corpus number such as `1` would
    # collide with a count: needles only. Free text was checked when each record was written.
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
    write(args.root, args.pass_id, candidate, needles, refusal, context=context, artifacts=arts)
    return 0


if __name__ == "__main__":
    sys.exit(main())
