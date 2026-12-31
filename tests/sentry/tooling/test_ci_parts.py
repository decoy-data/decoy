"""Every test file of the suite runs in exactly one of the CI parts (`--part K/N`).

This is a check over files. That the parts and the serial pass together collect every node id is
a measurement of the collection, not something this sentry repeats.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from tests import ci_parts
from tests.child_env import child_env
from tests.sentry.tooling import _ci_split as split

ROOT = Path(__file__).resolve().parents[3]


def _config(part: str | None) -> SimpleNamespace:
    return SimpleNamespace(rootpath=ROOT, getoption=lambda _name: part)


def test_every_test_file_of_the_suite_runs_in_exactly_one_part() -> None:
    parts = sorted(split.PART_JOBS.values())
    files = [p for p in (ROOT / "tests").rglob("*.py") if ci_parts.is_test_file(p)]
    assert len(files) > 500, "the listing lost the suite"
    for path in files:
        runs = [k for k in parts if not ci_parts.pytest_ignore_collect(path, _config(k))]
        assert len(runs) == 1, (path, runs)


def test_without_a_part_nothing_is_left_out() -> None:
    assert ci_parts.pytest_ignore_collect(Path(__file__), _config(None)) is None


NAMES = [f"test_{n}.py" for n in "abcdefgh"] + ["deep/down/test_i.py", "deep/j_test.py"]


@pytest.fixture
def tree(tmp_path: Path) -> Path:
    """A small suite under `tests/`, in nested folders and both file name patterns."""
    (tmp_path / "conftest.py").write_text(
        "from tests.ci_parts import pytest_addoption, pytest_configure, pytest_ignore_collect\n",
        encoding="utf-8",
    )
    (tmp_path / "pytest.ini").write_text("[pytest]\ntestpaths = tests\n", encoding="utf-8")
    for index, name in enumerate(NAMES):
        path = tmp_path / "tests" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"def test_{index}():\n    pass\n", encoding="utf-8")
    return tmp_path


def _pytest(tree: Path, *args: str) -> subprocess.CompletedProcess[str]:
    # The plugin is the real one: the child imports `tests.ci_parts` from this checkout.
    boot = f"import sys; sys.path.insert(0, {str(ROOT)!r}); import tests.ci_parts, pytest; "
    boot += "sys.exit(pytest.main(sys.argv[1:]))"
    return subprocess.run(
        [sys.executable, "-c", boot, "--collect-only", "-q", "-p", "no:cacheprovider", *args],
        cwd=tree,
        env=child_env(drop_prefixes=("PYTEST_",)),
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )


def _collected(tree: Path, *args: str) -> list[str]:
    done = _pytest(tree, *args)
    assert done.returncode == 0, done.stdout + done.stderr
    return sorted(line for line in done.stdout.splitlines() if "::" in line)


@pytest.mark.parametrize("suite", [["tests"], []], ids=["named", "testpaths"])
def test_pytest_collects_each_test_of_a_tree_in_one_part(tree: Path, suite: list[str]) -> None:
    whole = _collected(tree, *suite)
    first = _collected(tree, *suite, "--part", "1/2")
    second = _collected(tree, *suite, "--part", "2/2")
    assert len(whole) == len(NAMES)
    assert first and second and sorted(first + second) == whole


@pytest.mark.parametrize(
    "args",
    [
        ["tests/test_a.py"],
        ["tests", "tests/test_a.py"],
        ["tests/test_a.py::test_0"],
        ["tests/deep"],
        ["."],
    ],
)
def test_a_part_of_anything_but_the_suite_is_refused(tree: Path, args: list[str]) -> None:
    done = _pytest(tree, *args, "--part", "1/2")
    assert done.returncode == 4 and "--part splits the whole suite" in done.stderr, done.stderr


@pytest.mark.parametrize("part", ["0/2", "3/2", "2", "a/b", "1/0"])
def test_a_part_that_is_not_k_of_n_is_refused(tree: Path, part: str) -> None:
    done = _pytest(tree, "tests", "--part", part)
    assert done.returncode == 4 and "--part takes K/N" in done.stderr, done.stderr
