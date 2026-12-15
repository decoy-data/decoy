"""The one descriptor of a QA submission (plan 5.6): id grammar, types, file suffixes, size limits.

The tester image holds an exact copy of this file and of `io.py`, and the host imports the same
module, so the sandbox and the host cannot disagree about what a well-formed submission is. It
checks structure only: names and sizes. It knows no needle, no refusal set and no token. Standard
library only, because the image has nothing else.

Each issued id is used by one submission type:

- `finding`: `<id>.toml` (the record) and optionally `<id>.repro.sh`.
- `workflow-candidate` (persona P3 only): `<id>.workflow.yml` and nothing else. It has no record,
  is never stored with findings and is never triaged.
- `check-results` (checklist and doc-walk testers): `<id>.results.toml` and nothing else. One results
  sheet at the end of a session: a state for each check or page. It is not a finding.

Every refusal is a `SubmissionError` with a fixed message that never holds a file name.
"""

from __future__ import annotations

import re
from collections.abc import Collection, Mapping
from dataclasses import dataclass

KIB = 1024
ID_MAX = 64  # the longest finding, workflow or event id
ID_PATTERN = rf"[a-z0-9][a-z0-9-]{{2,{ID_MAX - 1}}}"
ID = re.compile(ID_PATTERN)

FINDING = "finding"
WORKFLOW_CANDIDATE = "workflow-candidate"
CHECK_RESULTS = "check-results"

RECORD_SUFFIX = ".toml"
REPRO_SUFFIX = ".repro.sh"
WORKFLOW_SUFFIX = ".workflow.yml"
RESULTS_SUFFIX = ".results.toml"


class SubmissionError(ValueError):
    """A submission does not fit its type. The message never names a file."""


@dataclass(frozen=True)
class SubmissionType:
    name: str
    required: str  # the suffix every submission of this type carries
    limits: Mapping[str, int]  # allowed suffix -> largest size in bytes


TYPES: dict[str, SubmissionType] = {
    FINDING: SubmissionType(
        FINDING, RECORD_SUFFIX, {RECORD_SUFFIX: 64 * KIB, REPRO_SUFFIX: 32 * KIB}
    ),
    WORKFLOW_CANDIDATE: SubmissionType(
        WORKFLOW_CANDIDATE, WORKFLOW_SUFFIX, {WORKFLOW_SUFFIX: 32 * KIB}
    ),
    CHECK_RESULTS: SubmissionType(CHECK_RESULTS, RESULTS_SUFFIX, {RESULTS_SUFFIX: 64 * KIB}),
}


def split_name(name: str) -> tuple[str, str] | None:
    """`<id><suffix>` as (id, suffix), or None when the name is not an issued-id grammar name.

    An id holds no dot, so the first dot starts the suffix. The suffix may be unknown to every
    type: callers decide, because an unknown suffix is a refusal and not a parse error.
    """
    ident, dot, rest = name.partition(".")
    if not dot or ID.fullmatch(ident) is None:
        return None
    return ident, f".{rest}"


def type_for(suffixes: Collection[str]) -> SubmissionType:
    """The one type whose required suffix is present and that allows every suffix given."""
    for kind in TYPES.values():
        if kind.required in suffixes and set(suffixes) <= set(kind.limits):
            return kind
    raise SubmissionError("the files do not form one submission type")


def check_files(ident: str, sizes: Mapping[str, int]) -> SubmissionType:
    """Check the files of one id: `sizes` maps each file name to its size in bytes.

    Returns the submission type. Refuses a name that is not `<id><suffix>` for this id, a suffix
    no type allows together with the others, a missing required file and a size over its limit
    (a file of exactly the limit is accepted).
    """
    if ID.fullmatch(ident) is None:
        raise SubmissionError("the id is not an issued-id grammar id")
    suffixes: dict[str, int] = {}
    for name, size in sizes.items():
        parts = split_name(name)
        if parts is None or parts[0] != ident:
            raise SubmissionError("a file name does not carry the submission id")
        if type(size) is not int or size < 0:
            raise SubmissionError("a file size is not valid")
        suffixes[parts[1]] = size
    kind = type_for(suffixes)
    for suffix, size in suffixes.items():
        if size > kind.limits[suffix]:
            raise SubmissionError("a file is over its size limit")
    return kind


def group_inbox(sizes: Mapping[str, int], issued: Collection[str]) -> dict[str, SubmissionType]:
    """Group a whole inbox (file name -> size) by id and check each group.

    Refuses a file whose id was not issued, a name outside the grammar and any group that is not
    one complete submission. Returns the type of each id. The launcher calls this on the exported
    inbox and `qa-submit` calls `check_files` on the one file it writes.
    """
    groups: dict[str, dict[str, int]] = {}
    for name, size in sizes.items():
        parts = split_name(name)
        if parts is None or parts[0] not in issued:
            raise SubmissionError("an inbox file does not belong to an issued id")
        groups.setdefault(parts[0], {})[name] = size
    return {ident: check_files(ident, files) for ident, files in groups.items()}
