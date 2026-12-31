"""The CI test parts (`--part K/N`) together are the whole suite: no file twice, none missing."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

from tests import ci_parts
from tests.child_env import child_env
from tests.sentry.tooling import _ci_lanes as lanes

ROOT = Path(__file__).resolve().parents[3]


def _config(part: str | None) -> SimpleNamespace:
    return SimpleNamespace(rootpath=ROOT, getoption=lambda _name: part)


def _ci_part_count() -> int:
    job = lanes.load(ROOT).workflows["ci.yml"]["jobs"]["pytest-part"]
    return len(job["strategy"]["matrix"]["part"])


def test_every_test_file_of_the_suite_runs_in_exactly_one_part() -> None:
    count = _ci_part_count()
    files = [p for p in (ROOT / "tests").rglob("*.py") if ci_parts.is_test_file(p)]
    assert len(files) > 500, "the listing lost the suite"
    for path in files:
        runs = [
            k
            for k in range(1, count + 1)
            if not ci_parts.pytest_ignore_collect(path, _config(f"{k}/{count}"))
        ]
        assert len(runs) == 1, (path, runs)


def test_without_a_part_nothing_is_left_out() -> None:
    assert ci_parts.pytest_ignore_collect(Path(__file__), _config(None)) is None


def test_pytest_collects_each_test_of_a_tree_in_one_part(tmp_path: Path) -> None:
    """Through pytest itself, with files in nested folders and both file name patterns."""
    (tmp_path / "conftest.py").write_text(
        "from tests.ci_parts import pytest_addoption, pytest_ignore_collect\n", encoding="utf-8"
    )
    (tmp_path / "pytest.ini").write_text("[pytest]\n", encoding="utf-8")
    names = [f"test_{n}.py" for n in "abcdefgh"] + ["deep/down/test_i.py", "deep/j_test.py"]
    for index, name in enumerate(names):
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"def test_{index}():\n    pass\n", encoding="utf-8")

    def collected(*extra: str) -> list[str]:
        done = subprocess.run(
            [
                sys.executable,
                "-m",
                "pytest",
                "--collect-only",
                "-q",
                "-p",
                "no:cacheprovider",
                *extra,
            ],
            cwd=tmp_path,
            env=child_env(drop_prefixes=("PYTEST_",)) | {"PYTHONPATH": str(ROOT)},
            capture_output=True,
            text=True,
            timeout=120,
            check=False,
        )
        return sorted(line for line in done.stdout.splitlines() if "::" in line)

    whole = collected()
    first, second = collected("--part", "1/2"), collected("--part", "2/2")
    assert len(whole) == len(names)
    assert first and second and not set(first) & set(second)
    assert sorted(first + second) == whole
