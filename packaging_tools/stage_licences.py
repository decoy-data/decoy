"""Every package in the stage carries a licence text before the bundle is signed.

Most wheels ship their licence in `dist-info`. A few do not (dp-accounting 0.6.0 ships none), so
the reviewed text for them is kept in `packaging_tools/staged_licences/<name>-<version>/` and
copied to `THIRD_PARTY_LICENSES/<name>-<version>/` at the stage root. `NOTICE` documents both
places. A package with neither a `dist-info` licence nor a staged text stops the build.

Platform wheels also carry native binaries: bundled libraries (SciPy's `libgfortran`, PyNaCl's
libsodium, H3's `libh3.a`) and the package's own extension modules. `licences.toml` lists each such
wheel as a `[[wheel]]` row keyed by its exact filename and sha256. `check_wheel_inventory` runs before
install. Every native binary in the wheel's RECORD (`.so`, `.so.N`, `.a`, `.dylib`, `.dll`, `.pyd`,
anywhere in the wheel) must be named by a component `file`, listed in the row's `own_binaries`, or be
a tagged extension module (`*.cpython-312-*.so`, `*.abi3.so`, `*.pyd`) inside a package the row
names in `extension_packages`. Each component must be approved and must name the licence text that
ships with it (`text`). A platform wheel with no matching row stops the build.
"""

from __future__ import annotations

import csv
import hashlib
import io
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
STAGED_DIR = Path(__file__).resolve().parent / "staged_licences"
STAGE_LICENCE_DIR = "THIRD_PARTY_LICENSES"
_LICENCE_PREFIXES = ("LICEN", "COPYING")
# The Decoy native companion is built and signed by this project, so it has no inventory row.
NATIVE_COMPANION = "decoy-engine-native"
_NATIVE = re.compile(r"\.(so(\.\d+)*|a|dylib|dll|pyd)$")
_EXTENSION = re.compile(r"\.(cpython-\d+[^/]*|abi3)\.(so|pyd)$")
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


def _top(path: str) -> str:
    """The first folder of a RECORD path, or the module name for a file at the wheel root."""
    head, sep, _ = path.partition("/")
    return head if sep else head.split(".")[0]


def _unnamed_binaries(paths: list[str], row: dict) -> list[str]:
    """Native binaries in ``paths`` that the row's components, `own_binaries` and
    `extension_packages` do not account for."""
    named = {c["file"] for c in row.get("components", []) if c.get("file")}
    named |= set(row.get("own_binaries", []))
    packages = set(row.get("extension_packages", []))
    return [
        p
        for p in paths
        if _NATIVE.search(p)
        and p not in named
        and not (_EXTENSION.search(p) and _top(p) in packages)
    ]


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
    """Every platform wheel in ``wheels_dir`` matches one `[[wheel]]` row on filename and sha256,
    every native binary in it is accounted for, and every component is approved and has its
    licence text. Pure `any` wheels are covered by their `[[package]]` row instead. Returns the
    staged component texts the bundle must ship."""
    rows = tomllib.loads(allowlist.read_text(encoding="utf-8")).get("wheel", [])
    shipped: list[Path] = []
    for wheel in sorted(wheels_dir.glob("*.whl")):
        if not _is_platform_wheel(wheel):
            continue
        digest = hashlib.sha256(wheel.read_bytes()).hexdigest()
        matching = [
            r for r in rows if r.get("filename") == wheel.name and r.get("sha256") == digest
        ]
        if len(matching) != 1:
            raise StepFailed("bundle_legal_file_missing")
        row = matching[0]
        components = row.get("components", [])
        if not all(component_approved(c) for c in components):
            raise StepFailed("bundle_legal_file_missing")
        try:
            with zipfile.ZipFile(wheel) as archive:
                if _unnamed_binaries(_record(archive), row):
                    raise StepFailed("bundle_legal_file_missing")
                texts = [_component_text(c, archive, staged) for c in components]
        except (OSError, zipfile.BadZipFile, UnicodeDecodeError):
            raise StepFailed("bundle_legal_file_missing") from None
        shipped += [t for t in texts if t is not None]
    return shipped


def stage_component_texts(stage: Path, texts: list[Path]) -> None:
    """Copy each staged component licence text to `THIRD_PARTY_LICENSES/components/<name>/`."""
    for text in texts:
        target = stage / STAGE_LICENCE_DIR / COMPONENT_TEXTS / text.parent.name
        target.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(text, target / text.name)
