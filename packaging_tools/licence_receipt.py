"""The licence review receipt: the gate that writes it and the check a key runs before it signs.

`licence_gate` is the one choke point. `build_bundle.assemble_stage` calls it once, after the wheel
install, and it writes `LICENCE_REVIEW.json` at the stage root. `check_review_receipt` is the signing
side: `finish_bundle` (with a key) and `sign_set` recompute the runtime pin, the review data digest and
`payload_sha256` (one digest of every staged file, made by one function for writer and checker) and
refuse a stage that differs, so a stage cached before a review changed, or damaged by accident after
the gate, is never signed. A deliberate edit with a rewritten receipt is a V2 item.

The checks themselves (`verify_stage_licences`, `reviewed_row`) live in `stage_licences`; this module
only binds a stage to them. It reads the paths from `stage_licences` at call time.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
from pathlib import Path

from packaging.utils import InvalidWheelFilename, canonicalize_name, parse_wheel_filename

from decoy.distribution import manifest as manifest_mod
from decoy.distribution.signing import canonical_bytes
from packaging_tools import stage_licences as sl
from packaging_tools._verified_install import StepFailed


def review_sha256(*, allowlist: Path | None = None, staged: Path | None = None) -> str:
    """One digest over `licences.toml` and every file under `staged_licences/`, with each name and
    length in the hash, so a moved byte between two files changes it."""
    root = staged or sl.STAGED_DIR
    parts = [("licences.toml", (allowlist or sl.LICENCES_TOML).read_bytes())]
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


def _installed_identities(stage: Path) -> set[tuple[str, str]]:
    """(PEP 503 name, version) of every distribution the stage installed, from its `dist-info`."""
    return {
        (key.rpartition("-")[0], sl.version_key(key.rpartition("-")[2]))
        for key, _ in sl.distributions(stage)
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
        if rel in sl.POST_GATE_FILES:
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


def installed_wheels(stage: Path, wheels_dir: Path) -> list[dict]:
    """{filename, sha256} of each wheel in ``wheels_dir`` whose distribution the stage installed."""
    installed = _installed_identities(stage)
    found = []
    for wheel in sorted(wheels_dir.glob("*.whl")):
        name, version, _ = sl.wheel_identity(wheel)
        if (name, sl.version_key(version)) in installed:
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
        raise StepFailed(sl.CODE)
    receipt = {
        "schema": "licence-review/v2",
        "runtime_sha256": sl.pinned_runtime_sha256(target, policy=policy or sl.INSTALL_POLICY),
        "review_sha256": review_sha256(allowlist=allowlist, staged=staged),
        "payload_sha256": payload_sha256(stage),
        "wheels": wheels,
    }
    if _receipt_wheels(receipt["wheels"]) != installed:
        raise StepFailed(sl.CODE)
    (stage / sl.RECEIPT_NAME).write_bytes(canonical_bytes(receipt))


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
        found.add((str(canonicalize_name(name)), sl.version_key(str(version))))
    return found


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
        receipt = json.loads((stage / sl.RECEIPT_NAME).read_bytes())
        ok = (
            isinstance(receipt, dict)
            and set(receipt)
            == {"schema", "runtime_sha256", "review_sha256", "payload_sha256", "wheels"}
            and receipt["schema"] == "licence-review/v2"
            and receipt["runtime_sha256"]
            == sl.pinned_runtime_sha256(target, policy=policy or sl.INSTALL_POLICY)
            and receipt["review_sha256"] == review_sha256(allowlist=allowlist, staged=staged)
            and _receipt_wheels(receipt["wheels"]) == _installed_identities(stage)
            and receipt["payload_sha256"] == payload_sha256(stage)
        )
    except (OSError, ValueError, KeyError, TypeError):
        ok = False
    if not ok:
        raise StepFailed(sl.CODE)
    sl.verify_stage_licences(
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
    allow = allowlist or sl.LICENCES_TOML
    source = staged or sl.STAGED_DIR
    texts = sl.check_runtime_record(
        target, allowlist=allow, policy=policy or sl.INSTALL_POLICY, staged=source
    )
    texts += sl.check_wheel_inventory(wheels_dir, allowlist=allow, staged=source)
    sl.check_package_rows(stage, allowlist=allow)
    sl.check_stage_carries_wheel_notices(stage, wheels_dir)
    sl.stage_missing_licences(stage, source=source)
    sl.stage_component_texts(stage, texts)
    sl.verify_stage_licences(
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
