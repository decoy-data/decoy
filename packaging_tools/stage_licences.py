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
component must be approved and name its licence text.

`check_stage_carries_wheel_notices` proves the stage keeps every wheel's own licence files and SBOMs
byte for byte. `worksheet` prints the evidence for a reviewer to work from. It never writes a
review, an approval or a component, and nothing writes `licences.toml`.

Most wheels ship their licence in `dist-info`. A few do not (dp-accounting 0.6.0 ships none), so
the reviewed text for them is kept in `packaging_tools/staged_licences/<name>-<version>/` and
copied to `THIRD_PARTY_LICENSES/<name>-<version>/` at the stage root. `NOTICE` documents both
places. A package with neither a `dist-info` licence nor a staged text stops the build.
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import re
import shutil
import sys
import zipfile
from pathlib import Path

from packaging.utils import InvalidWheelFilename, canonicalize_name, parse_wheel_filename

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
_LICENCE_TOKEN = re.compile(r"[A-Za-z0-9.+-]+")
_EXPRESSION_WORDS = frozenset({"AND", "OR", "WITH"})
COMPONENT_TEXTS = "components"


def _has_text(path: Path) -> bool:
    """A licence file that exists and is not empty. The one test for installed and staged texts."""
    return (
        path.is_file()
        and path.name.upper().startswith(_LICENCE_PREFIXES)
        and path.stat().st_size > 0
    )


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


def component_approved(component: dict) -> bool:
    """Approved: a permissive licence (disposition "approved", approval "not_required"), or a
    copyleft one the owner approved by date (disposition "approved_with_notice")."""
    disposition, approval = component.get("disposition"), str(component.get("approval", ""))
    if disposition == "approved":
        return approval == "not_required"
    return disposition == "approved_with_notice" and approval.startswith("owner ")


def _is_platform_wheel(path: Path) -> bool:
    try:
        name, _, _, tags = parse_wheel_filename(path.name)
    except InvalidWheelFilename:
        raise StepFailed("bundle_legal_file_missing") from None
    return canonicalize_name(name) != NATIVE_COMPANION and any(t.platform != "any" for t in tags)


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
    tokens = {t for t in _LICENCE_TOKEN.findall(expression) if t not in _EXPRESSION_WORDS}
    return bool(tokens) and tokens <= PERMISSIVE


def wheel_evidence(archive: zipfile.ZipFile) -> set[str]:
    """What a wheel shows about bundled code: `file:<path>` for each native file in its RECORD
    that is not a tagged extension module, and `sbom:<name>` for each component of an embedded
    PEP 770 SBOM (`*.dist-info/sboms/*`) whose licence is absent or not permissive."""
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
    """Every platform wheel in ``wheels_dir`` has one reviewed `[[wheel]]` row for its exact
    filename and sha256, each item of its evidence is claimed by exactly one `covers` entry (and no
    claim is stale), and every component is approved and has its licence text. Pure `any` wheels
    are covered by their `[[package]]` row instead. Returns the staged component texts the bundle
    must ship."""
    rows = tomllib.loads(allowlist.read_text(encoding="utf-8")).get("wheel", [])
    shipped: list[Path] = []
    for wheel in sorted(wheels_dir.glob("*.whl")):
        if not _is_platform_wheel(wheel):
            continue
        digest = hashlib.sha256(wheel.read_bytes()).hexdigest()
        matching = [
            r for r in rows if r.get("filename") == wheel.name and r.get("sha256") == digest
        ]
        if len(matching) != 1 or not _review_ok(matching[0].get("review")):
            raise StepFailed("bundle_legal_file_missing")
        components = matching[0].get("components", [])
        if not all(component_approved(c) for c in components):
            raise StepFailed("bundle_legal_file_missing")
        claims = [x for c in components for x in c.get("covers", [])]
        try:
            with zipfile.ZipFile(wheel) as archive:
                evidence = wheel_evidence(archive)
                if len(claims) != len(set(claims)) or set(claims) != evidence:
                    raise StepFailed("bundle_legal_file_missing")
                texts = [_component_text(c, archive, staged) for c in components]
        except (OSError, zipfile.BadZipFile, UnicodeDecodeError):
            raise StepFailed("bundle_legal_file_missing") from None
        shipped += [t for t in texts if t is not None]
    return shipped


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
    its sha256), and every component of that row is approved and has its non-empty staged text. The
    row stands in for the wheel's own licence files, which an interpreter archive does not carry.
    Returns the staged texts the bundle must ship."""
    digest = pinned_runtime_sha256(target, policy=policy)
    rows = tomllib.loads(allowlist.read_text(encoding="utf-8")).get("runtime", [])
    matching = [r for r in rows if r.get("sha256") == digest and r.get("target") == target]
    if len(matching) != 1 or not _review_ok(matching[0].get("review"), urls=False):
        raise StepFailed("bundle_legal_file_missing")
    components = matching[0].get("components", [])
    if not components or not all(component_approved(c) for c in components):
        raise StepFailed("bundle_legal_file_missing")
    texts = []
    for component in components:
        kind, _, name = str(component.get("text", "")).partition(":")
        path = staged / name
        if kind != "staged" or not _has_text(path):
            raise StepFailed("bundle_legal_file_missing")
        texts.append(path)
    return texts


# Interpreter modules the stage removes. `_dbm` statically links Berkeley DB (Sleepycat licence,
# not permissive); Decoy never imports dbm, so the module goes instead of the licence being accepted.
UNUSED_RUNTIME_MODULES = ("_dbm*.so",)


def remove_unused_runtime_modules(python_dir: Path) -> None:
    """Delete `lib-dynload/<module>` for each module in UNUSED_RUNTIME_MODULES, then refuse the
    stage if one is still there."""
    for pattern in UNUSED_RUNTIME_MODULES:
        for module in python_dir.glob(f"lib/python3.*/lib-dynload/{pattern}"):
            module.unlink()
        if any(python_dir.glob(f"lib/python3.*/lib-dynload/{pattern}")):
            raise StepFailed("bundle_legal_file_missing")


def worksheet(wheels_dir: Path) -> str:
    """The evidence of each platform wheel, as TOML comments under its filename and sha256, for a
    reviewer to work from. It writes no `review`, `approval` or `components`, so used as the
    allowlist it refuses every wheel."""
    lines = []
    for wheel in sorted(wheels_dir.glob("*.whl")):
        if not _is_platform_wheel(wheel):
            continue
        with zipfile.ZipFile(wheel) as archive:
            evidence = sorted(wheel_evidence(archive))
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
