"""The identity of one L4 matrix case and the replay script that names it (plan 4.6).

A case id is one letter-prefixed token with no separator, derived from the pinned run list, the
bundle, the corpus revision, the seed and the cell position. `g` marks a generate case (it takes no
corpus input) and `m` a mask case. The host stamps the id on an L4 bug record and renders the repro
script from one literal template, so the only variable text in the script is a validated id.
Standard library only: `findings.py` imports this module, so it must not import `findings.py`.
"""

from __future__ import annotations

import hashlib
import json
import re
import shlex
import sys
from collections.abc import Mapping
from pathlib import Path

CASE_ID = re.compile(r"[gm][0-9a-f]{16}")
# The `corpus_item` of a generate case. It is a name for "no input", not a manifest item.
NO_INPUT = "generate-no-input"
# The launcher's witness shim, set only in a witnessed replay; a direct replay has none.
SHIM_ENV = "DECOY_SHIM"
RUN_LIST = "matrix-runlist.json"  # in the run pass folder: the exact list the runner pinned
REPLAY_TEMPLATE = "python -m scripts.qa.matrix.runner --replay {case}\n"


def case_id(
    matrix: str, run_list: str, bundle: str, corpus_revision: str, seed: int, position: int
) -> str:
    """The id of cell `position` of `matrix`. Every input is pinned, so an id means one cell."""
    parts = (matrix, run_list, bundle, corpus_revision, str(seed), str(position))
    digest = hashlib.sha256("\n".join(parts).encode("utf-8")).hexdigest()
    return f"{'g' if matrix == 'generate' else 'm'}{digest[:16]}"


def cell_id(matrix: str, position: int) -> str:
    """The matrix name and the three-digit position in the run list."""
    return f"{matrix}-{position:03d}"


def pinned_cells(pass_dir: Path) -> tuple[str, ...]:
    """The cell ids of the run list the runner pinned in a pass folder: what an L4 sheet may name."""
    doc = json.loads((Path(pass_dir) / RUN_LIST).read_text(encoding="utf-8"))
    return tuple(cell_id(doc["matrix"], int(r["index"])) for r in doc["runs"])


def replay_argv(case: str) -> list[str]:
    """The replay script as an argv, with this interpreter for the template's `python`."""
    words = shlex.split(render_replay(case).decode("utf-8"))
    return [sys.executable, *words[1:]]


def bound_coordinate(record: Mapping[str, object], name: str, text: str, case: str | None) -> bool:
    """True when `text` is the coordinate of an L4 record and equals the case the host pinned. Only
    then is it metadata that skips the refusal lookup; any other coordinate is free text."""
    return (
        name == "coordinate"
        and record.get("layer") == "L4"
        and text == case
        and CASE_ID.fullmatch(text) is not None
    )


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
