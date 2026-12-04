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
    valid = "owner 2026-12-04 retire the old sentry row"
    _write(repo, REG, _row() + f'\n[retired]\nx = "{valid}"\n')
    res = _run(repo)
    assert res.returncode == 0, res.stdout + res.stderr
    _write(repo, REG, _row() + '\n[retired]\nx = "soon"\n')
    res = _red(repo, "retired x: not a dated owner decision")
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
