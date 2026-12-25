"""RG-C1b: the ratchet treats a raised cap, a lowered floor and a dropped guard key as loosening.

Each case builds a scratch git repo, commits a base, edits the working tree and runs the real
``scripts/dev/ratchet_check.py`` against the base commit. Sentry ids and keys here are synthetic,
except the guard id ``sentry-limits``. Ported from the decoy-engine bound cases (RG-E2).
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
SCRIPT = ROOT / "scripts" / "dev" / "ratchet_check.py"
REG = "scripts/dev/sentry_registry.toml"
REASON = "reviewed on 2026-12-06, bound recorded here"
# The refused older word, built from parts so no literal old-form decision is in the tree.
OLD = "own" + "er"
OWNER = "decided 2026-12-06 approved this exact change, question RG-C1B-TEST"
OWNER2 = "decided 2026-12-07 approved this other change, question RG-C1B-TEST2"
CAP = "module-size"
GUARD = "sentry-limits"


def _git(repo: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t", *args],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()


def _path(sid: str) -> str:
    return f"tests/sentry/baselines/{sid}.json"


def _baseline(sid: str, entries: dict[str, dict[str, object]]) -> str:
    doc = {
        "sentry_id": sid,
        "created_in": "S0",
        "entries": {k: {"reason": REASON, **v} for k, v in entries.items()},
    }
    return json.dumps(doc)


def _rows(ids: list[str], approved: dict[str, dict[str, str]] | None = None) -> str:
    out = ""
    for sid in ids:
        out += f'[[sentry]]\nid = "{sid}"\nbaseline = "{_path(sid)}"\nkind = "from_scan"\n'
        rows = ", ".join(
            f'{{ key = "{k}", decision = "{d}" }}' for k, d in (approved or {}).get(sid, {}).items()
        )
        if rows:
            out += f"approved_growth = [{rows}]\n"
        out += "\n"
    return out


def _tables(
    retired: dict[str, str] | None = None, growth: dict[str, dict[str, str]] | None = None
) -> str:
    out = "[retired]\n" + "".join(f'"{k}" = "{v}"\n' for k, v in (retired or {}).items())
    out += "\n[retired_files]\n\n[checker_change]\n"
    if growth:
        out += "\n[retired_growth]\n"
        for sid, rows in growth.items():
            body = ", ".join(f'{{ key = "{k}", decision = "{d}" }}' for k, d in rows.items())
            out += f'"{sid}" = [{body}]\n'
    return out


def _write(repo: Path, rel: str, text: str) -> None:
    path = repo / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _setup(
    repo: Path,
    entries: dict[str, dict[str, dict[str, object]]],
    approved: dict[str, dict[str, str]] | None = None,
    tables: str = "",
) -> None:
    _write(repo, REG, _rows(list(entries), approved) + (tables or _tables()))
    for stale in (repo / "tests/sentry/baselines").glob("*.json"):
        if stale.stem not in entries:
            stale.unlink()  # a retired or renamed id takes its baseline file with it
    for sid, e in entries.items():
        _write(repo, _path(sid), _baseline(sid, e))


def _commit(repo: Path) -> None:
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "step")


def _run(repo: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(SCRIPT), "--root", str(repo), "--base", "HEAD"],
        capture_output=True,
        text=True,
    )


def _red(repo: Path, needle: str) -> None:
    res = _run(repo)
    assert res.returncode == 1, res.stdout + res.stderr
    assert needle in res.stdout + res.stderr


def _green(repo: Path) -> str:
    res = _run(repo)
    assert res.returncode == 0, res.stdout + res.stderr
    return res.stdout


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    """A base with one capped sentry and the guard sentry holding a cap and a floor."""
    _git(tmp_path, "init", "-q", "-b", "main")
    _setup(
        tmp_path,
        {
            CAP: {"m.py": {"max": 632}},
            GUARD: {"t.py::GOAL": {"max": 600}, "t.py::FLOOR": {"min": 146}},
        },
    )
    _commit(tmp_path)
    return tmp_path


def _entries(repo: Path, cap: int = 632, guard: dict[str, dict[str, object]] | None = None) -> dict:
    return {
        CAP: {"m.py": {"max": cap}},
        GUARD: guard
        if guard is not None
        else {"t.py::GOAL": {"max": 600}, "t.py::FLOOR": {"min": 146}},
    }


def test_max_raise_without_approval_fails(repo: Path) -> None:
    _setup(repo, _entries(repo, cap=650))
    _red(repo, "max raised or dropped for key(s): m.py")


def test_max_raise_with_approved_growth_passes(repo: Path) -> None:
    _setup(repo, _entries(repo, cap=650), {CAP: {"m.py": OWNER}})
    assert "approved raise m.py" in _green(repo)


def test_max_raise_approved_with_the_older_word_fails(repo: Path) -> None:
    decision = f"{OLD} 2026-12-06 approved this exact change, question RG-C1B-TEST"
    _setup(repo, _entries(repo, cap=650), {CAP: {"m.py": decision}})
    _red(repo, "needs a decision")


def test_max_raise_with_approval_already_on_base_fails(repo: Path) -> None:
    _setup(repo, _entries(repo), {CAP: {"m.py": OWNER}})
    _commit(repo)
    _setup(repo, _entries(repo, cap=650), {CAP: {"m.py": OWNER}})
    _red(repo, "max raised or dropped for key(s): m.py")


def test_a_base_approval_in_the_older_word_is_not_fresh_when_reworded(repo: Path) -> None:
    older = OWNER.replace("decided", OLD, 1)
    _setup(repo, _entries(repo), {CAP: {"m.py": older}})
    _commit(repo)
    _setup(repo, _entries(repo, cap=650), {CAP: {"m.py": OWNER}})
    _red(repo, "max raised or dropped for key(s): m.py")


def test_reworded_base_approval_does_not_exempt_a_raise(repo: Path) -> None:
    _setup(repo, _entries(repo), {CAP: {"m.py": OWNER}})
    _commit(repo)
    _setup(repo, _entries(repo, cap=650), {CAP: {"m.py": OWNER2}})
    _red(repo, "max raised or dropped for key(s): m.py")


def test_module_size_ceiling_raise_needs_approval(repo: Path) -> None:
    _setup(repo, _entries(repo, cap=633))
    _red(repo, f"{CAP}: max raised or dropped")


def test_limit_raise_without_approval_fails(repo: Path) -> None:
    _setup(repo, _entries(repo, guard={"t.py::GOAL": {"max": 650}, "t.py::FLOOR": {"min": 146}}))
    _red(repo, f"{GUARD}: max raised or dropped for key(s): t.py::GOAL")


def test_floor_lowered_without_approval_fails(repo: Path) -> None:
    _setup(repo, _entries(repo, guard={"t.py::GOAL": {"max": 600}, "t.py::FLOOR": {"min": 140}}))
    _red(repo, f"{GUARD}: min lowered or dropped for key(s): t.py::FLOOR")


def test_floor_dropped_without_approval_fails(repo: Path) -> None:
    _setup(
        repo,
        _entries(repo, guard={"t.py::GOAL": {"max": 600}, "t.py::FLOOR": {"reason_only": 1}}),
    )
    res = _run(repo)
    assert res.returncode == 1, res.stdout + res.stderr


def test_floor_lowered_with_approval_passes(repo: Path) -> None:
    _setup(
        repo,
        _entries(repo, guard={"t.py::GOAL": {"max": 600}, "t.py::FLOOR": {"min": 140}}),
        {GUARD: {"t.py::FLOOR": OWNER}},
    )
    assert "approved raise t.py::FLOOR" in _green(repo)


def test_floor_raised_passes(repo: Path) -> None:
    _setup(repo, _entries(repo, guard={"t.py::GOAL": {"max": 600}, "t.py::FLOOR": {"min": 150}}))
    _green(repo)


def test_added_limit_key_is_not_growth(repo: Path) -> None:
    guard = {"t.py::GOAL": {"max": 600}, "t.py::FLOOR": {"min": 146}, "t.py::NEW": {"max": 9}}
    _setup(repo, _entries(repo, guard=guard))
    _green(repo)


def test_removed_limit_key_needs_approval(repo: Path) -> None:
    _setup(repo, _entries(repo, guard={"t.py::GOAL": {"max": 600}}))
    _red(repo, f"{GUARD}: guard key t.py::FLOOR was dropped without a fresh approved_growth row")


def test_fresh_guard_deletion_passes_then_merged_approval_is_not_stale(repo: Path) -> None:
    _setup(
        repo, _entries(repo, guard={"t.py::GOAL": {"max": 600}}), {GUARD: {"t.py::FLOOR": OWNER}}
    )
    assert "approved guard removal t.py::FLOOR" in _green(repo)
    _commit(repo)  # the deletion merged: the approval row now sits on the base
    _green(repo)


def test_fresh_approval_for_a_key_that_never_existed_is_stray(repo: Path) -> None:
    _setup(repo, _entries(repo), {GUARD: {"t.py::GHOST": OWNER}})
    _red(repo, f"{GUARD}: stale approved_growth, t.py::GHOST")


def test_retired_guard_requires_every_lost_key_approval(repo: Path) -> None:
    _setup(repo, {CAP: {"m.py": {"max": 632}}})  # the guard id is gone, another sentry stays
    _red(repo, f"{GUARD}: guard sentry removed without a fresh [retired] decision")
    retired = {GUARD: OWNER}
    one = {GUARD: {"t.py::GOAL": OWNER}}
    _setup(repo, {CAP: {"m.py": {"max": 632}}}, tables=_tables(retired, one))
    _red(repo, f"{GUARD}: guard key t.py::FLOOR was dropped with its retired id")
    both = {GUARD: {"t.py::GOAL": OWNER, "t.py::FLOOR": OWNER}}
    _setup(repo, {CAP: {"m.py": {"max": 632}}}, tables=_tables(retired, both))
    assert "approved guard removal t.py::FLOOR" in _green(repo)


def test_guard_sentry_renamed_with_a_dropped_key_fails(repo: Path) -> None:
    _setup(
        repo,
        {CAP: {"m.py": {"max": 632}}, "sentry-limits-v2": {"t.py::GOAL": {"max": 600}}},
        tables=_tables({GUARD: OWNER}),
    )
    _red(repo, f"{GUARD}: guard key t.py::FLOOR was dropped with its retired id")


def test_guard_rename_keeps_every_key_only_when_the_successor_is_a_guard(repo: Path) -> None:
    both = {"t.py::GOAL": {"max": 600}, "t.py::FLOOR": {"min": 146}}
    _setup(
        repo,
        {CAP: {"m.py": {"max": 632}}, "sentry-limits-v2": both},
        tables=_tables({GUARD: OWNER}),
    )
    # ``sentry-limits-v2`` is not a registered guard id, so none of its keys count as kept.
    _red(repo, f"{GUARD}: guard key t.py::GOAL was dropped with its retired id")


def test_a_fresh_retired_growth_row_for_a_live_guard_is_stray(repo: Path) -> None:
    _setup(repo, _entries(repo), tables=_tables(None, {GUARD: {"t.py::GOAL": OWNER}}))
    _red(repo, "is not a lost key of a guard id retired in this diff")


def test_a_bool_or_float_bound_is_refused_by_the_baseline_reader(repo: Path) -> None:
    _setup(repo, _entries(repo, guard={"t.py::GOAL": {"max": True}, "t.py::FLOOR": {"min": 146}}))
    _red(repo, "baseline is not UTF-8 JSON")
    _setup(repo, _entries(repo, guard={"t.py::GOAL": {"max": 600}, "t.py::FLOOR": {"min": True}}))
    _red(repo, "baseline is not UTF-8 JSON")


def test_the_live_registry_and_baselines_pass_against_themselves() -> None:
    res = subprocess.run(
        [sys.executable, str(SCRIPT), "--root", str(ROOT), "--base", "HEAD"],
        capture_output=True,
        text=True,
    )
    assert res.returncode == 0, res.stdout + res.stderr


@pytest.fixture
def limits() -> object:
    import importlib.util

    path = ROOT / "tests" / "sentry" / "ratchet" / "_limit_constants.py"
    spec = importlib.util.spec_from_file_location("_limit_constants_under_test", path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_read_int_handles_annassign_and_refuses_bool(limits: object) -> None:
    read = limits.read_int  # type: ignore[attr-defined]
    assert read("GOAL = 600\n", "GOAL") == 600
    assert read("GOAL: int = 600\n", "GOAL") == 600
    assert read("GOAL = -3\n", "GOAL") == -3
    for bad in (
        "GOAL = True\n",
        "GOAL: int = False\n",
        "GOAL = 600\nGOAL = 700\n",
        "GOAL = 600\nGOAL += 1\n",
        "GOAL = 600 - 1\n",
        "GOAL = OTHER\n",
        "GOAL, X = 600, 1\n",
        "from m import *\nGOAL = 600\n",
        "def f(GOAL):\n    return GOAL\n\nGOAL = 600\n",
        "X = 1\n",
    ):
        with pytest.raises(ValueError, match="module-level NAME"):
            read(bad, "GOAL")


def test_every_listed_limit_reads_as_a_plain_int_and_has_a_direction(limits: object) -> None:
    lim = limits  # type: ignore[assignment]
    assert lim.direction_problems(lim.LIMITS) == []  # type: ignore[attr-defined]
    assert lim.direction_problems({("a.py", "X"): "floor"}) != []  # type: ignore[attr-defined]
    for (file, name), _ in lim.LIMITS.items():  # type: ignore[attr-defined]
        text = (ROOT / "tests" / "sentry" / file).read_text(encoding="utf-8")
        assert type(lim.read_int(text, name)) is int  # type: ignore[attr-defined]


def test_cli_mirror_rejects_constant_only_loosening(limits: object) -> None:
    """Raise only the module-size constant, or lower only the tag-census floor: the keys and the
    baseline JSON stay byte-identical, and the numeric mirror names the mismatched key."""
    sys.path.insert(0, str(ROOT / "tests" / "sentry"))
    from tests.sentry.test_baseline_registry import _doc, limit_problems

    lim = limits  # type: ignore[assignment]
    recorded = _doc(GUARD)["entries"]
    live = {
        lim.key_of(f, c): (kind, lim.read_int((ROOT / "tests/sentry" / f).read_text("utf-8"), c))  # type: ignore[attr-defined]
        for (f, c), kind in lim.LIMITS.items()  # type: ignore[attr-defined]
    }
    assert limit_problems(recorded, live) == []  # type: ignore[arg-type]
    size, tags = "layout/test_module_size.py::LIMIT", "release/test_tag_census.py::FLOOR"
    raised = {**live, size: ("max", live[size][1] + 50)}
    lowered = {**live, tags: ("min", live[tags][1] - 1)}
    assert limit_problems(recorded, raised) == [  # type: ignore[arg-type]
        f"{size}: recorded max does not match the live constant"
    ]
    assert limit_problems(recorded, lowered) == [  # type: ignore[arg-type]
        f"{tags}: recorded min does not match the live constant"
    ]


def test_new_guard_created_in_is_checked_when_the_diff_retires_another_sentry(repo: Path) -> None:
    """A diff that retires an unrelated sentry and adds ``sentry-limits`` still checks its slice."""
    _git(repo, "rm", "-q", "-f", _path(GUARD))
    _setup(repo, {CAP: {"m.py": {"max": 632}}, "gone": {"g.py": {"max": 1}}})
    _commit(repo)
    # Diff: retire ``gone`` and register a new guard baseline with the wrong slice name.
    _setup(
        repo,
        {CAP: {"m.py": {"max": 632}}, GUARD: {"t.py::GOAL": {"max": 600}}},
        tables=_tables({"gone": OWNER}),
    )
    doc = json.loads((repo / _path(GUARD)).read_text(encoding="utf-8"))
    doc["created_in"] = "WRONG"
    _write(repo, _path(GUARD), json.dumps(doc))
    res = subprocess.run(
        [sys.executable, str(SCRIPT), "--root", str(repo), "--base", "HEAD", "--slice", "RG-C1b"],
        capture_output=True,
        text=True,
    )
    assert res.returncode == 1, res.stdout + res.stderr
    assert f"{GUARD}: created_in 'WRONG' is not slice 'RG-C1b'" in res.stderr
