"""RG-C1a-1: ``ratchet_check.py`` rejects a registry that is gone, unsafe or outside its schema.

Each case builds a scratch git repo, commits a base, edits the tree and runs the real script.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest
from tests.sentry.layout import REGISTRY_PATH_CASES
from tests.sentry.ratchet import _integrity as helper

ROOT = Path(__file__).resolve().parents[3]
SCRIPT = ROOT / "scripts" / "dev" / "ratchet_check.py"
BASELINE_DIR = "tests/sentry/baselines"
REG = "scripts/dev/sentry_registry.toml"
A = f"{BASELINE_DIR}/a.json"
REASON = "reviewed on 2026-12-04, tracked for removal"
# The refused older word, built from parts so no literal old-form decision is in the tree.
OLD = "own" + "er"
ROW_TAIL = 'kind = "from_scan"\n'


def _git(repo: Path, *args: str) -> None:
    subprocess.run(
        ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t", *args],
        check=True,
        capture_output=True,
    )


def _row(path: str = A, tail: str = ROW_TAIL) -> str:
    return f'[[sentry]]\nid = "a"\nbaseline = {json.dumps(path)}\n{tail}'


def _write(repo: Path, rel: str, text: str) -> None:
    (repo / rel).parent.mkdir(parents=True, exist_ok=True)
    (repo / rel).write_text(text, encoding="utf-8")


def _commit_base(repo: Path) -> None:
    _git(repo, "init", "-q", "-b", "main")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "base")


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    _write(tmp_path, REG, _row())
    doc = {"sentry_id": "a", "created_in": "S0", "entries": {"m::f": {"reason": REASON}}}
    _write(tmp_path, A, json.dumps(doc))
    _commit_base(tmp_path)
    return tmp_path


def _run(root: Path) -> subprocess.CompletedProcess[str]:
    argv = [sys.executable, str(SCRIPT), "--root", str(root), "--base", "HEAD"]
    return subprocess.run(argv, capture_output=True, text=True)


def _red(repo: Path, needle: str) -> subprocess.CompletedProcess[str]:
    res = _run(repo)
    assert res.returncode == 1, res.stdout + res.stderr
    assert needle in res.stderr, res.stderr
    return res


@pytest.mark.parametrize(
    ("name", "path", "safe"), REGISTRY_PATH_CASES, ids=[c[0] for c in REGISTRY_PATH_CASES]
)
def test_safe_path_table(name: str, path: str, safe: bool) -> None:
    assert helper.safe_path(path, BASELINE_DIR) is safe, name


@pytest.mark.parametrize(
    "path",
    [f"{BASELINE_DIR}/sub/../a.json", f"{BASELINE_DIR}/a\\b.json"],
    ids=["dotdot that stays inside", "backslash separator"],
)
def test_dotdot_and_backslash_below_baseline_dir_fail(repo: Path, path: str) -> None:
    _write(repo, REG, _row(path))
    _red(repo, f"is outside {BASELINE_DIR}/")


@pytest.mark.parametrize(
    "path",
    [f"/{BASELINE_DIR}/a.json", "docs/example.json", "tests/sentry/baselines-old/a.json"],
    ids=["absolute", "outside", "sibling with the same prefix"],
)
def test_absolute_and_outside_baseline_paths_fail(repo: Path, path: str) -> None:
    _write(repo, REG, _row(path))
    _red(repo, f"is outside {BASELINE_DIR}/")


def test_trailing_slash_baseline_fails_without_a_traceback(repo: Path) -> None:
    _write(repo, REG, _row(f"{BASELINE_DIR}/"))
    res = _red(repo, f"is outside {BASELINE_DIR}/")
    assert "Traceback" not in res.stderr


def test_deleted_registry_file_fails(repo: Path) -> None:
    (repo / REG).unlink()
    _red(repo, f"registry: {REG} is missing")


def test_emptied_registry_file_fails(repo: Path) -> None:
    _write(repo, REG, "")
    _red(repo, f"registry: {REG} is empty")


@pytest.mark.parametrize(
    ("tail", "needle"),
    [
        ("", "a: kind must be one of from_file, from_scan, json"),
        ("kind = []\n", "a: kind must be one of from_file, from_scan, json"),
        ("kind = {}\n", "a: kind must be one of from_file, from_scan, json"),
        ('kind = "bogus"\n', "a: kind must be one of from_file, from_scan, json"),
        ('kind = "json"\n', "a: a json row needs a consumer file"),
        ('kind = "from_scan"\nconsumer = "x.py"\n', "a: consumer is only for json rows"),
        ('kind = "json"\nconsumer = 3\n', "a: a json row needs a consumer file"),
        ('kind = "from_scan"\ncolour = "red"\n', "a: unknown registry key colour"),
    ],
    ids=[
        "missing kind",
        "list kind",
        "dict kind",
        "unknown kind",
        "json no consumer",
        "consumer on from_scan",
        "consumer not a string",
        "unknown row key",
    ],
)
def test_cli_integrity_rejects_invalid_kind_or_consumer(repo: Path, tail: str, needle: str) -> None:
    _write(repo, REG, _row(tail=tail))
    assert "Traceback" not in _red(repo, needle).stderr


def test_decision_table_value_must_be_a_decision_string(repo: Path) -> None:
    valid = "decided 2026-12-04 retire the old sentry row"
    _write(repo, REG, _row() + f'\n[retired]\nx = "{valid}"\n')
    res = _run(repo)
    assert res.returncode == 0, res.stdout + res.stderr
    _write(repo, REG, _row() + '\n[retired]\nx = "soon"\n')
    res = _red(repo, "retired x: not a dated decision (decided YYYY-MM-DD <text>)")
    assert res.stderr.count("retired x") == 1


def test_listed_base_registry_read_failure_fails(tmp_path: Path) -> None:
    """A base registry that is a link cannot anchor the comparison: one `base` line, exit 1."""
    _write(tmp_path, "elsewhere.toml", _row())
    (tmp_path / REG).parent.mkdir(parents=True)
    (tmp_path / REG).symlink_to(tmp_path / "elsewhere.toml")
    _commit_base(tmp_path)
    (tmp_path / REG).unlink()
    _write(tmp_path, REG, _row())
    res = _red(tmp_path, f"cannot read {REG} from the base commit")
    assert [ln for ln in res.stderr.splitlines() if "FAIL" in ln] == [
        f"ratchet: FAIL cannot read {REG} from the base commit"
    ]


def test_live_cli_registry_kinds_and_consumers_pass() -> None:
    doc, problems = helper.validate_registry((ROOT / REG).read_text(encoding="utf-8"))
    assert problems == []
    rows = doc["sentry"]
    assert rows and all(r["kind"] in {"json", "from_scan", "from_file"} for r in rows)
    assert _run(ROOT).returncode == 0


# RG-C1a-2: removed rows, retirements and shrinking splits.

BDIR = f"{BASELINE_DIR}/"


def _inv(sid: str, keys: dict[str, object], created_in: object = "S0") -> str:
    entries = {k: {"reason": REASON, **(v if isinstance(v, dict) else {})} for k, v in keys.items()}
    return json.dumps({"sentry_id": sid, "created_in": created_in, "entries": entries})


def _rows(ids: list[str], tail: str = "") -> str:
    reg = "".join(f'[[sentry]]\nid = "{i}"\nbaseline = "{BDIR}{i}.json"\n{ROW_TAIL}\n' for i in ids)
    return reg + tail


def _tree(repo: Path, invs: dict[str, dict[str, object]], tail: str = "") -> None:
    """Write the registry and baselines for ``invs`` into ``repo``, dropping old baselines."""
    for old in (repo / BASELINE_DIR).glob("*.json"):
        old.unlink()
    for sid, keys in invs.items():
        _write(repo, f"{BDIR}{sid}.json", _inv(sid, keys))
    _write(repo, REG, _rows(sorted(invs), tail))


@pytest.fixture
def two(tmp_path: Path) -> Path:
    """A base commit holding sentry ``a`` with keys f, g, h."""
    _tree(tmp_path, {"a": {"m::f": {}, "m::g": {}, "m::h": {}}})
    _commit_base(tmp_path)
    return tmp_path


def _fails(res: subprocess.CompletedProcess[str]) -> list[str]:
    assert "Traceback" not in res.stderr, res.stderr
    return [ln for ln in res.stderr.splitlines() if "ratchet: FAIL" in ln]


def test_shrinking_split_drops_a_key_and_passes(two: Path) -> None:
    """Donor keys f, g, h; two successors keep f and g; h is gone."""
    _tree(two, {"a1": {"m::f": {}}, "a2": {"m::g": {}}})
    res = _run(two)
    assert res.returncode == 0, res.stdout + res.stderr


def test_removed_registry_row_without_retirement_fails(two: Path) -> None:
    _tree(two, {"z": {}})
    res = _run(two)
    assert res.returncode == 1
    assert _fails(res) == [
        "ratchet: FAIL a: removed from the registry without a fresh [retired] decision"
        " or a key moved to a new sentry"
    ]


def test_removed_registry_row_with_dated_retirement_passes(two: Path) -> None:
    decision = "decided 2026-12-04 retire the old sentry row"
    _tree(two, {"z": {}}, f'\n[retired]\na = "{decision}"\n')
    res = _run(two)
    assert res.returncode == 0, res.stdout + res.stderr
    assert f"decision retired a: {decision}" in res.stdout


@pytest.mark.parametrize(
    "text",
    [
        "decided 2026-12-04 todo",
        "soon",
        "decided 2026-12-04 tbd...",
        f"{OLD} 2026-12-04 retire the old sentry row",
    ],
)
def test_retirement_with_placeholder_reason_fails(two: Path, text: str) -> None:
    _tree(two, {"z": {}}, f'\n[retired]\na = "{text}"\n')
    res = _run(two)
    assert res.returncode == 1
    refused = "ratchet: FAIL retired a: not a dated decision (decided YYYY-MM-DD <text>)"
    assert refused in _fails(res)
    assert any("a: removed from the registry" in ln for ln in _fails(res))


def test_retirement_already_in_the_base_does_not_excuse_a_row(tmp_path: Path) -> None:
    decision = "decided 2026-12-04 retire the old sentry row"
    _tree(tmp_path, {"a": {"m::f": {}}}, f'\n[retired]\na = "{decision}"\n')
    _commit_base(tmp_path)
    _tree(tmp_path, {"z": {}}, f'\n[retired]\na = "{decision}"\n')
    assert any("a: removed from the registry" in ln for ln in _fails(_run(tmp_path)))


def test_two_removed_ids_cannot_share_one_successor_key(tmp_path: Path) -> None:
    _tree(tmp_path, {"a": {"m::f": {}}, "b": {"m::f": {}}})
    _commit_base(tmp_path)
    _tree(tmp_path, {"c": {"m::f": {}}})
    res = _run(tmp_path)
    assert res.returncode == 1
    assert "ratchet: FAIL replacement or split: key m::f has more than one removed donor" in (
        _fails(res)
    )


def test_split_cannot_copy_one_allowance_to_two_successors(two: Path) -> None:
    _tree(two, {"a1": {"m::f": {}, "m::g": {}}, "a2": {"m::f": {}}})
    res = _run(two)
    assert res.returncode == 1
    assert "ratchet: FAIL replacement or split of a adds key(s): m::f" in _fails(res)


def test_donor_that_supplies_no_key_fails(tmp_path: Path) -> None:
    _tree(tmp_path, {"a": {"m::f": {}}, "b": {"m::g": {}}})
    _commit_base(tmp_path)
    _tree(tmp_path, {"c": {"m::f": {}}})
    assert [ln.split(" removed ")[0] for ln in _fails(_run(tmp_path))] == ["ratchet: FAIL b:"]


@pytest.mark.parametrize(
    ("base_max", "head_max", "red"),
    [(3, 3, False), (3, 2, False), (3, 4, True), (3, None, True)],
    ids=["kept", "lowered", "raised", "dropped"],
)
def test_split_successor_raising_max_fails(
    tmp_path: Path, base_max: int, head_max: int | None, red: bool
) -> None:
    _tree(tmp_path, {"a": {"m::f": {"reason": REASON, "max": base_max}}})
    _commit_base(tmp_path)
    head = {"reason": REASON} | ({} if head_max is None else {"max": head_max})
    _tree(tmp_path, {"a1": {"m::f": head}})
    res = _run(tmp_path)
    assert (res.returncode == 1) is red, res.stdout + res.stderr
    if red:
        assert "a1 raised" not in res.stderr
        assert "ratchet: FAIL replacement or split of a raised or dropped max for key(s): m::f" in (
            _fails(res)
        )


def test_new_baseline_without_created_in_fails(two: Path) -> None:
    _tree(two, {"a": {"m::f": {}, "m::g": {}, "m::h": {}}})
    _write(two, f"{BDIR}a.json", _inv("a", {"m::f": {}}, created_in=""))
    assert any("baseline is not UTF-8 JSON" in ln for ln in _fails(_run(two)))


@pytest.mark.parametrize(
    "base_file",
    ["not json", "[]", '{"entries": []}', '{"entries": "x"}', None],
    ids=["not json", "list", "entries list", "entries string", "absent"],
)
def test_unreadable_donor_baseline_fails_without_a_traceback(
    tmp_path: Path, base_file: str | None
) -> None:
    _tree(tmp_path, {"a": {"m::f": {}}})
    if base_file is None:
        (tmp_path / f"{BDIR}a.json").unlink()
    else:
        _write(tmp_path, f"{BDIR}a.json", base_file)
    _commit_base(tmp_path)
    _tree(tmp_path, {"z": {}})
    res = _run(tmp_path)
    assert res.returncode == 1
    assert any("a: removed from the registry" in ln for ln in _fails(res))


@pytest.mark.parametrize("entries", ["[]", '"x"', "3", "null"])
def test_successor_with_odd_entries_fails_without_a_traceback(two: Path, entries: str) -> None:
    _tree(two, {"z": {}})
    _write(two, f"{BDIR}z.json", '{"sentry_id": "z", "created_in": "S0", "entries": %s}' % entries)
    res = _run(two)
    assert res.returncode == 1
    assert _fails(res)


@pytest.mark.parametrize("entry", ["[]", "3", '"x"', "null"])
def test_donor_entries_that_are_not_objects_fail_cleanly(tmp_path: Path, entry: str) -> None:
    _tree(tmp_path, {"a": {"m::f": {}}})
    text = '{"sentry_id": "a", "created_in": "S0", "entries": {"m::f": %s}}' % entry
    _write(tmp_path, f"{BDIR}a.json", text)
    _commit_base(tmp_path)
    _tree(tmp_path, {"z": {"m::f": {"max": 1}}})
    res = _run(tmp_path)
    assert res.returncode == 1
    assert any(f"{BDIR}a.json: baseline is not UTF-8 JSON" in ln for ln in _fails(res))


BAD = "baseline is not UTF-8 JSON with a created_in string and an entries object"
BAD_BASE_FILES = [
    pytest.param(b"not json", id="invalid json"),
    pytest.param(b'{"created_in": "S0"}', id="no entries key"),
    pytest.param(b'{"entries": {}}', id="no created_in"),
    pytest.param(b'{"created_in": "S0", "entries": {"m::f": null}}', id="null entry"),
    pytest.param(b'{"created_in": "S0", "entries": {"m::f": {"max": "3"}}}', id="string max"),
    pytest.param(b'{"created_in": "S0", "entries": {}}\xff', id="non-utf8 bytes"),
    pytest.param(b'{"created_in": "S0", "entries": {"m::f": {"max": 1}}}', id="no reason"),
    pytest.param(
        b'{"created_in": "S0", "entries": {"m::f": {"max": true, "reason": "r"}}}', id="bool max"
    ),
]


def _bad_finding(res: subprocess.CompletedProcess[str]) -> bool:
    return res.returncode == 1 and any(f"{BDIR}a.json: {BAD}" in ln for ln in _fails(res))


@pytest.mark.parametrize("raw", BAD_BASE_FILES)
def test_retained_row_with_a_bad_base_baseline_fails(tmp_path: Path, raw: bytes) -> None:
    _tree(tmp_path, {"a": {}})
    (tmp_path / f"{BDIR}a.json").write_bytes(raw)
    _commit_base(tmp_path)
    _tree(tmp_path, {"a": {}})
    assert _bad_finding(_run(tmp_path))


@pytest.mark.parametrize("raw", BAD_BASE_FILES)
def test_donor_with_a_bad_base_baseline_fails(tmp_path: Path, raw: bytes) -> None:
    _tree(tmp_path, {"a": {"m::f": {}}})
    (tmp_path / f"{BDIR}a.json").write_bytes(raw)
    _commit_base(tmp_path)
    _tree(tmp_path, {"z": {"m::f": {"max": 1}}})
    assert _bad_finding(_run(tmp_path))


@pytest.mark.parametrize("raw", BAD_BASE_FILES)
def test_head_baseline_the_loader_rejects_fails(tmp_path: Path, raw: bytes) -> None:
    _tree(tmp_path, {"a": {}})
    _commit_base(tmp_path)
    (tmp_path / f"{BDIR}a.json").write_bytes(raw)
    assert _bad_finding(_run(tmp_path))
