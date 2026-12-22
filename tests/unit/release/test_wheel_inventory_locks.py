"""The `[[wheel]]` rows of the licence inventory line up with the three runtime locks.

Assembly refuses a platform wheel with no reviewed row (`check_wheel_inventory`). The locks list every
hash of a package, so offline we can still check that a package reviewed on one target has a row on
every target, and that no row is left behind for a hash no lock pins.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from packaging.utils import canonicalize_name, parse_wheel_filename
from packaging_tools import stage_licences as sl

LOCKS = Path(sl.LICENCES_TOML).parent / "locks"
TARGETS = ("linux-x86_64", "linux-aarch64", "macos-arm64")
_PIN = re.compile(r"^([A-Za-z0-9_.\-]+)==\S+ \\\n((?:\s+--hash=sha256:[0-9a-f]+ ?\\?\n?)+)", re.M)


def _lock(target: str) -> dict[str, set[str]]:
    text = LOCKS / f"runtime-{target}.lock"
    pins = _PIN.findall(text.read_text(encoding="utf-8"))
    return {
        canonicalize_name(name): set(re.findall(r"sha256:([0-9a-f]+)", hashes))
        for name, hashes in pins
    }


def _wheel_rows() -> list[dict]:
    return sl.tomllib.loads(sl.LICENCES_TOML.read_text(encoding="utf-8"))["wheel"]


def _row_package(row: dict) -> str:
    return canonicalize_name(parse_wheel_filename(row["filename"])[0])


def _reviewed(target: str) -> set[str]:
    """Packages with a `[[wheel]]` row whose sha256 this target's lock pins."""
    lock = _lock(target)
    return {p for r in _wheel_rows() if (p := _row_package(r)) in lock and r["sha256"] in lock[p]}


@pytest.mark.parametrize("target", TARGETS)
def test_every_target_reviews_the_same_platform_wheel_packages(target):
    everywhere = set().union(*(_reviewed(t) for t in TARGETS))
    assert everywhere - _reviewed(target) == set()


def test_unicodedata2_has_a_reviewed_row_on_every_target():
    assert all("unicodedata2" in _reviewed(t) for t in TARGETS)


def test_every_wheel_row_hash_is_pinned_by_a_lock():
    pinned = {h for t in TARGETS for hashes in _lock(t).values() for h in hashes}
    assert [r["filename"] for r in _wheel_rows() if r["sha256"] not in pinned] == []
