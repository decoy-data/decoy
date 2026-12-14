"""The release licence allowlist covers exactly what the bundle installs.

`packaging_tools/licences.toml` has one reviewed row per distribution and exact version in the three
runtime locks, plus the NER model. A pin with no row, a stale row, or a licence outside the
permissive set without an approved notice fails here, so a repin or a new dependency cannot ship
unreviewed. python-stdnum 2.2 (LGPL-2.1-or-later) is approved by the owner for that version only.
"""

from __future__ import annotations

import copy
import re
import sys
from pathlib import Path

from packaging.utils import canonicalize_name

if sys.version_info >= (3, 11):
    import tomllib
else:
    import tomli as tomllib

ROOT = Path(__file__).resolve().parents[3]
LOCKS = sorted((ROOT / "packaging_tools" / "locks").glob("runtime-*.lock"))
INPUTS = tomllib.loads((ROOT / "packaging_tools" / "release_inputs.toml").read_text("utf-8"))
ALLOWLIST = tomllib.loads((ROOT / "packaging_tools" / "licences.toml").read_text("utf-8"))
PERMISSIVE = frozenset(
    {
        "0BSD",
        "Apache-2.0",
        "BSD-2-Clause",
        "BSD-3-Clause",
        "CC0-1.0",
        "ISC",
        "MIT",
        "MIT-0",
        "PSF-2.0",
        "Zlib",
    }
)
# Licences that ship only on a row with disposition approved_with_notice and a notice.
NOTICE_REQUIRED = frozenset({"MPL-2.0", "LGPL-2.1-or-later"})
# The one row that also needs a dated owner approval and an upstream source location.
LGPL_PIN = ("python-stdnum", "2.2")
_PIN = re.compile(r"^([A-Za-z0-9_.-]+)==([^\s\\]+)", re.MULTILINE)
_TOKEN = re.compile(r"[A-Za-z0-9.+-]+")


def shipped(locks: list[Path], inputs: dict) -> set[tuple[str, str]]:
    """Every (normalized name, version) the bundle installs: the lock pins and the model."""
    pairs = {
        (canonicalize_name(name), version)
        for lock in locks
        for name, version in _PIN.findall(lock.read_text("utf-8"))
    }
    model = inputs["ner_model"]
    return pairs | {(canonicalize_name(model["name"]), model["version"])}


def findings(allowlist: dict, pairs: set[tuple[str, str]]) -> list[str]:
    """Each way the allowlist fails to cover ``pairs``, as short fixed strings."""
    rows = {(canonicalize_name(r["name"]), r["version"]): r for r in allowlist.get("package", [])}
    problems = [f"unreviewed: {n}=={v}" for n, v in sorted(pairs - rows.keys())]
    problems += [f"stale: {n}=={v}" for n, v in sorted(rows.keys() - pairs)]
    for (name, version), row in sorted(rows.items()):
        tokens = {t for t in _TOKEN.findall(row["spdx"]) if t not in ("AND", "OR", "WITH")}
        gated = tokens & NOTICE_REQUIRED
        if tokens - PERMISSIVE - NOTICE_REQUIRED:
            problems.append(f"licence not allowed: {name}=={version}")
        if gated and (row.get("disposition") != "approved_with_notice" or not row.get("notice")):
            problems.append(f"notice missing: {name}=={version}")
        if "LGPL-2.1-or-later" in tokens and (
            (name, version) != LGPL_PIN
            or not str(row.get("approval", "")).startswith("owner 2026-12-14")
            or not str(row.get("source", "")).startswith("https://")
        ):
            problems.append(f"lgpl approval missing: {name}=={version}")
    return problems


def test_the_allowlist_covers_exactly_what_the_bundle_installs() -> None:
    assert findings(ALLOWLIST, shipped(LOCKS, INPUTS)) == []


def test_every_lock_has_the_same_third_party_set() -> None:
    sets = [{n for n, _ in shipped([lock], INPUTS)} for lock in LOCKS]
    assert all(s == sets[0] for s in sets)


def test_stdnum_is_recorded_as_the_owner_approved_lgpl_row() -> None:
    (row,) = [r for r in ALLOWLIST["package"] if r["name"] == "python-stdnum"]
    assert (row["version"], row["spdx"]) == ("2.2", "LGPL-2.1-or-later")
    assert row["disposition"] == "approved_with_notice"
    assert "arthurdejong/python-stdnum" in row["source"]


def test_a_repinned_stdnum_fails() -> None:
    pairs = shipped(LOCKS, INPUTS)
    moved = {(n, "2.3" if n == "python-stdnum" else v) for n, v in pairs}
    assert "unreviewed: python-stdnum==2.3" in findings(ALLOWLIST, moved)


def test_a_missing_model_row_fails() -> None:
    trimmed = copy.deepcopy(ALLOWLIST)
    trimmed["package"] = [p for p in trimmed["package"] if p["name"] != "en-core-web-sm"]
    assert "unreviewed: en-core-web-sm==3.8.0" in findings(trimmed, shipped(LOCKS, INPUTS))


def test_an_unlisted_licence_fails() -> None:
    odd = copy.deepcopy(ALLOWLIST)
    odd["package"][0]["spdx"] = "GPL-3.0-only"
    assert any(p.startswith("licence not allowed") for p in findings(odd, shipped(LOCKS, INPUTS)))


def test_a_copyleft_row_without_a_notice_fails() -> None:
    bare = copy.deepcopy(ALLOWLIST)
    for row in bare["package"]:
        if row["name"] == "certifi":
            del row["notice"]
    assert "notice missing: certifi==2026.11.20" in findings(bare, shipped(LOCKS, INPUTS))


def test_every_bundled_library_row_names_a_locked_pin_and_a_known_state() -> None:
    pins = shipped(LOCKS, INPUTS)
    for row in ALLOWLIST["bundled_library"]:
        assert (canonicalize_name(row["package"]), row["version"]) in pins
        assert row["spdx"] and row["source"].startswith("https://")
        assert set(row["targets"]) <= {"linux-x86_64", "linux-aarch64", "macos-arm64"}
        approved = row["disposition"] == "approved_with_notice"
        assert approved == str(row.get("approval", "")).startswith("owner ")
        assert approved or row["disposition"] == "pending_owner_approval"


def test_scipy_gcc_runtime_libraries_are_recorded_for_the_linux_targets() -> None:
    rows = {r["library"]: r for r in ALLOWLIST["bundled_library"] if r["package"] == "scipy"}
    assert rows["libgfortran"]["spdx"] == "GPL-3.0-or-later WITH GCC-exception-3.1"
    assert rows["libquadmath"]["spdx"] == "LGPL-2.1-or-later"
    assert all("linux-x86_64" in r["targets"] for r in rows.values())
