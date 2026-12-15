"""The identity of one L4 matrix case and the replay script that names it (plan 4.6).

A case id is one letter-prefixed token with no separator, derived from the pinned run list, the
bundle, the corpus revision, the seed and the cell position. `g` marks a generate case (it takes no
corpus input) and `m` a mask case. The host stamps the id on an L4 bug record and renders the repro
script from one literal template, so the only variable text in the script is a validated id.
Standard library only: `findings.py` imports this module, so it must not import `findings.py`.
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Mapping

CASE_ID = re.compile(r"[gm][0-9a-f]{16}")
# The `corpus_item` of a generate case. It is a name for "no input", not a manifest item.
NO_INPUT = "generate-no-input"
REPLAY_TEMPLATE = "python -m scripts.qa.matrix.runner --replay {case}\n"


def case_id(
    matrix: str, run_list: str, bundle: str, corpus_revision: str, seed: int, position: int
) -> str:
    """The id of cell `position` of `matrix`. Every input is pinned, so an id means one cell."""
    parts = (matrix, run_list, bundle, corpus_revision, str(seed), str(position))
    digest = hashlib.sha256("\n".join(parts).encode("utf-8")).hexdigest()
    return f"{'g' if matrix == 'generate' else 'm'}{digest[:16]}"


def render_replay(case: str) -> bytes:
    """The host-rendered repro script. Refuses anything that is not a case id."""
    if CASE_ID.fullmatch(case) is None:
        raise ValueError("not a case id")
    return REPLAY_TEMPLATE.format(case=case).encode("utf-8")


def l4_problem(doc: Mapping[str, object], repro: str) -> str | None:
    """Why an L4 bug record's case identity is refused, or None.

    An L4 finding that needs a repro (`FindingKind.repro` is "required") names its case as the coordinate. `generate-no-input` is the corpus item of a
    generate case and of nothing else, so a tester cannot use it to skip the manifest check.
    """
    case = str(doc.get("coordinate", ""))
    is_case = doc.get("layer") == "L4" and repro == "required"
    if is_case and CASE_ID.fullmatch(case) is None:
        return "an L4 bug needs a case id as its coordinate"
    if (doc.get("corpus_item") == NO_INPUT) != (is_case and case.startswith("g")):
        return "generate-no-input is only the corpus item of a generate case"
    return None
