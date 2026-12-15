"""The one loader of a pass's scan inputs (plan 5.6).

Every write path scans a submitted candidate against the same three inputs: the host-only needles
file, the refusal set and the subscription token as one more in-memory needle. The launcher's
intake, `findings write` and `findings publish` all load them here, so a path cannot leave one out.
This module sits below `findings.py` and `sandbox/`, which both import it.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from scripts.qa.sweep import NothingRead, RefusalSet, read_needles
from scripts.qa.textio import Refused


def with_token(needles: Sequence[bytes], token: str | bytes) -> tuple[bytes, ...]:
    """The pass needles plus the subscription token, as one in-memory needle.

    The token is a pass secret: it is checked in memory only and is never written to the needles
    file or the refusal set. An empty token would match nothing and read as clean, so it is refused.
    """
    blob = token.encode("utf-8") if isinstance(token, str) else bytes(token)
    blob = blob.strip()
    if not blob:
        raise Refused("the token needle is empty")
    return (*needles, blob)


def require_scannable(needles: Sequence[bytes], refusal: RefusalSet) -> None:
    """The pass invariant: real needles AND a non-empty refusal set. `init` checks it before it
    publishes a pass, and `ScanInputs.load` checks it again, so the two cannot disagree."""
    if not any(needles) or refusal.is_empty():
        raise NothingRead("the pass needles or the refusal set are empty: nothing to scan with")


@dataclass(frozen=True)
class ScanInputs:
    needles: tuple[bytes, ...]  # the pass needles, then the token
    refusal: RefusalSet

    @classmethod
    def load(cls, pass_dir: Path, token: str | bytes | None) -> ScanInputs:
        """Read `needles.txt` and `refusal.json` from the run pass folder and add the token.

        Empty needles or an empty refusal set are refused before the token is added: the token is
        one value, and it must not make a pass with nothing to scan against read as configured.
        """
        needles = read_needles((Path(pass_dir) / "needles.txt").read_text(encoding="utf-8"))
        refusal = RefusalSet.loads((Path(pass_dir) / "refusal.json").read_text(encoding="utf-8"))
        require_scannable(needles, refusal)
        # `None` is for a replay: it only judges, writes nothing and has no token file in its home.
        return cls(needles if token is None else with_token(needles, token), refusal)
