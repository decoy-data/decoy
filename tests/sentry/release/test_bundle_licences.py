"""The release licence allowlist covers exactly what the bundle installs.

`packaging_tools/licences.toml` has one reviewed row per distribution and exact version in the three
runtime locks, plus the NER model. One rule decides every row: a licence with only permissive tokens
needs no decision, any other needs a `[[decision]]` row that lists the exact (package, version,
component, spdx). A pin with no row, a stale row, an undecided copyleft row, a decision no row uses or
a permissive token nothing uses fails here, so a repin or a new dependency cannot ship unreviewed.
"""

from __future__ import annotations

import copy
import re
import sys
from pathlib import Path

from packaging.utils import canonicalize_name, parse_wheel_filename
from packaging_tools import stage_licences as sl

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
# What a row may carry with no owner decision: PERMISSIVE and the ids the reviewer recorded. This is a
# literal copy of `stage_licences.NO_DECISION`; the two must match, so widening it is a visible edit.
NO_DECISION = PERMISSIVE | {
    "BSD-3-Clause-LBNL",  # xsf (scipy)
    "BSD-3-Clause-Open-MPI",
    "CDLA-Permissive-2.0",  # webpki-roots (polars)
    "LLVM-exception",
    "LicenseRef-Public-Domain",  # MurmurHash, SQLite
    "PostgreSQL",  # PostgreSQL parser code (duckdb libpg_query)
    "Qhull",  # Qhull (scipy)
    "Unicode-DFS-2015",  # utf8proc (duckdb, pyarrow): permissive
    "X11",  # ncurses (CPython runtime)
    "bzip2-1.0.6",  # bzip2 (pyarrow, CPython runtime)
    "curl",  # curl (pyarrow)
}
# Decisions the owner has not made yet. A component may cite one before its `[[decision]]` row
# exists; the build refuses it until then. Once the row exists the component must pass the rule
# like any other, so this set only ever shrinks.
PENDING_DECISIONS = frozenset({"BUNDLE-COPYLEFT-4"})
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


def tokens(spdx: str) -> set[str]:
    return {t for t in _TOKEN.findall(spdx) if t not in ("AND", "OR", "WITH")}


def decisions(allowlist: dict) -> dict[str, set[tuple[str, str, str, str]]]:
    keys = ("package", "version", "component", "spdx")
    return {
        d["id"]: {tuple(a[k] for k in keys) for a in d["approves"]} for d in allowlist["decision"]
    }


def _wheel_items(allowlist: dict):
    """(package, version, component) for each component of each wheel row."""
    for row in allowlist["wheel"]:
        name, version, _, _ = parse_wheel_filename(row["filename"])
        for c in row["components"]:
            yield canonicalize_name(name), str(version), c


def used_tuples(allowlist: dict) -> set[tuple[str, str, str, str]]:
    found = {
        (p, v, c["name"], c["spdx"]) for p, v, c in _wheel_items(allowlist) if c.get("decision")
    }
    for row in allowlist["package"]:
        if row.get("decision"):
            name = canonicalize_name(row["name"])
            found.add((name, row["version"], name, row["spdx"]))
    return found


def findings(allowlist: dict, pairs: set[tuple[str, str]]) -> list[str]:
    """Each way the allowlist fails to cover ``pairs``, as short fixed strings."""
    rows = {(canonicalize_name(r["name"]), r["version"]): r for r in allowlist.get("package", [])}
    problems = [f"unreviewed: {n}=={v}" for n, v in sorted(pairs - rows.keys())]
    problems += [f"stale: {n}=={v}" for n, v in sorted(rows.keys() - pairs)]
    approved = decisions(allowlist)
    for (name, version), row in sorted(rows.items()):
        needs = not tokens(row["spdx"]) <= NO_DECISION
        cited = row.get("decision")
        if needs and (name, version, name, row["spdx"]) not in approved.get(cited, set()):
            problems.append(f"decision missing: {name}=={version}")
        if not needs and cited:
            problems.append(f"decision not needed: {name}=={version}")
        if needs and not row.get("notice"):
            problems.append(f"notice missing: {name}=={version}")
        if "LGPL-2.1-or-later" in tokens(row["spdx"]) and not str(row.get("source", "")).startswith(
            "https://"
        ):
            problems.append(f"source missing: {name}=={version}")
    return problems


def test_the_allowlist_covers_exactly_what_the_bundle_installs() -> None:
    assert findings(ALLOWLIST, shipped(LOCKS, INPUTS)) == []


def test_every_lock_has_the_same_third_party_set() -> None:
    sets = [{n for n, _ in shipped([lock], INPUTS)} for lock in LOCKS]
    assert all(s == sets[0] for s in sets)


def test_stdnum_is_recorded_under_the_owner_decision() -> None:
    (row,) = [r for r in ALLOWLIST["package"] if r["name"] == "python-stdnum"]
    assert (row["version"], row["spdx"]) == ("2.2", "LGPL-2.1-or-later")
    assert row["decision"] == "BUNDLE-LICENCES"
    assert "arthurdejong/python-stdnum" in row["source"]
    assert ("python-stdnum", "2.2", "python-stdnum", "LGPL-2.1-or-later") in decisions(ALLOWLIST)[
        "BUNDLE-LICENCES"
    ]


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
    assert any(p.startswith("decision missing") for p in findings(odd, shipped(LOCKS, INPUTS)))


def test_a_copyleft_row_without_a_decision_or_a_notice_fails() -> None:
    bare = copy.deepcopy(ALLOWLIST)
    for row in bare["package"]:
        if row["name"] == "certifi":
            del row["decision"]
            del row["notice"]
    problems = findings(bare, shipped(LOCKS, INPUTS))
    assert "decision missing: certifi==2026.11.20" in problems
    assert "notice missing: certifi==2026.11.20" in problems


def test_a_permissive_row_that_cites_a_decision_fails() -> None:
    odd = copy.deepcopy(ALLOWLIST)
    odd["package"][0]["decision"] = "BUNDLE-LICENCES"
    assert any(p.startswith("decision not needed") for p in findings(odd, shipped(LOCKS, INPUTS)))


def test_every_decision_is_the_owners_and_every_tuple_of_it_is_used() -> None:
    assert [d["by"] for d in ALLOWLIST["decision"]] == ["owner"] * len(ALLOWLIST["decision"])
    assert {d["id"] for d in ALLOWLIST["decision"]} == {
        "BUNDLE-LICENCES",
        "BUNDLE-LICENCES-2",
        "BUNDLE-EIGEN-MPL",
        "BUNDLE-COPYLEFT-3",
    }
    unused = {t for ts in decisions(ALLOWLIST).values() for t in ts} - used_tuples(ALLOWLIST)
    assert unused == set()


def _spdx_values(allowlist: dict) -> set[str]:
    found = {r["spdx"] for r in allowlist["package"]}
    for kind in ("wheel", "runtime"):
        found |= {c["spdx"] for row in allowlist[kind] for c in row["components"]}
    return found


def test_every_licence_token_that_needs_no_decision_is_used_by_a_row() -> None:
    used = {t for spdx in _spdx_values(ALLOWLIST) for t in tokens(spdx)}
    assert (NO_DECISION - PERMISSIVE) - used == set()


def test_every_wheel_and_runtime_component_passes_the_one_rule() -> None:
    approved = {k: frozenset(v) for k, v in decisions(ALLOWLIST).items()}
    for package, version, c in _wheel_items(ALLOWLIST):
        assert not {"disposition", "approval"} & set(c), c
        if c.get("decision") in PENDING_DECISIONS - approved.keys():
            assert not sl.component_cleared(package, version, c, approved), c
            continue
        assert sl.component_cleared(package, version, c, approved), (package, version, c)
    for row in ALLOWLIST["runtime"]:
        for c in row["components"]:
            assert sl.component_cleared(sl.RUNTIME_PACKAGE, row["sha256"], c, approved), c


def test_no_row_is_left_without_an_owner_decision() -> None:
    needing = [
        (p, v, c["name"])
        for p, v, c in _wheel_items(ALLOWLIST)
        if not tokens(c["spdx"]) <= NO_DECISION
    ]
    assert needing and all(
        c.get("decision")
        for _, _, c in _wheel_items(ALLOWLIST)
        if not tokens(c["spdx"]) <= NO_DECISION
    )


def test_the_gcc_runtime_eigen_and_bison_components_carry_their_decisions() -> None:
    by_decision: dict[str, set[str]] = {}
    for _, _, c in _wheel_items(ALLOWLIST):
        if c.get("decision"):
            by_decision.setdefault(c["decision"], set()).add(c["name"])
    assert {"libgfortran", "libquadmath", "libgomp"} <= by_decision["BUNDLE-LICENCES-2"]
    assert by_decision["BUNDLE-EIGEN-MPL"] == {"eigen"}
    assert by_decision["BUNDLE-COPYLEFT-3"] == {"bison-parser-skeleton"}
    eigen = [(p, v) for p, v, c in _wheel_items(ALLOWLIST) if c["name"] == "eigen"]
    assert eigen and {x for x in eigen} == {("lightgbm", "4.6.0")}
    names = {c["name"] for p, _, c in _wheel_items(ALLOWLIST) if p in ("scipy", "numpy")}
    assert {"libgfortran", "libquadmath"} <= names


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
        for token in tokens(rows[name]["spdx"]) & _NOTICE_TERMS.keys():
            assert _NOTICE_TERMS[token] in paragraph, (name, token)
        assert not (_NOTICE_TERMS.keys() - tokens(rows[name]["spdx"])) & {
            t for t in _NOTICE_TERMS if _NOTICE_TERMS[t] in paragraph
        }, name


def test_the_build_and_this_sentry_share_one_permissive_set_and_one_no_decision_set() -> None:
    assert sl.PERMISSIVE == PERMISSIVE
    assert sl.NO_DECISION == NO_DECISION
