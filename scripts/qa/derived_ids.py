"""The one place that builds an id from a tester name (QA-BETA S3a).

Three things are derived from a tester id, and each is built here and nowhere else:

    issued id    `<tester>-<12 hex>`            a finding or workflow-candidate id
    event id     `<tester>-<event>-<n>`         one harness event record (`n` is at most 9999)
    container    `qa-<pass>-<tester>-<session>` the sandbox container name

`TESTER_ID_MAX` is computed from the longest suffix this module can produce, so every issued id
and every event id fits the id grammar (`submission.ID_MAX`) by construction. A tester id is
checked against it when it is made (pass setup, the launcher, `findings.write`); a record that is
already stored is read under the older, looser tester grammar and is never refused for its length.
A sentry (`tests/unit/qa/test_derived_ids.py`) fails when another module builds such an id.
"""

from __future__ import annotations

import re

from scripts.qa import submission

ISSUED_HEX_BYTES = 6  # an issued id ends in this many random bytes, in hex
EVENT_COUNTER_MAX = 9999  # the most event records one tester can leave per event name
# The event names a launcher emits. `findings.EVENTS` is this set; an older launcher also wrote
# the names in `findings.READ_ONLY_EVENTS`, which are only read.
EVENTS = frozenset({"stall", "paused", "failed", "candidate-refused", "publish-hit"})

_ISSUED_SUFFIX = 1 + 2 * ISSUED_HEX_BYTES
_EVENT_SUFFIX = 1 + max(map(len, EVENTS)) + 1 + len(str(EVENT_COUNTER_MAX))
LONGEST_SUFFIX = max(_ISSUED_SUFFIX, _EVENT_SUFFIX)
TESTER_ID_MAX = submission.ID_MAX - LONGEST_SUFFIX
TESTER_ID = re.compile(rf"[a-z0-9][a-z0-9-]{{0,{TESTER_ID_MAX - 1}}}")


def issued_id(tester: str, token_hex: str) -> str:
    return f"{tester}-{token_hex}"


def event_id(tester: str, event: str, n: int) -> str:
    """The id of the `n`th record of one event; a name or a counter outside the bounds is refused."""
    if event not in EVENTS or not 1 <= n <= EVENT_COUNTER_MAX:
        raise ValueError("the event name or the event counter is out of range")
    return f"{tester}-{event}-{n}"


def owns(ident: str, tester: str) -> bool:
    """True when `ident` is scoped to `tester`: it starts with `<tester>-`."""
    return ident.startswith(f"{tester}-")


def container_name(pass_id: str, tester: str, session: str) -> str:
    return f"qa-{pass_id}-{tester}-{session}"
