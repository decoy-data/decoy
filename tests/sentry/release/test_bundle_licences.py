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
        "BSL-1.0",
        "CC0-1.0",
        "ISC",
        "MIT",
        "MIT-0",
        "PSF-2.0",
        "Unicode-3.0",
        "Unicode-DFS-2016",
        "Unlicense",
        "Zlib",
    }
)
# Permissive ids the reviewer recorded on wheel and runtime components, beyond the build's own set.
# They are not in `stage_licences.PERMISSIVE`: that set decides which SBOM components need a claim,
# and widening it would change what the build demands of each wheel.
REVIEWED_PERMISSIVE = PERMISSIVE | {
    "LicenseRef-Public-Domain",  # MurmurHash2-3 (murmurhash), MurmurHash3 (scikit-learn)
    "CDLA-Permissive-2.0",  # webpki-roots (polars)
    "bzip2-1.0.6",  # bzip2 (pyarrow)
    "curl",  # curl (pyarrow)
    "Qhull",  # Qhull (scipy)
    "BSD-3-Clause-LBNL",  # xsf (scipy)
    "TCL",  # CPython runtime (python-build-standalone)
    "X11",  # CPython runtime (python-build-standalone)
}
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


def test_every_wheel_row_has_a_known_state_and_a_permissive_row_is_really_permissive() -> None:
    for row in ALLOWLIST["wheel"]:
        for c in row["components"]:
            tokens = {t for t in _TOKEN.findall(c["spdx"]) if t not in ("AND", "OR", "WITH")}
            if c["disposition"] == "approved":
                assert c["approval"] == "not_required"
                assert tokens <= REVIEWED_PERMISSIVE | {
                    "BSD-3-Clause-Open-MPI",
                    "LLVM-exception",
                }, c
            else:
                assert c["disposition"] == "approved_with_notice"
                assert c["approval"] == "pending_owner_approval" or c["approval"].startswith(
                    "owner "
                )


OWNER_GCC_APPROVAL = "owner 2026-12-14 BUNDLE-LICENCES-2"


def test_every_runtime_component_is_permissive_and_approved_without_sign_off() -> None:
    assert len(ALLOWLIST["runtime"]) == 3
    for row in ALLOWLIST["runtime"]:
        for c in row["components"]:
            tokens = {t for t in _TOKEN.findall(c["spdx"]) if t not in ("AND", "OR", "WITH")}
            assert tokens <= REVIEWED_PERMISSIVE, c
            assert (c["disposition"], c["approval"]) == ("approved", "not_required"), c


def test_the_gcc_runtime_components_carry_the_owner_approval_and_eigen_is_pending() -> None:
    by_wheel = {r["filename"].split("-")[0]: r["components"] for r in ALLOWLIST["wheel"]}
    names = {c["name"] for c in by_wheel["scipy"]} | {c["name"] for c in by_wheel["numpy"]}
    assert {"libgfortran", "libquadmath"} <= names
    assert {c["name"] for c in by_wheel["scikit_learn"]} & {"libgomp", "libomp"}
    copyleft = [c for r in ALLOWLIST["wheel"] for c in r["components"] if "GPL" in c["spdx"]]
    assert copyleft and all(c["approval"] == OWNER_GCC_APPROVAL for c in copyleft)
    eigen = [c for r in ALLOWLIST["wheel"] for c in r["components"] if c["name"] == "eigen"]
    assert eigen and all(c["approval"] == "pending_owner_approval" for c in eigen)


_NOTICE_TERMS = {
    "MPL-2.0": "Mozilla Public License",
    "MIT": "MIT licence",
    "LGPL-2.1-or-later": "Lesser General Public License",
}


def test_notice_states_every_term_of_the_packages_it_names() -> None:
    notice = (ROOT / "NOTICE").read_text("utf-8")
    paragraphs = [" ".join(p.split()) for p in notice.split("\n\n")]
    rows = {r["name"]: r for r in ALLOWLIST["package"]}
    named = [n for n in ("certifi", "tqdm", "python-stdnum") if any(n in p for p in paragraphs)]
    assert named == ["certifi", "tqdm", "python-stdnum"]
    for name in named:
        (paragraph,) = [p for p in paragraphs if p.startswith(name)]
        tokens = {t for t in _TOKEN.findall(rows[name]["spdx"]) if t not in ("AND", "OR", "WITH")}
        for token in tokens & _NOTICE_TERMS.keys():
            assert _NOTICE_TERMS[token] in paragraph, (name, token)
        assert not (_NOTICE_TERMS.keys() - tokens) & {
            t for t in _NOTICE_TERMS if _NOTICE_TERMS[t] in paragraph
        }, name


def test_the_build_and_this_sentry_share_one_permissive_set() -> None:
    from packaging_tools.stage_licences import PERMISSIVE as BUILD_PERMISSIVE

    assert BUILD_PERMISSIVE == PERMISSIVE
