"""RG-F3: the launch pin check passes only on the D-4 tag, with agreeing pins and versions and a
dated changelog section."""

from __future__ import annotations

import importlib.util
import sys
from collections.abc import Sequence
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
_spec = importlib.util.spec_from_file_location(
    "launch_pin_check", ROOT / "scripts" / "release" / "launch_pin_check.py"
)
assert _spec is not None and _spec.loader is not None
lpc = importlib.util.module_from_spec(_spec)
sys.modules["launch_pin_check"] = lpc
_spec.loader.exec_module(lpc)

TAG = "v0.28.29"
SPEC = f"git+https://github.com/decoy-data/decoy-engine@{TAG}"


def _version() -> str:
    text = (ROOT / "src" / "decoy" / "_version.py").read_text(encoding="utf-8")
    return text.split('__version__ = "')[1].split('"')[0]


class FakeRunner:
    """Answers each step by its argv so no real script or pytest run is needed."""

    def __init__(self, spec_out: str = SPEC + "\n", failing: str | None = None) -> None:
        self.spec_out = spec_out
        self.failing = failing

    def __call__(self, argv: Sequence[str]) -> tuple[int, str]:
        joined = " ".join(argv)
        if "--engine-spec" in joined:
            return 0, self.spec_out
        if self.failing and self.failing in joined:
            return 1, "boom\n"
        if "--version" in joined:
            return 0, f"decoy {_version()}\n"
        return 0, ""


def test_spec_on_the_d4_tag_passes(tmp_path: Path) -> None:
    root = _root(tmp_path, f'__version__ = "{_version()}"\n')
    results = lpc.check(TAG, FakeRunner(), root)
    assert [r.ok for r in results] == [True] * len(results)
    assert lpc.main(["--engine-tag", TAG], runner=FakeRunner(), root=root) == 0


def test_spec_on_another_tag_fails() -> None:
    results = lpc.check("v0.29.0", FakeRunner(), ROOT)
    assert results[0].code == "launch_pin_not_d4_tag"
    assert lpc.main(["--engine-tag", "v0.29.0"], runner=FakeRunner()) == 1


def test_a_failing_agreement_step_fails(tmp_path: Path) -> None:
    # A root of its own: the real changelog has no release date until a release is made.
    root = _root(tmp_path, f'__version__ = "{_version()}"\n')
    for step, needle in (("sentry", "test_ci_lock_installs"), ("lock_check", "lock.sh")):
        results = lpc.check(TAG, FakeRunner(failing=needle), root)
        failed = [r for r in results if not r.ok]
        assert [r.code for r in failed] == ["pin_agreement_failed"]
        assert step in failed[0].line


def test_spec_with_trailing_newline_or_second_line_fails_closed() -> None:
    for out in (SPEC + "\n\n", SPEC + "\nsecond\n", SPEC + "\r\n", "x\n" + SPEC + "\n"):
        results = lpc.check(TAG, FakeRunner(spec_out=out), ROOT)
        assert results[0].code == "launch_pin_not_d4_tag", repr(out)


def test_version_disagreement_names_all_three(tmp_path: Path) -> None:
    root = _root(tmp_path, f'__version__ = "{_version()}"\n')

    def runner(argv: Sequence[str]) -> tuple[int, str]:
        if "--version" in " ".join(argv):
            return 0, "decoy 9.9.9\n"
        return FakeRunner()(argv)

    failed = [r for r in lpc.check(TAG, runner, root) if not r.ok]
    assert [r.code for r in failed] == ["version_disagreement"]
    assert "9.9.9" in failed[0].line and _version() in failed[0].line


def test_bad_tag_is_a_usage_error() -> None:
    assert lpc.main(["--engine-tag", "latest"], runner=FakeRunner()) == 2
    assert lpc.main([], runner=FakeRunner()) == 2


def test_spec_step_failing_on_the_d4_tag_fails_engine_tag() -> None:
    def runner(argv: Sequence[str]) -> tuple[int, str]:
        if "--engine-spec" in " ".join(argv):
            return 1, SPEC + "\n"
        return FakeRunner()(argv)

    assert lpc.check(TAG, runner, ROOT)[0].code == "launch_pin_not_d4_tag"


def _root(
    tmp_path: Path,
    version_py: str | None,
    pyproject: str | None = None,
    changelog: str | None = "## [{version}] - 2027-01-02\n",
) -> Path:
    (tmp_path / "src" / "decoy").mkdir(parents=True)
    body = pyproject if pyproject is not None else f'[project]\nversion = "{_version()}"\n'
    (tmp_path / "pyproject.toml").write_text(body, encoding="utf-8")
    if version_py is not None:
        (tmp_path / "src" / "decoy" / "_version.py").write_text(version_py, encoding="utf-8")
    if changelog is not None:
        text = "# Changelog\n\n## [Unreleased]\n\n" + changelog.replace("{version}", _version())
        (tmp_path / "CHANGELOG.md").write_text(text, encoding="utf-8")
    return tmp_path


@pytest.mark.parametrize(
    "changelog",
    [
        "## [{version}] - YYYY-MM-DD\n",
        "## [{version}]\n",
        "## [{version}] - soon\n",
        "## [0.0.9] - 2027-01-02\n",  # no section for this version
        "Text about ## [{version}] - 2027-01-02\n",
        None,  # no changelog
    ],
    ids=["placeholder", "no-date", "no-date-form", "other-version", "not-a-heading", "no-file"],
)
def test_a_release_needs_the_date_of_its_changelog_section(
    tmp_path: Path, changelog: str | None
) -> None:
    root = _root(tmp_path, f'__version__ = "{_version()}"\n', changelog=changelog)
    failed = [r for r in lpc.check(TAG, FakeRunner(), root) if not r.ok]
    assert [r.code for r in failed] == ["changelog_date_missing"]
    assert failed[0].line.startswith("FAIL changelog_date ")
    assert lpc.main(["--engine-tag", TAG], runner=FakeRunner(), root=root) == 1


def test_a_placeholder_in_another_section_does_not_stop_a_release(tmp_path: Path) -> None:
    changelog = "## [{version}] - 2027-01-02\n\n## [0.0.9] - YYYY-MM-DD\n"
    root = _root(tmp_path, f'__version__ = "{_version()}"\n', changelog=changelog)
    assert all(r.ok for r in lpc.check(TAG, FakeRunner(), root))


@pytest.mark.parametrize(
    "version_py",
    ['__version__ = "9.9.9"\n', "# no literal here\n", None],
    ids=["mismatch", "absent", "missing-file"],
)
def test_bad_version_literal_fails_versions(tmp_path: Path, version_py: str | None) -> None:
    root = _root(tmp_path, version_py)
    failed = [r for r in lpc.check(TAG, FakeRunner(), root) if not r.ok]
    assert [r.code for r in failed] == ["version_disagreement"]


def test_malformed_pyproject_fails_versions_without_raising(tmp_path: Path) -> None:
    root = _root(tmp_path, f'__version__ = "{_version()}"\n', pyproject="[project\nversion = ")
    results = lpc.check(TAG, FakeRunner(), root)
    (versions,) = [r for r in results if r.step == "versions"]
    assert versions.code == "version_disagreement"
    assert "version =" not in versions.line
