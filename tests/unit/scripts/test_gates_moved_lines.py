"""The sentry step of scripts/dev/gates.sh forwards the ratchet's moved-key lines.

A moved key passes without a baseline edit, so the reviewer sees it only if the gate prints the
line. Each case seeds a clone whose base commit already carries the move-aware checker, commits
one move, and runs the real gates.sh sentry step with a recording venv.
"""

from __future__ import annotations

import json
import re
import shutil
from pathlib import Path

import pytest
from _gates_harness import BASH, DEV, GIT, REPO, at_main, recording_venv
from _gates_harness import gates as run_gates
from test_gates_parallel import commit, parallel_clone

pytestmark = pytest.mark.skipif(BASH is None or GIT is None, reason="needs bash and git")

SID = "csv-read-allow"
BASELINE = f"tests/sentry/baselines/{SID}.json"
OLD_KEY, NEW_KEY = "p/old.py::f", "p/new.py::f"
SRC = "src/decoy/"
DEF = "def f(x):\n    return x + 1\n"
REASON = "reviewed on 2026-11-04, tracked for removal"
CHECKER_FILES = (
    "tests/sentry/_ratchet.py",
    "tests/sentry/layout/_moves.py",
    *(
        f"tests/sentry/ratchet/{p.name}"
        for p in sorted((REPO / "tests/sentry/ratchet").glob("_*.py"))
    ),
)
FILTER = "|[a-z0-9-]+: moved [^ ]+ -> [^ ]+ \\("


def _write(clone: Path, rel: str, text: str) -> None:
    (clone / rel).parent.mkdir(parents=True, exist_ok=True)
    (clone / rel).write_text(text, encoding="utf-8")


def _baseline(clone: Path, entries: dict[str, dict[str, str]], moved: dict[str, str]) -> None:
    body = {key: {"reason": REASON, **extra} for key, extra in entries.items()}
    doc: dict[str, object] = {"sentry_id": SID, "created_in": "S0", "entries": body}
    if moved:
        doc["moved_from"] = moved
    _write(clone, BASELINE, json.dumps(doc))


def move_clone(tmp_path: Path, declared: bool, extra_key: bool) -> Path:
    """A clone with one registered sentry, the base at origin/main and one def moved on HEAD."""
    clone = parallel_clone(tmp_path)
    for rel in CHECKER_FILES:
        (clone / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(REPO / rel, clone / rel)
    shutil.copy2(REPO / "scripts/dev/ratchet_check.py", clone / "scripts/dev/ratchet_check.py")
    shutil.rmtree(clone / "tests/sentry/baselines")
    _write(
        clone,
        "scripts/dev/sentry_registry.toml",
        f'[[sentry]]\nid = "{SID}"\nbaseline = "{BASELINE}"\nkind = "from_scan"\n',
    )
    _write(clone, f"{SRC}p/old.py", DEF)
    _baseline(clone, {OLD_KEY: {}}, {})
    commit(clone, "base with the move-aware checker")
    at_main(clone)
    (clone / f"{SRC}p/old.py").unlink()
    _write(clone, f"{SRC}p/new.py", DEF + ("\ndef g(x):\n    return x\n" if extra_key else ""))
    entries = {NEW_KEY: {}}
    if extra_key:
        entries["p/new.py::g"] = {}
    _baseline(clone, entries, {NEW_KEY: OLD_KEY} if declared else {})
    commit(clone, "move one def")
    return clone


def moved_lines(out: str) -> list[str]:
    return re.findall(rf"sentry\| ratchet: {SID}: moved .*", out)


@pytest.mark.parametrize(
    "declared, proof",
    [(False, "inferred; same def, old site gone"), (True, "declared; old key gone")],
)
def test_the_gate_forwards_the_moved_line_on_a_passing_step(
    tmp_path: Path, declared: bool, proof: str
) -> None:
    clone = move_clone(tmp_path, declared, extra_key=False)
    venv, _log = recording_venv(tmp_path)
    rc, out = run_gates(clone, venv, "--steps", "sentry", "--full")
    assert rc == 0, out
    assert moved_lines(out) == [
        f"sentry| ratchet: {SID}: moved {OLD_KEY} -> {NEW_KEY} ({proof})"
    ], out


def test_the_gate_keeps_the_failing_exit_status_and_still_prints_the_line(tmp_path: Path) -> None:
    clone = move_clone(tmp_path, declared=False, extra_key=True)
    venv, _log = recording_venv(tmp_path)
    rc, out = run_gates(clone, venv, "--steps", "sentry", "--full")
    assert rc == 1, out
    assert moved_lines(out), out


def test_without_the_filter_the_moved_line_is_not_forwarded(tmp_path: Path) -> None:
    clone = move_clone(tmp_path, declared=False, extra_key=False)
    gates = clone / "scripts/dev/gates.sh"
    text = gates.read_text(encoding="utf-8")
    assert FILTER in text, "the filter line this test removes is not in gates.sh"
    gates.write_text(text.replace(FILTER, ""), encoding="utf-8")
    venv, _log = recording_venv(tmp_path)
    rc, out = run_gates(clone, venv, "--steps", "sentry", "--full")
    assert rc == 0, out
    assert moved_lines(out) == [], out
    assert (DEV / "gates.sh").read_text(encoding="utf-8").count(FILTER) == 1


def test_the_gate_runs_the_base_checker_so_a_weakened_head_checker_fails(tmp_path: Path) -> None:
    """A head change that makes the checker excuse an unrelated key is caught by the base copy."""
    clone = move_clone(tmp_path, declared=False, extra_key=False)
    _write(clone, f"{SRC}p/new.py", "def f(x):\n    return x * 2\n")
    moves = clone / "tests/sentry/layout/_moves.py"
    needle = "proof = proves(olds[old], news[new]) if entry_match(lost[old], grown[new]) else None"
    text = moves.read_text(encoding="utf-8")
    assert needle in text
    moves.write_text(text.replace(needle, 'proof = "stub"'), encoding="utf-8")
    commit(clone, "weaken the head checker")
    venv, _log = recording_venv(tmp_path)
    rc, out = run_gates(clone, venv, "--steps", "sentry", "--full")
    assert rc == 1, out
    assert NEW_KEY in out, out
