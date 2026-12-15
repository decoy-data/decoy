"""Licence checks for the bundle: a review record with drift checks, not a detector.

No file in a wheel can show static linking, so nothing here claims to find every bundled library.
A `[[wheel]]` row in `licences.toml` is a human review record for the exact bytes of one platform
wheel (filename and sha256), made by a reviewer who read the upstream build recipes. The machine
checks only that the record still matches: a row with no `review`, no row, or a different sha256
refuses the build, and so does evidence the record does not claim. The evidence is what a wheel
shows about itself: each native file in its RECORD that is not a tagged extension module
(`file:<path>`), and each component of an embedded PEP 770 SBOM whose licence is absent or not
permissive (`sbom:<name>`). Each item must be claimed by exactly one `covers` entry of one
component, and a claim for something the wheel no longer shows is stale and refuses too. Every
component must pass the one approval rule and name its licence text.

The approval rule has one source. A component or package passes when every SPDX token of its `spdx`
is in `NO_DECISION`. Any other token needs `decision = "<id>"`, and the `[[decision]]` row of that id
must list the exact tuple (package, version, component, spdx). A decision on a row that needs none
refuses. Nothing is approved by a string prefix or by a free-text field.

`licence_gate` is the one choke point. `build_bundle.assemble_stage` calls it once, after the wheel
install, and it writes `LICENCE_REVIEW.json` at the stage root. `check_review_receipt` is the signing
side: `finish_bundle` (with a key) and `sign_set` recompute the runtime pin, the review data digest and
`payload_sha256` (one digest of every staged file, made by one function for writer and checker) and
refuse a stage that differs, so a stage cached before a review changed, or damaged by accident after
the gate, is never signed. A deliberate edit with a rewritten receipt is a V2 item.

A pure wheel needs a `[[wheel]]` row only when `pure_evidence` finds vendored copyleft code or a
copyleft NOTICE in it; the same claim and exact-tuple rules apply.

`check_stage_carries_wheel_notices` proves the stage keeps every wheel's own licence files and SBOMs
byte for byte. `worksheet` prints the evidence for a reviewer to work from. It never writes a
review, a decision or a component, and nothing writes `licences.toml`.

Most wheels ship their licence in `dist-info`. A few do not (dp-accounting 0.6.0 ships none), so
the reviewed text for them is kept in `packaging_tools/staged_licences/<name>-<version>/` and
copied to `THIRD_PARTY_LICENSES/<name>-<version>/` at the stage root. `NOTICE` documents both
places. A package with neither a `dist-info` licence nor a staged text stops the build.
"""

from __future__ import annotations

import csv
import email.parser
import hashlib
import io
import json
import os
import re
import shutil
import sys
import zipfile
from pathlib import Path

from packaging.utils import InvalidWheelFilename, canonicalize_name, parse_wheel_filename
from packaging.version import InvalidVersion, Version

from decoy.distribution import manifest as manifest_mod
from decoy.distribution.signing import canonical_bytes
from packaging_tools._verified_install import StepFailed

if sys.version_info >= (3, 11):
    import tomllib
else:
    import tomli as tomllib

LICENCES_TOML = Path(__file__).resolve().parent / "licences.toml"
INSTALL_POLICY = Path(__file__).resolve().parents[1] / "ci" / "install-policy.toml"
STAGED_DIR = Path(__file__).resolve().parent / "staged_licences"
STAGE_LICENCE_DIR = "THIRD_PARTY_LICENSES"
_LICENCE_PREFIXES = ("LICEN", "COPYING")
# The Decoy native companion is built and signed by this project, so it has no inventory row.
NATIVE_COMPANION = "decoy-engine-native"
_NATIVE = re.compile(r"\.(so(\.\d+)*|a|dylib|dll|pyd)$")
_EXTENSION = re.compile(r"\.(cpython-\d+[^/]*|abi3)\.(so|pyd)$")
# Licences that need no review when an embedded SBOM names them.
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
# Licences a reviewed row may carry with no owner decision: the permissive set above and the ids the
# reviewer recorded on wheel and runtime components. `tests/sentry/release/test_bundle_licences.py`
# keeps a literal copy and fails when the two differ, so a widening is a visible edit.
NO_DECISION = PERMISSIVE | frozenset(
    {
        "BSD-3-Clause-LBNL",  # xsf (scipy)
        "BSD-3-Clause-Open-MPI",
        "CDLA-Permissive-2.0",  # webpki-roots (polars)
        "LLVM-exception",  # the exception of "Apache-2.0 WITH LLVM-exception"
        "LicenseRef-Public-Domain",  # MurmurHash, SQLite
        "Qhull",  # Qhull (scipy)
        "Unicode-DFS-2015",  # utf8proc (duckdb, pyarrow)
        "X11",  # ncurses (CPython runtime)
        "bzip2-1.0.6",  # bzip2 (pyarrow, CPython runtime)
        "curl",  # curl (pyarrow)
    }
)
_LICENCE_TOKEN = re.compile(r"[A-Za-z0-9.+-]+")
_EXPRESSION_WORDS = frozenset({"AND", "OR", "WITH"})
COMPONENT_TEXTS = "components"
CODE = "bundle_legal_file_missing"
RECEIPT_NAME = "LICENCE_REVIEW.json"
SBOM_NAME = "sbom.cdx.json"
# Files the stage gets after the gate ran. The payload digest leaves them out; the manifest covers
# them.
POST_GATE_FILES = frozenset(
    {RECEIPT_NAME, SBOM_NAME, manifest_mod.MANIFEST_NAME, manifest_mod.MANIFEST_SIG_NAME}
)
# The bundle's own projects have no inventory row. The stage is not built without them.
OWN_PROJECTS = frozenset({"decoy-cli", "decoy-engine", NATIVE_COMPANION})
# The runtime row stands in for the interpreter archive, so its decision tuples use these.
RUNTIME_PACKAGE = "cpython-standalone"
_TUPLE_KEYS = ("package", "version", "component", "spdx")
Decisions = dict[str, frozenset[tuple[str, str, str, str]]]


def _has_text(path: Path) -> bool:
    """A licence file that exists and is not empty. The one test for installed and staged texts."""
    return path.name.upper().startswith(_LICENCE_PREFIXES) and _has_bytes(path)


def _distributions(stage: Path) -> list[tuple[str, Path]]:
    """(``name-version``, dist-info folder) for each package in the stage, PEP 503 names."""
    found = []
    for record in sorted(stage.glob("python/lib/python3.*/site-packages/*.dist-info")):
        name, _, version = record.name.removesuffix(".dist-info").rpartition("-")
        found.append((f"{canonicalize_name(name)}-{version}", record))
    return found


def stage_missing_licences(stage: Path, *, source: Path = STAGED_DIR) -> None:
    """Copy the reviewed text of each package whose `dist-info` has no licence text, then refuse
    the stage if any package is still without one."""
    for key, record in _distributions(stage):
        if any(_has_text(f) for f in record.rglob("*")):
            continue
        texts = [f for f in sorted((source / key).glob("*")) if _has_text(f)]
        if not texts:
            raise StepFailed("bundle_legal_file_missing")
        target = stage / STAGE_LICENCE_DIR / key
        target.mkdir(parents=True, exist_ok=True)
        for text in texts:
            shutil.copyfile(text, target / text.name)


def _spdx_tokens(expression: str) -> set[str]:
    return {t for t in _LICENCE_TOKEN.findall(expression) if t not in _EXPRESSION_WORDS}


def needs_decision(spdx: str) -> bool:
    """True unless every SPDX token is in `NO_DECISION`. An empty expression needs one."""
    tokens = _spdx_tokens(spdx)
    return not tokens or not tokens <= NO_DECISION


def read_decisions(data: dict) -> Decisions:
    """The `[[decision]]` rows of a parsed `licences.toml`: id to the exact tuples it approves. A
    row must be the owner's, have an id used once and list only complete four-field tuples."""
    found: Decisions = {}
    for row in data.get("decision", []):
        ident, approves = row.get("id"), row.get("approves")
        if (
            not isinstance(ident, str)
            or not ident
            or ident in found
            or row.get("by") != "owner"
            or not isinstance(row.get("date"), str)
            or not isinstance(approves, list)
            or not approves
        ):
            raise StepFailed(CODE)
        tuples = set()
        for item in approves:
            if not isinstance(item, dict) or set(item) != set(_TUPLE_KEYS):
                raise StepFailed(CODE)
            values = tuple(item[k] for k in _TUPLE_KEYS)
            if not all(isinstance(v, str) and v for v in values):
                raise StepFailed(CODE)
            tuples.add(values)
        found[ident] = frozenset(tuples)  # type: ignore[arg-type]
    return found


def component_cleared(
    package: str, version: str, component: dict, decisions: Decisions, *, name: str | None = None
) -> bool:
    """The one approval rule. A licence with only `NO_DECISION` tokens passes and must cite no
    decision. Any other needs a cited decision that lists this exact (package, version, component,
    spdx). The tuple holds no target: the row for each platform repeats it."""
    spdx, cited = str(component.get("spdx", "")), component.get("decision")
    if not needs_decision(spdx):
        return cited is None
    wanted = (package, version, name or str(component.get("name", "")), spdx)
    return isinstance(cited, str) and wanted in decisions.get(cited, frozenset())


def _wheel_identity(path: Path) -> tuple[str, str, bool]:
    """(PEP 503 name, version, is a platform wheel other than the native companion)."""
    try:
        name, version, _, tags = parse_wheel_filename(path.name)
    except InvalidWheelFilename:
        raise StepFailed(CODE) from None
    canonical = canonicalize_name(name)
    return (
        canonical,
        str(version),
        canonical != NATIVE_COMPANION and any(t.platform != "any" for t in tags),
    )


def _record(archive: zipfile.ZipFile) -> list[str]:
    names = [n for n in archive.namelist() if n.endswith(".dist-info/RECORD")]
    if len(names) != 1:
        raise StepFailed("bundle_legal_file_missing")
    rows = csv.reader(io.StringIO(archive.read(names[0]).decode("utf-8")))
    return [row[0] for row in rows if row]


def _sbom_components(document: dict) -> list[tuple[str, str]]:
    """(name, licence expression or "") for each component of a CycloneDX or SPDX JSON SBOM."""
    found = []
    for item in document.get("components", []) if isinstance(document, dict) else []:
        licences = []
        for entry in item.get("licenses", []) if isinstance(item, dict) else []:
            inner = entry.get("license", {}) if isinstance(entry, dict) else {}
            licences.append(entry.get("expression") or inner.get("id") or inner.get("name") or "")
        found.append((str(item.get("name", "")), " AND ".join(x for x in licences if x)))
    for item in document.get("packages", []) if isinstance(document, dict) else []:
        declared = [item.get("licenseConcluded"), item.get("licenseDeclared")]
        usable = [x for x in declared if x and x not in ("NOASSERTION", "NONE")]
        found.append((str(item.get("name", "")), str(usable[0]) if usable else ""))
    return found


def _is_permissive(expression: str) -> bool:
    tokens = _spdx_tokens(expression)
    return bool(tokens) and tokens <= PERMISSIVE


# A licence text that names one of these is a copyleft notice, whatever the package declares.
_COPYLEFT_TEXT = re.compile(
    rb"mozilla\s+public\s+licen[sc]e|lesser\s+general\s+public|affero\s+general\s+public"
    rb"|\bgnu\s+general\s+public|eclipse\s+public\s+licen[sc]e"
    rb"|common\s+development\s+and\s+distribution|server\s+side\s+public\s+licen[sc]e"
    rb"|share\s*alike",
    re.IGNORECASE,
)
_VENDORED_METADATA = re.compile(
    r"(?:^|/)(?:_vendor|vendored|_vendored|extern|_extern|third_party)/([^/]+)\.dist-info/METADATA$"
)
_CLASSIFIER_SPDX = {
    "MIT License": "MIT",
    "BSD License": "BSD-3-Clause",
    "Apache Software License": "Apache-2.0",
    "ISC License (ISCL)": "ISC",
    "Python Software Foundation License": "PSF-2.0",
    "zlib/libpng License": "Zlib",
    "The Unlicense (Unlicense)": "Unlicense",
}


def _declared_licence(metadata: bytes) -> str:
    """The licence a vendored distribution declares: `License-Expression`, else its OSI classifiers
    (a known permissive name maps to its SPDX id, any other keeps its text), else `License`. An
    empty result means nothing is declared, which needs a decision like any non-permissive one."""
    message = email.parser.BytesParser().parsebytes(metadata, headersonly=True)
    expression = message.get("License-Expression")
    if expression:
        return str(expression)
    classifiers = [
        c.rsplit("::", 1)[-1].strip()
        for c in message.get_all("Classifier") or []
        if c.startswith("License :: OSI Approved ::")
    ]
    if classifiers:
        return " AND ".join(_CLASSIFIER_SPDX.get(c, c) for c in classifiers)
    return str(message.get("License") or "")


def pure_evidence(archive: zipfile.ZipFile) -> set[str]:
    """What a pure wheel shows about bundled third-party code, as claims a `covers` entry can name.
    `vendored:<dist-info name>` is each distribution vendored under `_vendor`, `vendored` and the like
    whose declared licence needs a decision. `notice:<path>` is each `NOTICE` file, and each licence
    file outside the wheel's own `dist-info` and outside a vendored `dist-info`, whose text names a
    copyleft licence. The wheel's own licence files are the package row's business."""
    evidence = set()
    for name in archive.namelist():
        if name.endswith("/"):
            continue
        vendored = _VENDORED_METADATA.search(name)
        if vendored and needs_decision(_declared_licence(archive.read(name))):
            evidence.add(f"vendored:{vendored.group(1)}")
        base = name.rsplit("/", 1)[-1].upper()
        in_dist_info = name.split("/", 1)[0].endswith(".dist-info")
        in_vendored_record = ".dist-info/" in name and not in_dist_info
        if (base.startswith("NOTICE") and not in_vendored_record) or (
            base.startswith(_LICENCE_PREFIXES) and not in_dist_info and not in_vendored_record
        ):
            if _COPYLEFT_TEXT.search(archive.read(name)):
                evidence.add(f"notice:{name}")
    return evidence


def wheel_evidence(archive: zipfile.ZipFile, *, pure: bool = False) -> set[str]:
    """What a wheel shows about bundled code. A platform wheel: `file:<path>` for each native file
    in its RECORD that is not a tagged extension module, and `sbom:<name>` for each component of an
    embedded PEP 770 SBOM (`*.dist-info/sboms/*`) whose licence is absent or not permissive. A pure
    wheel: `pure_evidence`."""
    if pure:
        return pure_evidence(archive)
    evidence = {
        f"file:{p}" for p in _record(archive) if _NATIVE.search(p) and not _EXTENSION.search(p)
    }
    for name in archive.namelist():
        if ".dist-info/sboms/" not in name or name.endswith("/"):
            continue
        try:
            document = json.loads(archive.read(name))
        except ValueError:
            raise StepFailed("bundle_legal_file_missing") from None
        evidence |= {
            f"sbom:{component}"
            for component, licence in _sbom_components(document)
            if not _is_permissive(licence)
        }
    return evidence


def _review_ok(review: object, *, urls: bool = True) -> bool:
    if not isinstance(review, dict):
        return False
    upstream = review.get("upstream")
    return (
        all(isinstance(review.get(k), str) and review[k].strip() for k in ("by", "date"))
        and isinstance(upstream, list)
        and bool(upstream)
        and all(isinstance(u, str) and bool(u.strip()) for u in upstream)
        and (not urls or all(u.startswith("https://") for u in upstream))
    )


def _component_text(component: dict, archive: zipfile.ZipFile, staged: Path) -> Path | None:
    """Check that the licence text a component names exists and is not empty. Returns the staged
    file to copy into the bundle, or None when the wheel's own dist-info carries the text."""
    kind, _, name = str(component.get("text", "")).partition(":")
    if kind == "staged":
        path = staged / name
        if not _has_text(path):
            raise StepFailed("bundle_legal_file_missing")
        return path
    if kind != "wheel" or name not in archive.namelist() or not archive.getinfo(name).file_size:
        raise StepFailed("bundle_legal_file_missing")
    return None


def check_wheel_inventory(
    wheels_dir: Path, *, allowlist: Path = LICENCES_TOML, staged: Path = STAGED_DIR
) -> list[Path]:
    """Every wheel in ``wheels_dir`` that shows evidence has one reviewed `[[wheel]]` row for its
    exact filename and sha256, each item of its evidence is claimed by exactly one `covers` entry
    (and no claim is stale), and every component is approved and has its licence text. A platform
    wheel always has a row. A pure `any` wheel needs one only when its evidence is not empty, and
    otherwise its `[[package]]` row covers it. Returns the staged component texts the bundle must
    ship."""
    data = tomllib.loads(allowlist.read_text(encoding="utf-8"))
    rows, decisions = data.get("wheel", []), read_decisions(data)
    shipped: list[Path] = []
    for wheel in sorted(wheels_dir.glob("*.whl")):
        package, version, platform = _wheel_identity(wheel)
        try:
            with zipfile.ZipFile(wheel) as archive:
                evidence = wheel_evidence(archive, pure=not platform)
                if not platform and not evidence:
                    continue
                matching = _matching_rows(rows, wheel)
                components = matching.get("components", [])
                claims = [x for c in components for x in c.get("covers", [])]
                if len(claims) != len(set(claims)) or set(claims) != evidence:
                    raise StepFailed("bundle_legal_file_missing")
                texts = [_component_text(c, archive, staged) for c in components]
        except (OSError, zipfile.BadZipFile, UnicodeDecodeError):
            raise StepFailed("bundle_legal_file_missing") from None
        if not _row_cleared(package, version, matching, decisions):
            raise StepFailed("bundle_legal_file_missing")
        shipped += [t for t in texts if t is not None]
    return shipped


def _row_cleared(package: str, version: str, row: dict, decisions: Decisions) -> bool:
    """The one approval rule of a `[[wheel]]` row: its review is complete and every component
    passes `component_cleared`. Assembly and the stage check both use it, so they cannot drift."""
    return _review_ok(row.get("review")) and all(
        component_cleared(package, version, c, decisions) for c in row.get("components", [])
    )


def _matching_rows(rows: list[dict], wheel: Path) -> dict:
    """The one `[[wheel]]` row for the exact filename and sha256 of ``wheel``."""
    digest = hashlib.sha256(wheel.read_bytes()).hexdigest()
    found = [r for r in rows if r.get("filename") == wheel.name and r.get("sha256") == digest]
    if len(found) != 1:
        raise StepFailed("bundle_legal_file_missing")
    return found[0]


def pinned_runtime_sha256(target: str, *, policy: Path = INSTALL_POLICY) -> str:
    """The sha256 of the python-build-standalone archive pinned for ``target`` (the
    `python-<target>` entry of `[[binary_tool]]` in the install policy)."""
    entries = tomllib.loads(policy.read_text(encoding="utf-8")).get("binary_tool", [])
    pinned = [e.get("sha256") for e in entries if e.get("name") == f"python-{target}"]
    if len(pinned) != 1 or not isinstance(pinned[0], str):
        raise StepFailed("bundle_legal_file_missing")
    return pinned[0]


def check_runtime_record(
    target: str,
    *,
    allowlist: Path = LICENCES_TOML,
    policy: Path = INSTALL_POLICY,
    staged: Path = STAGED_DIR,
) -> list[Path]:
    """The interpreter archive pinned for ``target`` has one reviewed `[[runtime]]` row (keyed by
    its sha256), and every component of that row passes the approval rule and has its non-empty staged text. The
    row stands in for the wheel's own licence files, which an interpreter archive does not carry.
    Returns the staged texts the bundle must ship."""
    digest = pinned_runtime_sha256(target, policy=policy)
    data = tomllib.loads(allowlist.read_text(encoding="utf-8"))
    rows, decisions = data.get("runtime", []), read_decisions(data)
    matching = [r for r in rows if r.get("sha256") == digest and r.get("target") == target]
    if len(matching) != 1 or not _review_ok(matching[0].get("review"), urls=False):
        raise StepFailed("bundle_legal_file_missing")
    components = matching[0].get("components", [])
    if not components or not all(
        component_cleared(RUNTIME_PACKAGE, digest, c, decisions) for c in components
    ):
        raise StepFailed(CODE)
    texts = []
    for component in components:
        kind, _, name = str(component.get("text", "")).partition(":")
        path = staged / name
        if kind != "staged" or not _has_text(path):
            raise StepFailed("bundle_legal_file_missing")
        texts.append(path)
    return texts


# What the stage removes from the interpreter, as globs under `python/`. `_dbm` statically links
# Berkeley DB (Sleepycat licence) and Tcl/Tk with its Python bindings carry the Tcl, Tix and X11
# licences and an MPL-2.0 public suffix list. Decoy imports none of them, so they go instead of
# their licences being accepted.
UNUSED_RUNTIME_PATHS = (
    "lib/python3.*/lib-dynload/_dbm*.so",
    "lib/python3.*/lib-dynload/_tkinter*",
    "lib/python3.*/tkinter",
    "lib/python3.*/idlelib",
    "lib/python3.*/turtledemo",
    "lib/tcl*",
    "lib/tk*",
    "lib/libtcl*",
    "lib/libtk*",
    "lib/itcl*",
    "lib/tdbc*",
    "lib/tix*",
    "lib/thread*",
    "bin/idle*",
)
# pip installs the wheels and then goes: its vendored copy of certifi is MPL-2.0 code the bundle
# would otherwise ship, and the launcher never runs pip. `ensurepip` goes with it, because its
# `_bundled/pip-*.whl` carries the same certifi.
PIP_PATHS = (
    "lib/python3.*/site-packages/pip",
    "lib/python3.*/site-packages/pip-*.dist-info",
    "lib/python3.*/ensurepip",
    "bin/pip*",
)


def remove_runtime_paths(python_dir: Path, patterns: tuple[str, ...]) -> None:
    """Delete each path matching ``patterns`` under ``python_dir``, then refuse the stage if one is
    still there."""
    for pattern in patterns:
        for path in python_dir.glob(pattern):
            if path.is_dir() and not path.is_symlink():
                shutil.rmtree(path)
            else:
                path.unlink()
        if any(python_dir.glob(pattern)):
            raise StepFailed(CODE)


def worksheet(wheels_dir: Path) -> str:
    """The evidence of each wheel that needs a row (every platform wheel, and each pure wheel with
    evidence), as TOML comments under its filename and sha256, for a reviewer to work from. It
    writes no `review`, `approval` or `components`, so used as the allowlist it refuses every
    wheel."""
    lines = []
    for wheel in sorted(wheels_dir.glob("*.whl")):
        platform = _wheel_identity(wheel)[2]
        with zipfile.ZipFile(wheel) as archive:
            evidence = sorted(wheel_evidence(archive, pure=not platform))
        if not platform and not evidence:
            continue
        lines += ["[[wheel]]", f'filename = "{wheel.name}"']
        lines.append(f'sha256 = "{hashlib.sha256(wheel.read_bytes()).hexdigest()}"')
        lines += [f"# evidence: {item}" for item in evidence] + [""]
    return "\n".join(lines)


def _wheel_notices(archive: zipfile.ZipFile) -> list[str]:
    """Paths of a wheel's own licence files (PEP 639 `licenses/`, or a top-level licence file of
    the dist-info) and embedded SBOMs."""
    found = []
    for name in archive.namelist():
        if name.endswith("/") or ".dist-info/" not in name:
            continue
        inside = name.split(".dist-info/", 1)[1]
        if inside.startswith(("licenses/", "sboms/")) or (
            "/" not in inside and inside.upper().startswith((*_LICENCE_PREFIXES, "NOTICE"))
        ):
            found.append(name)
    return found


def check_stage_carries_wheel_notices(stage: Path, wheels_dir: Path) -> None:
    """Every wheel's licence files and SBOMs are in the stage's site-packages, byte for byte."""
    sites = list(stage.glob("python/lib/python3.*/site-packages"))
    if len(sites) != 1:
        raise StepFailed("bundle_legal_file_missing")
    for wheel in sorted(wheels_dir.glob("*.whl")):
        try:
            with zipfile.ZipFile(wheel) as archive:
                for name in _wheel_notices(archive):
                    installed = sites[0] / name
                    if not installed.is_file() or installed.read_bytes() != archive.read(name):
                        raise StepFailed("bundle_legal_file_missing")
        except (OSError, zipfile.BadZipFile):
            raise StepFailed("bundle_legal_file_missing") from None


def stage_component_texts(stage: Path, texts: list[Path]) -> None:
    """Copy each staged component licence text to `THIRD_PARTY_LICENSES/components/<name>/`."""
    for text in texts:
        target = stage / STAGE_LICENCE_DIR / COMPONENT_TEXTS / text.parent.name
        target.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(text, target / text.name)


def check_package_rows(stage: Path, *, allowlist: Path | None = None) -> None:
    """Every third-party distribution the stage installed has its `[[package]]` row for that exact
    version, and the row passes the approval rule. The tuple of a decision is (name, version, name,
    spdx). The bundle's own projects and nothing else are exempt."""
    data = tomllib.loads((allowlist or LICENCES_TOML).read_text(encoding="utf-8"))
    decisions = read_decisions(data)
    rows = {(canonicalize_name(r["name"]), r["version"]): r for r in data.get("package", [])}
    for key, _ in _distributions(stage):
        name, _, version = key.rpartition("-")
        if name in OWN_PROJECTS:
            continue
        row = rows.get((name, version))
        if row is None or not component_cleared(name, version, row, decisions, name=name):
            raise StepFailed(CODE)


# ---------------------------------------------------------------- the receipt


def review_sha256(*, allowlist: Path | None = None, staged: Path | None = None) -> str:
    """One digest over `licences.toml` and every file under `staged_licences/`, with each name and
    length in the hash, so a moved byte between two files changes it."""
    root = staged or STAGED_DIR
    parts = [("licences.toml", (allowlist or LICENCES_TOML).read_bytes())]
    parts += [
        (path.relative_to(root).as_posix(), path.read_bytes())
        for path in sorted(root.rglob("*"))
        if path.is_file()
    ]
    digest = hashlib.sha256()
    for name, data in parts:
        digest.update(f"{len(name)}:{name}:{len(data)}:".encode())
        digest.update(data)
    return digest.hexdigest()


def _version_key(version: str) -> str:
    """The PEP 440 normal form of ``version``, so a wheel filename and a `dist-info` folder name
    compare equal. A version that does not parse compares as written."""
    try:
        return str(Version(version))
    except InvalidVersion:
        return version


def _installed_identities(stage: Path) -> set[tuple[str, str]]:
    """(PEP 503 name, version) of every distribution the stage installed, from its `dist-info`."""
    return {
        (key.rpartition("-")[0], _version_key(key.rpartition("-")[2]))
        for key, _ in _distributions(stage)
    }


def payload_sha256(stage: Path) -> str:
    """The one digest of the staged payload: every file of the interpreter tree, every installed
    wheel file, the staged licence texts and the launcher, each as its relative path and the sha256
    of its bytes (a symlink as its target, a folder as its name). The files the stage gets after the
    gate (`POST_GATE_FILES`) are left out. The writer (`write_review_receipt`) and the signing check
    (`check_review_receipt`) both call this and nothing else makes the digest."""
    digest = hashlib.sha256()
    for path in sorted(stage.rglob("*"), key=lambda p: p.relative_to(stage).as_posix()):
        rel = path.relative_to(stage).as_posix()
        if rel in POST_GATE_FILES:
            continue
        if path.is_symlink():
            kind, body = "l", hashlib.sha256(os.readlink(path).encode()).hexdigest()
        elif path.is_file():
            kind = "x" if path.stat().st_mode & 0o100 else "f"
            body = manifest_mod.sha256_file(path)
        else:
            kind, body = "d", ""
        digest.update(f"{len(rel)}:{rel}:{kind}:{body}\n".encode())
    return digest.hexdigest()


def check_payload_clean(stage: Path) -> None:
    """The finished payload holds no wheel file and no `ensurepip` folder: either one is a pip copy
    with its vendored certifi that the stage removed on purpose."""
    for _, folders, files in os.walk(stage):
        if "ensurepip" in folders or any(f.endswith(".whl") for f in files):
            raise StepFailed(CODE)


def _has_bytes(path: Path) -> bool:
    return path.is_file() and path.stat().st_size > 0


def _same_bytes(path: Path, expected: Path) -> bool:
    return path.is_file() and path.read_bytes() == expected.read_bytes()


def verify_stage_licences(
    stage: Path,
    *,
    target: str,
    wheels: list[dict],
    allowlist: Path | None = None,
    staged: Path | None = None,
    policy: Path | None = None,
) -> None:
    """The one read-only licence check of a stage, from the checkout alone. V1 guards against
    accidental mistakes. A deliberate edit with a rewritten receipt and manifest is a V2 item (an
    authenticated payload digest bound to the target and the checkout revision).

    ``wheels`` are the (filename, sha256) of the wheels the stage was built from: the pool at the
    gate, the receipt at signing. The runtime row of ``target`` passes; the payload is clean; every
    installed distribution has its `[[package]]` row and a licence text, its own or the reviewed
    staged one byte for byte. Each wheel is matched to its `[[wheel]]` row by exact filename and
    sha256 and bound to the installed distribution of its name and version; the row must pass
    `_row_cleared`, its `wheel:` texts are non-empty stage files and its `staged:` texts are in the
    stage byte for byte. A third-party platform wheel with no row is refused (`_wheel_identity`).
    `licence_gate` and `check_review_receipt` run it."""
    allow, source = allowlist or LICENCES_TOML, staged or STAGED_DIR
    texts = check_runtime_record(
        target, allowlist=allow, policy=policy or INSTALL_POLICY, staged=source
    )
    check_payload_clean(stage)
    check_package_rows(stage, allowlist=allow)
    data = tomllib.loads(allow.read_text(encoding="utf-8"))
    decisions = read_decisions(data)
    records = {
        (key.rpartition("-")[0], _version_key(key.rpartition("-")[2])): record
        for key, record in _distributions(stage)
    }
    for wheel in wheels:
        rows = [
            r
            for r in data.get("wheel", [])
            if r.get("filename") == wheel["filename"] and r.get("sha256") == wheel["sha256"]
        ]
        package, version, platform = _wheel_identity(Path(wheel["filename"]))
        record = records.get((package, _version_key(version)))
        if not rows:
            if platform:
                raise StepFailed(CODE)
            continue
        if (
            len(rows) != 1
            or record is None
            or not _row_cleared(package, version, rows[0], decisions)
        ):
            raise StepFailed(CODE)
        for component in rows[0].get("components", []):
            kind, _, path = str(component.get("text", "")).partition(":")
            if kind == "staged":
                texts.append(source / path)
            elif not _has_bytes(record.parent / path):
                raise StepFailed(CODE)
    for key, record in _distributions(stage):
        if any(_has_text(f) for f in record.rglob("*")):
            continue
        reviewed = [f for f in sorted((source / key).glob("*")) if _has_text(f)]
        if not reviewed or not all(
            _same_bytes(stage / STAGE_LICENCE_DIR / key / f.name, f) for f in reviewed
        ):
            raise StepFailed(CODE)
    root = stage / STAGE_LICENCE_DIR / COMPONENT_TEXTS
    if not all(_same_bytes(root / t.parent.name / t.name, t) for t in texts):
        raise StepFailed(CODE)


def installed_wheels(stage: Path, wheels_dir: Path) -> list[dict]:
    """{filename, sha256} of each wheel in ``wheels_dir`` whose distribution the stage installed."""
    installed = _installed_identities(stage)
    found = []
    for wheel in sorted(wheels_dir.glob("*.whl")):
        name, version, _ = _wheel_identity(wheel)
        if (name, _version_key(version)) in installed:
            found.append(
                {"filename": wheel.name, "sha256": hashlib.sha256(wheel.read_bytes()).hexdigest()}
            )
    return found


def write_review_receipt(
    stage: Path,
    *,
    target: str,
    wheels_dir: Path,
    allowlist: Path | None = None,
    staged: Path | None = None,
    policy: Path | None = None,
) -> None:
    """Bind the stage to the review that cleared it: the runtime archive pin, the filename and
    sha256 of each wheel installed in the stage, the digest of the review data and the digest of
    the staged payload. Every installed distribution must have its wheel in ``wheels_dir``.
    `licence_gate` is the only caller."""
    installed = _installed_identities(stage)
    wheels = installed_wheels(stage, wheels_dir)
    if not wheels:
        raise StepFailed(CODE)
    receipt = {
        "schema": "licence-review/v2",
        "runtime_sha256": pinned_runtime_sha256(target, policy=policy or INSTALL_POLICY),
        "review_sha256": review_sha256(allowlist=allowlist, staged=staged),
        "payload_sha256": payload_sha256(stage),
        "wheels": wheels,
    }
    if _receipt_wheels(receipt["wheels"]) != installed:
        raise StepFailed(CODE)
    (stage / RECEIPT_NAME).write_bytes(canonical_bytes(receipt))


def _receipt_wheels(wheels: object) -> set[tuple[str, str]]:
    """(name, version) of each wheel a receipt lists. Raises `ValueError` for a list that is empty,
    has a field that is not a non-empty string or a sha256, or has a filename that is not a wheel."""
    if not isinstance(wheels, list) or not wheels:
        raise ValueError("wheels")
    found: set[tuple[str, str]] = set()
    for item in wheels:
        if (
            not isinstance(item, dict)
            or set(item) != {"filename", "sha256"}
            or not isinstance(item["filename"], str)
            or not re.fullmatch(r"[0-9a-f]{64}", str(item["sha256"]))
        ):
            raise ValueError("wheel")
        try:
            name, version, _, _ = parse_wheel_filename(item["filename"])
        except InvalidWheelFilename:
            raise ValueError("wheel") from None
        found.add((str(canonicalize_name(name)), _version_key(str(version))))
    return found


def _wheels_match_rows(wheels: list[dict], allowlist: Path) -> bool:
    """A receipt wheel with a `[[wheel]]` row of the same filename has the row's sha256."""
    rows = tomllib.loads(allowlist.read_text(encoding="utf-8")).get("wheel", [])
    reviewed = {r.get("filename"): r.get("sha256") for r in rows}
    return all(reviewed.get(w["filename"], w["sha256"]) == w["sha256"] for w in wheels)


def check_review_receipt(
    stage: Path,
    *,
    target: str,
    allowlist: Path | None = None,
    staged: Path | None = None,
    policy: Path | None = None,
) -> None:
    """Refuse a stage that is not the one the review cleared. V1 guards against accidental
    mistakes: a stage built from other review data, a lost or emptied licence text, a wheel that
    was not reviewed. The runtime pin, the review data and the payload digest are recomputed from
    the checkout and the stage's files, `verify_stage_licences` runs again on the stage, the
    receipt's wheels are exactly the distributions installed in the stage (and not empty), and each
    keeps the sha256 its reviewed row names. The payload digest is the one guard for a wheel notice
    or SBOM that no component cites. A deliberate edit with a rewritten receipt is a V2 item (an
    authenticated digest bound to the target and revision). Run before a key signs."""
    try:
        receipt = json.loads((stage / RECEIPT_NAME).read_bytes())
        ok = (
            isinstance(receipt, dict)
            and set(receipt)
            == {"schema", "runtime_sha256", "review_sha256", "payload_sha256", "wheels"}
            and receipt["schema"] == "licence-review/v2"
            and receipt["runtime_sha256"]
            == pinned_runtime_sha256(target, policy=policy or INSTALL_POLICY)
            and receipt["review_sha256"] == review_sha256(allowlist=allowlist, staged=staged)
            and _receipt_wheels(receipt["wheels"]) == _installed_identities(stage)
            and _wheels_match_rows(receipt["wheels"], allowlist or LICENCES_TOML)
            and receipt["payload_sha256"] == payload_sha256(stage)
        )
    except (OSError, ValueError, KeyError, TypeError):
        ok = False
    if not ok:
        raise StepFailed(CODE)
    verify_stage_licences(
        stage,
        target=target,
        wheels=receipt["wheels"],
        allowlist=allowlist,
        staged=staged,
        policy=policy,
    )


def licence_gate(
    stage: Path,
    *,
    target: str,
    wheels_dir: Path,
    allowlist: Path | None = None,
    staged: Path | None = None,
    policy: Path | None = None,
) -> None:
    """The one licence check of a stage, run once by `assemble_stage` after the wheel install and
    before the manifest: the runtime row, the wheel inventory, the package rows, the wheels' own
    notices and the reviewed texts. It copies the texts, checks that no wheel or `ensurepip` is left
    and writes the receipt. Any refusal is
    `bundle_legal_file_missing`."""
    allow = allowlist or LICENCES_TOML
    source = staged or STAGED_DIR
    texts = check_runtime_record(
        target, allowlist=allow, policy=policy or INSTALL_POLICY, staged=source
    )
    texts += check_wheel_inventory(wheels_dir, allowlist=allow, staged=source)
    check_package_rows(stage, allowlist=allow)
    check_stage_carries_wheel_notices(stage, wheels_dir)
    stage_missing_licences(stage, source=source)
    stage_component_texts(stage, texts)
    verify_stage_licences(
        stage,
        target=target,
        wheels=installed_wheels(stage, wheels_dir),
        allowlist=allow,
        staged=source,
        policy=policy,
    )
    write_review_receipt(
        stage, target=target, wheels_dir=wheels_dir, allowlist=allow, staged=source, policy=policy
    )
