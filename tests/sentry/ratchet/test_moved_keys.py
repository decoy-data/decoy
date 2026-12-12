"""The ratchet follows a pure move of a site, and never lets a move hide growth.

Each case builds a scratch git repo, commits a base, edits the working tree and runs the real
``scripts/dev/ratchet_check.py``. Sentry ids are real ones (the identity table is keyed by id);
keys, files and defs are synthetic. The move rules are the engine's ``layout/_moves.py``; this
file checks that the CLI wires them to its own key shapes, its ``moved_from`` and ``split_from``
maps, and its gate.
"""

from __future__ import annotations

import copy
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
from tests.sentry import _ratchet
from tests.sentry.layout import MOVE_CASES
from tests.sentry.layout import _moves as mv
from tests.sentry.ratchet import _identity as ident
from tests.sentry.test_ratchet_check import (
    REASON,
    REG,
    ROOT,
    A,
    _baseline,
    _git,
    _registry,
    _run,
    _write,
)

if sys.version_info >= (3, 11):
    import tomllib
else:
    import tomli as tomllib

BL = "tests/sentry/baselines/mv.json"
BL_DIR = "tests/sentry/baselines/"
F = "def f(x):\n    return x + 1\n"
CSV, CSV_ROOT = "csv-read-allow", "src/decoy/"
MOVES = "tests/sentry/layout/_moves.py"
IDENTITY = "tests/sentry/ratchet/_identity.py"


def _put(repo: Path, sid: str, entries: dict[str, dict[str, object]], **top: object) -> None:
    _write(repo, REG, _registry({"a": A, sid: BL}))
    body = {k: {"reason": REASON, **v} for k, v in entries.items()}
    doc = {"sentry_id": sid, "created_in": "S0", "entries": body, **top}
    _write(repo, BL, json.dumps(doc))


def _files(repo: Path, root: str, files: dict[str, str | None]) -> None:
    for rel, text in files.items():
        if text is None:
            (repo / root / rel).unlink(missing_ok=True)
        else:
            _write(repo, root + rel, text)


def _seed(
    repo: Path, sid: str, root: str, files: dict[str, str], entries: dict[str, dict[str, object]]
) -> None:
    """Commit the base: source files and one baseline."""
    _files(repo, root, dict(files))
    _put(repo, sid, entries)
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "base")


def _out(res: subprocess.CompletedProcess[str]) -> str:
    return res.stdout + res.stderr


def _moved_lines(res: subprocess.CompletedProcess[str]) -> list[str]:
    return [line for line in res.stdout.splitlines() if ": moved " in line]


def _red(res: subprocess.CompletedProcess[str], needle: str) -> None:
    assert res.returncode == 1, _out(res)
    assert needle in _out(res)


# --- the shared cases (A1-A6, A9-A10, A15, A20, A21) -------------------------------------------


@pytest.mark.parametrize("case", MOVE_CASES, ids=[c[0] for c in MOVE_CASES])
def test_a_shared_move_case(repo: Path, case: tuple) -> None:  # type: ignore[type-arg]
    _name, base, head, old, new, base_extra, head_extra, moved = case
    old_key, new_key = "::".join(old), "::".join(new)
    _seed(repo, CSV, CSV_ROOT, base, {old_key: base_extra})
    _files(repo, CSV_ROOT, head)
    _put(repo, CSV, {new_key: head_extra})
    res = _run(repo)
    if moved:
        assert res.returncode == 0, _out(res)
        want = f"ratchet: {CSV}: moved {old_key} -> {new_key} (inferred; same def, old site gone)"
        assert _moved_lines(res) == [want]
    else:
        assert res.returncode == 1, _out(res)
        assert new_key in _out(res) and not _moved_lines(res)


def test_a_tie_of_two_lost_keys_is_a_finding_naming_both(repo: Path) -> None:
    _seed(repo, CSV, CSV_ROOT, {"p/o1.py": F, "p/o2.py": F}, {"p/o1.py::f": {}, "p/o2.py::f": {}})
    _files(repo, CSV_ROOT, {"p/o1.py": None, "p/o2.py": None, "p/new.py": F})
    _put(repo, CSV, {"p/new.py::f": {}})
    res = _run(repo)
    assert res.returncode == 1, _out(res)
    assert "ambiguous between p/o1.py::f, p/o2.py::f" in _out(res)
    assert not _moved_lines(res)


def test_a_different_bound_name_is_not_a_move(repo: Path) -> None:
    sid = "one-error-emitter"
    _seed(repo, sid, CSV_ROOT, {"p/old.py": F}, {"p/old.py::f::aaa": {}})
    _files(repo, CSV_ROOT, {"p/old.py": None, "p/new.py": F})
    _put(repo, sid, {"p/new.py::f::bbb": {}})
    _red(_run(repo), "p/new.py::f::bbb")
    _put(repo, sid, {"p/new.py::f::aaa": {}})
    assert _run(repo).returncode == 0


def test_a_second_unrelated_key_stays_a_finding_beside_an_accepted_move(repo: Path) -> None:
    _seed(repo, CSV, CSV_ROOT, {"p/old.py": F}, {"p/old.py::f": {}})
    files = {"p/old.py": None, "p/new.py": F, "p/extra.py": F.replace("def f", "def h")}
    _files(repo, CSV_ROOT, files)
    _put(repo, CSV, {"p/new.py::f": {}, "p/extra.py::h": {}})
    res = _run(repo)
    assert res.returncode == 1, _out(res)
    assert len(_moved_lines(res)) == 1
    failing = [line for line in res.stderr.splitlines() if "FAIL" in line]
    assert any("p/extra.py::h" in line for line in failing)
    assert not any("p/new.py::f" in line for line in failing)


def test_a_move_of_a_guard_key_fails(repo: Path) -> None:
    sid = "sentry-limits"
    _seed(repo, sid, "", {}, {"ratchet/_integrity.py::MIN_REASON": {"min": 5}})
    _put(repo, sid, {"ratchet/_integrity.py::OTHER": {"min": 5}})
    assert _run(repo).returncode == 1


def test_a_sentry_with_no_identity_row_never_infers(repo: Path) -> None:
    sid = "not-in-the-table"
    assert sid not in ident.IDENTITY
    _seed(repo, sid, CSV_ROOT, {"p/old.py": F}, {"p/old.py::f": {}})
    _files(repo, CSV_ROOT, {"p/old.py": None, "p/new.py": F})
    _put(repo, sid, {"p/new.py::f": {}})
    res = _run(repo)
    _red(res, "p/new.py::f")
    assert not _moved_lines(res)


# --- the identity table (A12, A13) ---------------------------------------------------------------


def _registry_ids() -> set[str]:
    doc = tomllib.loads((ROOT / REG).read_text(encoding="utf-8"))
    return {row["id"] for row in doc["sentry"]}


def test_the_identity_table_covers_the_registry_exactly() -> None:
    tables = (set(ident.IDENTITY), set(ident.NO_INFERENCE), set(ident.FILE_PATHS))
    classified = tables[0] | tables[1] | tables[2]
    assert sum(map(len, tables)) == len(classified), "an id is in two identity tables"
    assert _registry_ids() - classified == set(), "a registry id has no identity row"
    assert classified - _registry_ids() == set(), "an identity row names no registry id"
    assert all(len(reason) >= 10 for reason in ident.NO_INFERENCE.values())
    assert set(ident.NO_INFERENCE) >= _ratchet.GUARD_KEYS


def _real_keys(sid: str) -> list[str]:
    path = ROOT / BL_DIR / f"{sid}.json"
    return list(json.loads(path.read_text(encoding="utf-8"))["entries"])


@pytest.mark.parametrize("sid", sorted(ident.IDENTITY))
def test_every_shaped_baseline_has_keys_that_parse_under_its_root(sid: str) -> None:
    shape = ident.IDENTITY[sid]
    parsed = [p for k in _real_keys(sid) if (p := mv.parse_key(k, shape)) is not None]
    if not _real_keys(sid):
        pytest.skip("empty baseline: nothing to sample")
    assert parsed, f"no key of {sid} parses under its shape"
    # The root is right when some parsed key points at a file that exists below it.
    exists = [
        p
        for p in parsed
        if (
            mv.locate(
                p,
                shape.root,
                lambda rel: (ROOT / rel).read_text() if (ROOT / rel).is_file() else None,
            )
        )
        is not None
    ]
    assert exists, f"no key of {sid} resolves below {shape.root!r}"


@pytest.mark.parametrize(
    "fields, key",
    [
        ("FQ", "no-delimiter"),
        ("FQ", "p/old.py::<lambda>"),
        ("FQ", "p/old.py::1x"),
        ("FQ", "p/old.py::f::extra"),
        ("FQ", "../x.py::f"),
        ("FQ", "p/old.txt::f"),
        ("FQ", "/abs/old.py::f"),
        ("FQ", "p/old.py::"),
        ("FQBB", "p/old.py::f::a"),
        ("MQB", "a b.c::f::r"),
    ],
)
def test_a_malformed_key_is_not_a_move_and_never_raises(fields: str, key: str) -> None:
    assert mv.parse_key(key, ident.Identity(fields, "src/")) is None


def test_a_malformed_grown_key_gives_a_finding_not_a_crash(repo: Path) -> None:
    _seed(repo, CSV, CSV_ROOT, {"p/old.py": F}, {"p/old.py::f": {}})
    _put(repo, CSV, {"p/new.py::<lambda>": {}, "weird": {}})
    res = _run(repo)
    assert res.returncode == 1 and "Traceback" not in _out(res)


# --- declared moves: the top-level map keeps its scope (5.6) -----------------------------------


def _declared(repo: Path, base: dict[str, object], head: dict[str, object], sid: str = CSV) -> None:
    old, new = "p/old.py::f", "p/new.py::f"
    _seed(repo, sid, CSV_ROOT, {"p/old.py": F}, {old: base})
    _files(repo, CSV_ROOT, {"p/old.py": None, "p/new.py": F})
    _put(repo, sid, {new: head}, moved_from={new: old})


@pytest.mark.parametrize(
    "base, head, ok",
    [
        ({}, {}, True),
        ({"max": 3}, {"max": 3}, True),
        ({"max": 3}, {"max": 2}, True),
        ({"max": 3}, {"max": 4}, False),
        ({"max": 3}, {}, False),
        ({"sites": 3}, {"sites": 2}, False),
        ({"sites": 3}, {"sites": 3}, True),
        ({"max": 3}, {"max": True}, False),
    ],
)
def test_a_declared_move_may_lower_a_max_but_nothing_else(
    repo: Path, base: dict[str, object], head: dict[str, object], ok: bool
) -> None:
    _declared(repo, base, head)
    res = _run(repo)
    assert (res.returncode == 0) is ok, _out(res)
    if ok:
        want = f"{CSV}: moved p/old.py::f -> p/new.py::f (declared; old key gone)"
        assert want in res.stdout


def test_a_declared_move_with_a_changed_reason_fails(repo: Path) -> None:
    _declared(repo, {}, {})
    doc = json.loads((repo / BL).read_text(encoding="utf-8"))
    doc["entries"]["p/new.py::f"]["reason"] = REASON + " and more"
    _write(repo, BL, json.dumps(doc))
    _red(_run(repo), "differs from p/old.py::f in the merge base")


def test_a_declared_move_that_changes_the_rule_fails(repo: Path) -> None:
    sid = "lint-debt"
    _seed(repo, sid, "", {}, {"src/decoy/a.py::ANN401": {"count": 2}})
    _put(
        repo,
        sid,
        {"src/decoy/b.py::BLE001": {"count": 2}},
        moved_from={"src/decoy/b.py::BLE001": "src/decoy/a.py::ANN401"},
    )
    _red(_run(repo), "changes the rule after ::")


def test_a_declared_claim_on_a_no_inference_sentry_still_works(repo: Path) -> None:
    sid = "output-name-allow"
    _seed(repo, sid, "", {}, {"a": {}})
    _put(repo, sid, {"b": {}}, moved_from={"b": "a"})
    res = _run(repo)
    assert res.returncode == 0, _out(res)
    assert f"{sid}: moved a -> b (declared; old key gone)" in res.stdout


def test_two_new_keys_claiming_one_old_key_are_findings_and_not_rescued(repo: Path) -> None:
    _seed(repo, CSV, CSV_ROOT, {"p/old.py": F}, {"p/old.py::f": {}})
    _files(repo, CSV_ROOT, {"p/old.py": None, "p/new.py": F})
    claim = {"p/new.py::f": "p/old.py::f", "p/other.py::f": "p/old.py::f"}
    _put(repo, CSV, {"p/new.py::f": {}, "p/other.py::f": {}}, moved_from=claim)
    res = _run(repo)
    _red(res, "moved_from names p/old.py::f for both")
    assert "inferred" not in _out(res), "a duplicate claim reserves its old key from inference"
    assert "p/other.py::f" in res.stderr


def test_a_rejected_declaration_is_not_rescued_by_inference(repo: Path) -> None:
    _seed(repo, CSV, CSV_ROOT, {"p/old.py": F}, {"p/old.py::f": {}})
    _files(repo, CSV_ROOT, {"p/old.py": None, "p/new.py": F})
    _put(repo, CSV, {"p/new.py::f": {}}, moved_from={"p/new.py::f": "p/ghost.py::f"})
    res = _run(repo)
    _red(res, "was not in the merge base")
    assert "gained key(s) not in the merge base: p/new.py::f" in _out(res)
    assert not _moved_lines(res)


def test_a_declared_move_wins_over_inference_for_its_own_pair(repo: Path) -> None:
    _seed(repo, CSV, CSV_ROOT, {"p/old.py": F}, {"p/old.py::f": {}})
    _files(repo, CSV_ROOT, {"p/old.py": None, "p/new.py": F})
    _put(repo, CSV, {"p/new.py::f": {}}, moved_from={"p/new.py::f": "p/old.py::f"})
    res = _run(repo)
    assert res.returncode == 0, _out(res)
    assert [x.split(" (")[1] for x in _moved_lines(res)] == ["declared; old key gone)"]


# --- file-level keys follow git's rename record only (A16) -------------------------------------

LIB = "library-writer-allow"
BODY = "".join(f"line_{i} = {i}\n" for i in range(12))


def test_an_unrelated_new_file_does_not_pay_for_a_deleted_one(repo: Path) -> None:
    _seed(repo, LIB, CSV_ROOT, {"p/a.py": BODY}, {"p/a.py": {}})
    _files(repo, CSV_ROOT, {"p/a.py": None, "p/b.py": "other = 1\n"})
    _put(repo, LIB, {"p/b.py": {}})
    _git(repo, "add", "-A")
    _red(_run(repo), "p/b.py")


def test_a_git_rename_moves_a_file_level_key(repo: Path) -> None:
    _seed(repo, LIB, CSV_ROOT, {"p/a.py": BODY}, {"p/a.py": {}})
    _git(repo, "mv", f"{CSV_ROOT}p/a.py", f"{CSV_ROOT}p/b.py")
    _put(repo, LIB, {"p/b.py": {}})
    res = _run(repo)
    assert res.returncode == 0, _out(res)
    assert f"{LIB}: moved p/a.py -> p/b.py (inferred; git rename)" in res.stdout


def test_a_rename_with_an_edit_does_not_carry_the_exemption(repo: Path) -> None:
    _seed(repo, LIB, CSV_ROOT, {"p/a.py": BODY}, {"p/a.py": {}})
    _git(repo, "mv", f"{CSV_ROOT}p/a.py", f"{CSV_ROOT}p/b.py")
    _write(repo, f"{CSV_ROOT}p/b.py", BODY + "later = 1\n")
    _git(repo, "add", "-A")
    _put(repo, LIB, {"p/b.py": {}})
    res = _run(repo)
    _red(res, "p/b.py")
    assert not _moved_lines(res)


def test_a_rename_git_has_not_recorded_stays_growth(repo: Path) -> None:
    _seed(repo, LIB, CSV_ROOT, {"p/a.py": BODY}, {"p/a.py": {}})
    (repo / CSV_ROOT / "p/a.py").rename(repo / CSV_ROOT / "p/b.py")  # untracked destination
    _put(repo, LIB, {"p/b.py": {}})
    _red(_run(repo), "p/b.py")


def test_a_failed_rename_list_is_a_finding_and_no_proof(
    repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    helper = _ratchet._helper("_move_check")
    _seed(repo, LIB, CSV_ROOT, {"p/a.py": BODY}, {"p/a.py": {}})
    _git(repo, "mv", f"{CSV_ROOT}p/a.py", f"{CSV_ROOT}p/b.py")
    _put(repo, LIB, {"p/b.py": {}})

    real = subprocess.run

    def fake(argv: list[str], *a: object, **k: object) -> subprocess.CompletedProcess[bytes]:
        if "diff" in argv and "-M" in argv:
            return subprocess.CompletedProcess(argv, 128, b"", b"")
        return real(argv, *a, **k)  # type: ignore[call-overload,no-any-return]

    monkeypatch.setattr(helper.subprocess, "run", fake)
    findings, report = _ratchet.check(repo, "HEAD")
    assert any("rename list cannot be read" in f for f in findings), findings
    assert not any("moved" in line for line in report)


# --- purity (A19) --------------------------------------------------------------------------------


def test_infer_moves_is_pure() -> None:
    shape = ident.IDENTITY[CSV]
    lost = {"p/old.py::f": {"reason": REASON, "max": 2}, "p/gone.py::h": {"reason": REASON}}
    grown = {"p/new.py::f": {"reason": REASON, "max": 1}, "p/other.py::k": {"reason": REASON}}
    before = copy.deepcopy((lost, grown))

    def call(lo: dict, gr: dict) -> tuple:  # type: ignore[type-arg]
        return mv.infer_moves(lo, gr, shape, lambda: {}, lambda po, pn: "stub")

    first = call(copy.deepcopy(lost), copy.deepcopy(grown))
    second = call(copy.deepcopy(lost), copy.deepcopy(grown))
    assert first == second and first[0] == [mv.Move("p/old.py::f", "p/new.py::f", "stub")]
    call(lost, grown)
    assert (lost, grown) == before


# --- A22: absence is proven the same way for every key shape -------------------------------------


def _dotted(*parts: str) -> str:
    return ".".join(("decoy", *parts))


ROWS = (
    (CSV, "p/old.py::f", "p/new.py::f", "src/decoy/p/old.py", "src/decoy/p/new.py"),
    ("serial-resources", "tests/p/old.py::f", "tests/p/new.py::f", "tests/p/old.py", "tests/p/new.py"),
    ("manifest-path-forward-allow", "src/decoy/p/old.py::f::t", "src/decoy/p/new.py::f::t", "src/decoy/p/old.py", "src/decoy/p/new.py"),
    ("exception-context", "decoy/p/old.py::f::0", "decoy/p/new.py::f::0", "src/decoy/p/old.py", "src/decoy/p/new.py"),
    ("env-reads", "p/old.py::f::NAME::1", "p/new.py::f::NAME::1", "src/decoy/p/old.py", "src/decoy/p/new.py"),
    ("one-error-emitter", "p/old.py::f::abc123", "p/new.py::f::abc123", "src/decoy/p/old.py", "src/decoy/p/new.py"),
    ("gate-single-entry-allow", _dotted("p", "old") + "::f::r", _dotted("p", "new") + "::f::r", "src/decoy/p/old.py", "src/decoy/p/new.py"),
    ("gate-single-entry-allow", _dotted("p", "old") + "::f::r", _dotted("p", "new") + "::f::r", "src/decoy/p/old/__init__.py", "src/decoy/p/new/__init__.py"),
)  # fmt: skip
SCENARIOS = ("moved", "old def survives", "ghost base", "ambiguous new def", "unreadable old path")


def _indent(text: str) -> str:
    return "".join(f"    {line}\n" for line in text.splitlines())


def _row_case(repo: Path, row: tuple, scenario: str) -> subprocess.CompletedProcess[str]:  # type: ignore[type-arg]
    sid, old, new, old_path, new_path = row
    base = {} if scenario == "ghost base" else {old_path: F}
    _seed(repo, sid, "", base, {old: {}})
    head: dict[str, str | None] = {old_path: None, new_path: F}
    if scenario == "old def survives":
        head[old_path] = F
    if scenario == "ambiguous new def":
        head[new_path] = f"try:\n{_indent(F)}except OSError:\n{_indent(F)}"
    _files(repo, "", head)
    if scenario == "unreadable old path":
        (repo / old_path).symlink_to(repo / new_path)
    _put(repo, sid, {new: {}})
    return _run(repo)


@pytest.mark.parametrize("scenario", SCENARIOS)
@pytest.mark.parametrize("row", ROWS, ids=[f"{r[0]}-{r[3].rsplit('/', 2)[-2]}" for r in ROWS])
def test_old_site_absence_by_key_shape(repo: Path, row: tuple, scenario: str) -> None:  # type: ignore[type-arg]
    res = _row_case(repo, row, scenario)
    if scenario == "moved":
        assert res.returncode == 0, _out(res)
        assert len(_moved_lines(res)) == 1
    else:
        assert res.returncode == 1, _out(res)
        assert not _moved_lines(res)


# --- the one verdict per grown key (the choke point) ---------------------------------------------


def test_every_grown_key_reaches_one_verdict(repo: Path) -> None:
    _seed(repo, CSV, CSV_ROOT, {"p/old.py": F}, {"p/old.py::f": {}})
    _files(repo, CSV_ROOT, {"p/old.py": None, "p/new.py": F})
    _put(repo, CSV, {"p/new.py::f": {}, "p/ok.py::k": {}, "p/bad.py::h": {}})
    decision = "owner 2026-11-20 approved for this test"
    rows = f'{{ key = "p/ok.py::k", decision = "{decision}" }}'
    reg = _registry({"a": A, CSV: BL}).replace(
        f'baseline = "{BL}"\n', f'baseline = "{BL}"\napproved_growth = [{rows}]\n'
    )
    _write(repo, REG, reg)
    res = _run(repo)
    assert res.returncode == 1, _out(res)
    assert len(_moved_lines(res)) == 1
    assert "approved growth p/ok.py::k" in res.stdout
    failing = " ".join(line for line in res.stderr.splitlines() if "FAIL" in line)
    assert "p/bad.py::h" in failing and "p/new.py::f" not in failing and "p/ok.py::k" not in failing


# --- A23: the base checker never imports the head's helpers --------------------------------------

CHECKER_FILES = (
    "scripts/dev/ratchet_check.py",
    "tests/sentry/_ratchet.py",
    MOVES,
    *(
        f"tests/sentry/ratchet/{p.name}"
        for p in sorted((ROOT / "tests/sentry/ratchet").glob("_*.py"))
    ),
)


def _install(dest: Path) -> None:
    for rel in CHECKER_FILES:
        (dest / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT / rel, dest / rel)


@pytest.fixture
def base_checker(tmp_path_factory: pytest.TempPathFactory, repo: Path) -> Path:
    """A copy of the checker outside the repo (the base run) and one inside it (the head run)."""
    outside = tmp_path_factory.mktemp("base-checker")
    _install(outside)
    _install(repo)
    return outside


def _run_with(script: Path, repo: Path) -> subprocess.CompletedProcess[str]:
    argv = [sys.executable, str(script), "--root", str(repo), "--base", "HEAD"]
    env = {**os.environ, "DECOY_RATCHET_AS_BASE": "1"}  # one checker per run: no nested base run
    return subprocess.run(argv, capture_output=True, text=True, env=env)


def _swap_on_head(repo: Path, rel: str, old: str, new: str) -> None:
    text = (repo / rel).read_text(encoding="utf-8")
    assert old in text
    _write(repo, rel, text.replace(old, new))


def test_a_head_moves_stub_cannot_excuse_an_unrelated_swap(repo: Path, base_checker: Path) -> None:
    other = "def f(x):\n    return x * 2\n"
    _seed(repo, CSV, CSV_ROOT, {"p/old.py": F}, {"p/old.py::f": {}})
    _files(repo, CSV_ROOT, {"p/old.py": None, "p/new.py": other})
    _put(repo, CSV, {"p/new.py::f": {}})
    needle = "proof = proves(olds[old], news[new]) if entry_match(lost[old], grown[new]) else None"
    _swap_on_head(repo, MOVES, needle, 'proof = "stub"')
    assert _run_with(repo / "scripts/dev/ratchet_check.py", repo).returncode == 0, (
        "the stub must make the head checker blind"
    )
    _red(_run_with(base_checker / "scripts/dev/ratchet_check.py", repo), "p/new.py::f")


def test_a_head_identity_table_cannot_classify_a_key_for_the_base(
    repo: Path, base_checker: Path
) -> None:
    sid = "output-name-allow"  # no inference in the base table
    assert sid in ident.NO_INFERENCE
    _seed(repo, sid, CSV_ROOT, {"p/old.py": F}, {"p/old.py::f": {}})
    _files(repo, CSV_ROOT, {"p/old.py": None, "p/new.py": F})
    _put(repo, sid, {"p/new.py::f": {}})
    anchor = '    "module-size": Identity("F", ""),\n'
    _swap_on_head(repo, IDENTITY, anchor, anchor + f'    "{sid}": Identity("FQ", "{CSV_ROOT}"),\n')
    assert _run_with(repo / "scripts/dev/ratchet_check.py", repo).returncode == 0, (
        "the table edit must make the head checker admit it"
    )
    _red(_run_with(base_checker / "scripts/dev/ratchet_check.py", repo), "p/new.py::f")


# --- P1: a passing check never raises the head total ---------------------------------------------

POOL = [(f, n) for f in ("p/a.py", "p/b.py") for n in ("f", "g")]
KEYS = [f"{f}::{n}" for f, n in POOL]


def _defs(present: set[tuple[str, str]], file: str) -> str | None:
    names = [n for f, n in POOL if f == file and (f, n) in present]
    return "".join(f"def {n}(x):\n    return x + 1\n" for n in names) or None


def _total(entries: dict[str, dict[str, object]]) -> int:
    return sum(e.get("max", 1) for e in entries.values())  # type: ignore[misc]


@settings(
    derandomize=True,
    max_examples=40,
    deadline=None,
    suppress_health_check=list(HealthCheck),
)
@given(
    base=st.dictionaries(st.sampled_from(KEYS), st.integers(1, 3)),
    head=st.dictionaries(st.sampled_from(KEYS), st.one_of(st.none(), st.integers(1, 3))),
    present=st.sets(st.sampled_from(POOL)),
)
def test_a_passing_check_never_raises_the_head_total(
    base: dict[str, int], head: dict[str, int | None], present: set[tuple[str, str]]
) -> None:
    def entries(side: dict[str, int | None]) -> dict[str, dict[str, object]]:
        return {k: ({} if v is None else {"max": v}) for k, v in side.items()}

    with tempfile.TemporaryDirectory() as tmp:
        repo = Path(tmp)
        _git(repo, "init", "-q", "-b", "main")
        _write(repo, A, _baseline("a", ["m::f"]))
        everything = {f: _defs(set(POOL), f) or "" for f, _ in POOL}
        _seed(repo, CSV, CSV_ROOT, everything, entries(base))  # type: ignore[arg-type]
        for file in {f for f, _ in POOL}:
            _files(repo, CSV_ROOT, {file: _defs(present, file)})
        _put(repo, CSV, entries(head))
        findings, _ = _ratchet.check(repo, "HEAD")
        if findings:
            return
        assert _total(entries(head)) <= _total(entries(base))


# --- planned doc renames: a path key follows git's rename of an identical file --------------------

DOCS, DOCS_NEW, DOC_SID = "docs/release/smoke-log.md", "docs/records/smoke-log.md", "old-org-refs"


def _doc_rename(repo: Path, edited: bool) -> None:
    _seed(repo, DOC_SID, "", {DOCS: "run 1\n"}, {DOCS: {"count": 18}})
    (repo / DOCS).unlink()
    _write(repo, DOCS_NEW, "run 1\n" + ("run 2\n" if edited else ""))
    _put(repo, DOC_SID, {DOCS_NEW: {"count": 18}})
    _git(repo, "add", "-A")


def test_an_unchanged_doc_rename_follows_its_baseline_key(repo: Path) -> None:
    _doc_rename(repo, edited=False)
    res = _run(repo)
    assert res.returncode == 0, _out(res)
    assert any(DOCS_NEW in line for line in _moved_lines(res))


def test_an_edited_doc_rename_stays_growth(repo: Path) -> None:
    _doc_rename(repo, edited=True)
    _red(_run(repo), DOCS_NEW)


def test_a_doc_rename_with_a_raised_count_stays_growth(repo: Path) -> None:
    _doc_rename(repo, edited=False)
    _put(repo, DOC_SID, {DOCS_NEW: {"count": 19}})
    _git(repo, "add", "-A")
    _red(_run(repo), DOCS_NEW)
