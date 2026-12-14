"""Every package in the stage carries a licence text before the bundle is signed.

Most wheels ship their licence in `dist-info`. A few do not (dp-accounting 0.6.0 ships none), so
the reviewed text for them is kept in `packaging_tools/staged_licences/<name>-<version>/` and
copied to `THIRD_PARTY_LICENSES/<name>-<version>/` at the stage root. `NOTICE` documents both
places. A package with neither a `dist-info` licence nor a staged text stops the build.

Platform wheels also bundle native libraries and statically linked runtimes (SciPy's `libgfortran`
and `libquadmath`, NumPy's `libgfortran` inside its OpenBLAS file). `licences.toml` lists each
such wheel as a `[[wheel]]` row keyed by its exact filename and sha256, with the components read
from the wheel's own licence files. `check_wheel_inventory` runs before install: a platform wheel
with no matching row, a component the owner has not approved, or a library file in the wheel's
RECORD that no component names stops the build.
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
_LIBRARY_FOLDER = re.compile(r"(?:^|/)(?:[^/]*\.libs|\.dylibs)/")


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


def _library_paths(wheel: Path) -> set[str]:
    """Every file under a `*.libs/` or `.dylibs/` folder in the wheel's own RECORD."""
    try:
        with zipfile.ZipFile(wheel) as archive:
            names = [n for n in archive.namelist() if n.endswith(".dist-info/RECORD")]
            if len(names) != 1:
                raise StepFailed("bundle_legal_file_missing")
            record = archive.read(names[0]).decode("utf-8")
    except (OSError, zipfile.BadZipFile, UnicodeDecodeError):
        raise StepFailed("bundle_legal_file_missing") from None
    paths = (row[0] for row in csv.reader(io.StringIO(record)) if row)
    return {p for p in paths if _LIBRARY_FOLDER.search(p)}


def check_wheel_inventory(wheels_dir: Path, *, allowlist: Path = LICENCES_TOML) -> None:
    """Every platform wheel in ``wheels_dir`` matches one `[[wheel]]` row on filename and sha256,
    every component of that row is approved, and every library file in the wheel is named by a
    component. Pure `any` wheels are covered by their `[[package]]` row instead."""
    rows = tomllib.loads(allowlist.read_text(encoding="utf-8")).get("wheel", [])
    for wheel in sorted(wheels_dir.glob("*.whl")):
        if not _is_platform_wheel(wheel):
            continue
        digest = hashlib.sha256(wheel.read_bytes()).hexdigest()
        matching = [
            r for r in rows if r.get("filename") == wheel.name and r.get("sha256") == digest
        ]
        if len(matching) != 1:
            raise StepFailed("bundle_legal_file_missing")
        components = matching[0].get("components", [])
        if not all(component_approved(c) for c in components):
            raise StepFailed("bundle_legal_file_missing")
        named = {c["file"] for c in components if c.get("file")}
        if not _library_paths(wheel) <= named:
            raise StepFailed("bundle_legal_file_missing")
