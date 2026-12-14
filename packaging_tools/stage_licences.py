"""Every package in the stage carries a licence text before the bundle is signed.

Most wheels ship their licence in `dist-info`. A few do not (dp-accounting 0.6.0 ships none), so
the reviewed text for them is kept in `packaging_tools/staged_licences/<name>-<version>/` and
copied to `THIRD_PARTY_LICENSES/<name>-<version>/` at the stage root. `NOTICE` documents both
places. A package with neither a `dist-info` licence nor a staged text stops the build.

Some wheels also bundle native libraries from the GCC runtime (SciPy's `libgfortran` and
`libquadmath`). `licences.toml` records each one per target in `[[bundled_library]]` rows, and
`check_bundled_libraries` compares the stage's own library folders against those rows. A copyleft
library with no row, or a row the owner has not approved, stops the build.
"""

from __future__ import annotations

import json
import re
import shutil
import sys
from pathlib import Path

from packaging.utils import canonicalize_name

from packaging_tools._verified_install import StepFailed

if sys.version_info >= (3, 11):
    import tomllib
else:
    import tomli as tomllib

LICENCES_TOML = Path(__file__).resolve().parent / "licences.toml"
# Native libraries that carry a copyleft licence (GPL with the GCC exception, LGPL). Any of them
# inside a wheel must be recorded and approved for the target.
COPYLEFT_LIBRARIES = frozenset(
    {"libgfortran", "libquadmath", "libgomp", "libstdc++", "libgcc_s", "libatomic", "libssp"}
)
_LIBRARY_NAME = re.compile(r"(lib[A-Za-z0-9_+]+?)(?:[-.]|$)")
APPROVED = "approved_with_notice"
STAGED_DIR = Path(__file__).resolve().parent / "staged_licences"
STAGE_LICENCE_DIR = "THIRD_PARTY_LICENSES"
_LICENCE_PREFIXES = ("LICEN", "COPYING")


def _is_licence(path: Path) -> bool:
    return path.is_file() and path.name.upper().startswith(_LICENCE_PREFIXES)


def _distributions(stage: Path) -> list[tuple[str, Path]]:
    """(``name-version``, dist-info folder) for each package in the stage, PEP 503 names."""
    found = []
    for record in sorted(stage.glob("python/lib/python3.*/site-packages/*.dist-info")):
        name, _, version = record.name.removesuffix(".dist-info").rpartition("-")
        found.append((f"{canonicalize_name(name)}-{version}", record))
    return found


def stage_missing_licences(stage: Path, *, source: Path = STAGED_DIR) -> None:
    """Copy the reviewed text of each package whose `dist-info` has no licence file, then refuse
    the stage if any package is still without one."""
    for key, record in _distributions(stage):
        if any(_is_licence(f) for f in record.rglob("*")):
            continue
        texts = [f for f in sorted((source / key).glob("*")) if _is_licence(f) and f.stat().st_size]
        if not texts:
            raise StepFailed("bundle_legal_file_missing")
        target = stage / STAGE_LICENCE_DIR / key
        target.mkdir(parents=True, exist_ok=True)
        for text in texts:
            shutil.copyfile(text, target / text.name)


def bundled_libraries(stage: Path) -> set[str]:
    """Names of the copyleft libraries inside the stage's wheel library folders (`*.libs` on
    Linux, `.dylibs` on macOS), without the hash and version suffix."""
    site = stage.glob("python/lib/python3.*/site-packages")
    folders = [d for root in site for d in [*root.glob("*.libs"), *root.glob("*/.dylibs")]]
    found = set()
    for folder in folders:
        for entry in folder.iterdir():
            match = _LIBRARY_NAME.match(entry.name)
            if match and match.group(1) in COPYLEFT_LIBRARIES:
                found.add(match.group(1))
    return found


def check_bundled_libraries(stage: Path, *, allowlist: Path = LICENCES_TOML) -> None:
    """Every copyleft library bundled in the stage has an approved `[[bundled_library]]` row for
    the stage's target. A missing row, or one without owner approval, refuses the stage."""
    try:
        target = json.loads((stage / "BUNDLE_INFO.json").read_bytes())["target"]
    except (OSError, ValueError, KeyError, TypeError):
        raise StepFailed("release_identity_mismatch") from None
    rows = tomllib.loads(allowlist.read_text(encoding="utf-8")).get("bundled_library", [])
    for library in sorted(bundled_libraries(stage)):
        matching = [
            r for r in rows if r.get("library") == library and target in r.get("targets", [])
        ]
        if not matching or any(not library_approved(r) for r in matching):
            raise StepFailed("bundle_legal_file_missing")


def library_approved(row: dict) -> bool:
    """A row is approved when its disposition says so and it carries the owner's dated approval."""
    return row.get("disposition") == APPROVED and str(row.get("approval", "")).startswith("owner ")
