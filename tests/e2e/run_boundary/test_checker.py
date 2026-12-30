"""The checker of the corpus (P0-2, P0-3, P0-5): `scripts/dev/check_run_boundary.py`.

Each case builds a scratch git repo that holds the comparator, a budget file and two records,
changes it the way a slice would, and runs the real script against the base commit.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[3]
SCRIPT = REPO / "scripts" / "dev" / "check_run_boundary.py"
FOLDER = Path("tests") / "e2e" / "run_boundary"
BUDGETS = """
[L2]
note = "none"
[SR-C1]
must_differ = ["alpha:json/native_route/declines"]
may_differ = ["*:json/native_route/declines"]
[PG1]
may_differ = ["beta:progress_events"]
"""
ALPHA = {"exit_code": 0, "json": {"native_route": {"label": "x"}}, "tree": {"out/a.csv": "aa"}}
BETA = {"exit_code": 0, "json": None, "tree": {"out/b.csv": "bb"}, "progress_events": ["e1"]}


def git(root: Path, *args: str) -> None:
    env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t",
           "GIT_COMMITTER_EMAIL": "t@t"}  # fmt: skip
    subprocess.run(
        [
            "git",
            "-c",
            "core.hooksPath=/dev/null",
            "-c",
            "commit.gpgsign=false",
            "-C",
            str(root),
            *args,
        ],
        check=True,
        capture_output=True,
        env=env,
    )


def write(root: Path, name: str, record: dict) -> None:
    (root / FOLDER / "records").mkdir(parents=True, exist_ok=True)
    (root / FOLDER / "records" / f"{name}.json").write_text(json.dumps(record), encoding="utf-8")


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    root = tmp_path / "scratch"
    (root / FOLDER).mkdir(parents=True)
    shutil.copy(REPO / FOLDER / "_diff.py", root / FOLDER / "_diff.py")
    (root / FOLDER / "budgets.toml").write_text(BUDGETS, encoding="utf-8")
    write(root, "alpha", ALPHA)
    write(root, "beta", BETA)
    (root / "src").mkdir()
    (root / "src" / "mod.py").write_text("x = 1\n", encoding="utf-8")
    git(root, "init", "-q")
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "base")
    return root


def check(root: Path, slice_id: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(SCRIPT), "--root", str(root), "--base", "HEAD", "--slice", slice_id],
        capture_output=True,
        text=True,
        check=False,
    )


def test_no_change_passes(repo: Path) -> None:
    assert check(repo, "L2").returncode == 0


def test_a_seeded_digest_diff_fails(repo: Path) -> None:
    """P0-2: one file digest changed by hand."""
    write(repo, "alpha", {**ALPHA, "tree": {"out/a.csv": "ab"}})
    done = check(repo, "L2")
    assert done.returncode == 1
    assert "alpha: tree/out/a.csv differs outside the budget" in done.stdout


def test_a_diff_inside_the_budget_passes(repo: Path) -> None:
    write(repo, "alpha", {**ALPHA, "json": {"native_route": {"label": "x", "declines": []}}})
    assert check(repo, "SR-C1").returncode == 0


def test_a_sibling_of_the_budgeted_key_fails(repo: Path) -> None:
    both = {"label": "y", "declines": []}
    write(repo, "alpha", {**ALPHA, "json": {"native_route": both}})
    done = check(repo, "SR-C1")
    assert done.returncode == 1
    assert "alpha: json/native_route/label differs outside the budget" in done.stdout


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ({"json": {"applicable": True}}, {"json": {"applicable": 1}}),
        ({"json": {"applicable": 1}}, {"json": {"applicable": 1.0}}),
        ({"json": {"k": ["a"]}}, {"json": {"k": {"0": "a"}}}),
    ],
    ids=["bool-int", "int-float", "array-object"],
)
def test_json_type_and_container_changes_are_diffs(repo: Path, old: dict, new: dict) -> None:
    write(repo, "alpha", {**ALPHA, **old})
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "seed")
    write(repo, "alpha", {**ALPHA, **new})
    assert check(repo, "L2").returncode == 1


def test_an_array_and_an_object_with_a_bracket_key_are_different(repo: Path) -> None:
    write(repo, "alpha", {**ALPHA, "outputs": ["x"]})
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "seed")
    write(repo, "alpha", {**ALPHA, "outputs": {"[0]": "x"}})
    assert check(repo, "L2").returncode == 1


def test_a_key_that_holds_a_slash_does_not_satisfy_a_nested_entry(repo: Path) -> None:
    """SR-C1 must differ at json/native_route/declines; a literal key of that text is not it."""
    write(repo, "alpha", {**ALPHA, "json": {**ALPHA["json"], "native_route/declines": []}})
    done = check(repo, "SR-C1")
    assert done.returncode == 1
    assert "alpha:json/native_route/declines has no diff" in done.stdout
    assert "differs outside the budget" in done.stdout  # and the literal key is itself a diff


def test_a_source_file_moved_out_of_src_still_counts_as_a_src_change(repo: Path) -> None:
    git(repo, "mv", "src/mod.py", "moved_mod.py")
    write(repo, "gamma", ALPHA)
    git(repo, "add", "-A")
    done = check(repo, "L2")
    assert done.returncode == 1
    assert "gamma: new scenario in a change that touches src/" in done.stdout


@pytest.mark.serial  # the resource scanner reads the budgets.toml name as a time budget
def test_the_shipped_budget_file_loads_through_the_checker_for_every_slice(repo: Path) -> None:
    """The real `budgets.toml`, not a stand-in: a header the checker rejects exits 2."""
    shutil.copy(REPO / FOLDER / "budgets.toml", repo / FOLDER / "budgets.toml")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "real budgets")
    ids = list(tomllib.loads((repo / FOLDER / "budgets.toml").read_text(encoding="utf-8")))
    assert {"P0", "SR-C1", "INTL-IDS.1", "82-E3b"} <= set(ids)
    for slice_id in ids:
        assert check(repo, slice_id).returncode != 2, slice_id


_DIGEST = "out/run/_decoy_publication.json"
_LITERAL = f"""
[REL]
must_differ = ["alpha:tree/'{_DIGEST}'"]
"""


def _with_literal_budget(repo: Path) -> None:
    write(repo, "alpha", {**ALPHA, "tree": {"out/a.csv": "aa", _DIGEST: "d1"}})
    (repo / FOLDER / "budgets.toml").write_text(_LITERAL, encoding="utf-8")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "a budget that names one tree key")


def test_a_quoted_segment_names_a_key_that_holds_a_slash(repo: Path) -> None:
    _with_literal_budget(repo)
    write(repo, "alpha", {**ALPHA, "tree": {"out/a.csv": "aa", _DIGEST: "d2"}})
    done = check(repo, "REL")
    assert done.returncode == 0, done.stdout


@pytest.mark.parametrize("digest", ["d1", "d2"], ids=["instead of the digest", "beside it"])
def test_another_tree_leaf_does_not_pass_for_the_named_one(repo: Path, digest: str) -> None:
    _with_literal_budget(repo)
    write(repo, "alpha", {**ALPHA, "tree": {"out/a.csv": "ab", _DIGEST: digest}})
    done = check(repo, "REL")
    assert done.returncode == 1
    assert "alpha: tree/out/a.csv differs outside the budget" in done.stdout


@pytest.mark.parametrize(
    "path", ["tree/'out/a.csv", "tree/'out'a", "tree/''", "tree/", "tree/'out/a.csv'\\n"]
)
def test_a_broken_quoted_segment_is_a_budget_that_cannot_be_read(repo: Path, path: str) -> None:
    (repo / FOLDER / "budgets.toml").write_text(
        f'[BAD]\nmay_differ = ["alpha:{path}"]\n', encoding="utf-8"
    )
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "broken")
    assert check(repo, "BAD").returncode == 2


_NOT_A_CHANGED_DIGEST = {
    "the file is gone": ({_DIGEST: "d1"}, {}),
    "the file is new": ({}, {_DIGEST: "d2"}),
    "it became an object": ({_DIGEST: "d1"}, {_DIGEST: {"kind": "d2"}}),
    "it became an empty object": ({_DIGEST: "d1"}, {_DIGEST: {}}),
    "it became a number": ({_DIGEST: "d1"}, {_DIGEST: 2}),
}


@pytest.mark.parametrize("case", sorted(_NOT_A_CHANGED_DIGEST))
def test_a_quoted_key_has_to_be_one_value_that_changed(repo: Path, case: str) -> None:
    before, after = _NOT_A_CHANGED_DIGEST[case]
    write(repo, "alpha", {**ALPHA, "tree": {"out/a.csv": "aa", **before}})
    (repo / FOLDER / "budgets.toml").write_text(_LITERAL, encoding="utf-8")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "seed")
    write(repo, "alpha", {**ALPHA, "tree": {"out/a.csv": "aa", **after}})
    done = check(repo, "REL")
    assert done.returncode == 1, done.stdout


def test_a_must_differ_entry_with_no_diff_fails(repo: Path) -> None:
    done = check(repo, "SR-C1")
    assert done.returncode == 1
    assert "alpha:json/native_route/declines has no diff" in done.stdout


def test_a_deleted_scenario_fails(repo: Path) -> None:
    """P0-3."""
    (repo / FOLDER / "records" / "beta.json").unlink()
    done = check(repo, "PG1")
    assert done.returncode == 1
    assert "beta: scenario deleted" in done.stdout


def test_a_new_scenario_fails_when_the_change_touches_src(repo: Path) -> None:
    write(repo, "gamma", ALPHA)
    assert check(repo, "L2").returncode == 0  # a tests-only change may add one
    (repo / "src" / "mod.py").write_text("x = 2\n", encoding="utf-8")
    done = check(repo, "L2")
    assert (
        done.returncode == 1 and "gamma: new scenario in a change that touches src/" in done.stdout
    )


def test_a_slice_cannot_edit_its_own_budget(repo: Path) -> None:
    """P0-5: the widened budget would cover the diff, and the edit is refused all the same."""
    (repo / "src" / "mod.py").write_text("x = 2\n", encoding="utf-8")
    write(repo, "alpha", {**ALPHA, "exit_code": 1})
    (repo / FOLDER / "budgets.toml").write_text(
        BUDGETS.replace('note = "none"', 'may_differ = ["alpha:exit_code"]'), encoding="utf-8"
    )
    done = check(repo, "L2")
    assert done.returncode == 1
    assert "budgets.toml is edited in a change that touches src/" in done.stdout
    assert "alpha: exit_code differs outside the budget" in done.stdout  # the base budget rules


@pytest.mark.parametrize("path", ["json/", "/json", "json//native_route"])
def test_a_budget_path_with_an_empty_segment_is_a_setup_error(repo: Path, path: str) -> None:
    (repo / FOLDER / "budgets.toml").write_text(
        f'[L2]\nmust_differ = ["alpha:{path}"]\n', encoding="utf-8"
    )
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "bad budget")
    write(repo, "alpha", {**ALPHA, "json": {"native_route": {"label": "y"}}})
    assert check(repo, "L2").returncode == 2


def test_an_unknown_slice_is_a_setup_error(repo: Path) -> None:
    assert check(repo, "NOPE").returncode == 2
