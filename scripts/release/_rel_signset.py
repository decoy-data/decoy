"""The one signing pass of a release (build host only).

`sign_set` turns packed stages into one signed release set, in a fixed order. Every check that
needs no key runs before the first `release_key()` call. The pass ends in `verify_release_set` with
the same expectations it signed from, and returns the directory only when that passes. On a refusal
the output directory holds no `candidate.json`, so a caller cannot upload a set the verifier refused.

Every repository input comes from `_rel_inputs.ROOT`, read at call time: the identity, the versions,
the legal files and the project name are all of one checkout. The SBOM of each target is the one its
bundle carries, checked against the CycloneDX schema and that stage's installed distributions
before the key is loaded.
A refusal is `StepFailed("<code>")`.
"""

from __future__ import annotations

import datetime as dt
import json
import os
import shutil
from collections.abc import Sequence
from pathlib import Path

import _rel_chain
import _rel_inputs
import _rel_key
import sbom_checks
from packaging_tools import build_bundle, candidate, make_version_document, sign_release
from packaging_tools.licence_receipt import check_review_receipt
from packaging_tools.release_codes import ReleaseCode
from packaging_tools.release_expectations import (
    PriorChannel,
    ReleaseExpectations,
    SetIdentity,
    document_policy,
)
from packaging_tools.verified_install import StepFailed

from decoy.distribution import key_rotation, release_identity
from decoy.distribution import manifest as manifest_mod
from decoy.distribution import targets as targets_mod
from decoy.distribution import version_document as vd

_SHA40_LEN = 40
_CODES = frozenset(member.value for member in ReleaseCode)
_CANDIDATE_FILES = (
    candidate.CANDIDATE_NAME,
    candidate.CANDIDATE_NAME + ".sig",
    candidate.CANDIDATE_NAME + ".sshsig",
    candidate.SUMS_NAME,
)


def _code(error: ValueError) -> StepFailed:
    """A `ValueError("<code>")` from `packaging_tools` as the refusal of this pass. Text that is
    not a registered code is dropped, because it could carry a value."""
    text = str(error)
    return StepFailed(text if text in _CODES else "release_tool_failed")


def _git_text(tail: list[str]) -> str:
    git = shutil.which("git")
    if git is None:
        raise StepFailed("release_tool_failed")
    # The checkout is the working directory: `_run_tool` accepts these two shapes only there.
    done = _rel_inputs._run_tool([git, *tail], cwd=_rel_inputs.ROOT)
    if done.returncode != 0:
        raise StepFailed("release_tool_failed")
    return str(done.stdout).strip()


def _check_statement_committed(root: Path) -> None:
    """The rotation statement is read from disk and embedded in the signed set, so when it exists
    it must be a committed file of this checkout, not an untracked or ignored one."""
    statement = key_rotation.statement_path()
    if not os.path.lexists(statement):
        return
    try:
        relative = statement.resolve().relative_to(root.resolve())
    except ValueError:
        raise StepFailed("release_identity_mismatch") from None
    status = ["status", "--porcelain", "--untracked-files=all", "--ignored", "--", str(relative)]
    if _git_text(status):
        raise StepFailed("release_identity_mismatch")


def _resolve_identity() -> SetIdentity:
    """The identity of the checkout: its commit, which must have no tracked change, the engine tag
    of `pyproject.toml` and the engine commit of the dev lock."""
    root = _rel_inputs.ROOT
    head = _git_text(["rev-parse", "--verify", "HEAD"])
    if len(head) != _SHA40_LEN or not all(c in "0123456789abcdef" for c in head):
        raise StepFailed("release_identity_mismatch")
    if _git_text(["status", "--porcelain", "--untracked-files=no"]):
        raise StepFailed("release_identity_mismatch")
    _check_statement_committed(root)
    return SetIdentity(
        head,
        _rel_inputs.engine_tag(root / "pyproject.toml"),
        _rel_inputs.engine_pin(root / "requirements-dev.lock"),
    )


def _regular_copy_of_checkout(stage: Path, name: str) -> bool:
    """True when ``name`` in the stage is a regular file with the bytes the checkout has."""
    path = stage / name
    try:
        return (
            not path.is_symlink()
            and path.is_file()
            and path.read_bytes() == (_rel_inputs.ROOT / name).read_bytes()
        )
    except OSError:
        return False


def _check_components(document: dict[str, object]) -> None:
    """``components`` is a list of objects. Each has a version, a name in the PEP 508 ASCII
    spelling (checked on the raw text, as the stage inventory does, before any normalization), and
    the ``purl`` the generator writes for that name and version."""
    found = document.get("components", [])
    if not isinstance(found, list):
        raise ValueError("candidate_sbom_invalid")
    for component in found:
        if not isinstance(component, dict):
            raise ValueError("candidate_sbom_invalid")
        name, version = component.get("name"), component.get("version")
        if not (isinstance(name, str) and isinstance(version, str)):
            raise ValueError("candidate_sbom_invalid")
        if not build_bundle.PEP508_NAME.fullmatch(name):
            raise ValueError("candidate_sbom_invalid")
        if component.get("purl") != sbom_checks.expected_purl(name, version):
            raise ValueError("candidate_sbom_invalid")


def _stage_sbom(stage: Path, version: str) -> bytes:
    """The SBOM a stage carries, once it is shown to describe that stage: the licence and notice
    equal the checkout's, the root is the CLI at ``version``, the bytes declare CycloneDX 1.6,
    and the components are the distributions installed in the stage (the same multiset of
    normalized name and version, read again here from the stage's own records, each with its
    package URL). Returns the checked bytes. The signer copies those bytes and generates none."""
    if not all(_regular_copy_of_checkout(stage, name) for name in build_bundle.LEGAL_FILES):
        raise StepFailed("candidate_bundle_identity")
    path = stage / build_bundle.SBOM_NAME
    try:
        if path.is_symlink() or not path.is_file():
            raise ValueError("candidate_sbom_invalid")
        data = path.read_bytes()
        candidate.check_sbom_bytes(data, version)
        document = candidate.strict_json(data)
        _check_components(document)
    except (OSError, ValueError):
        raise StepFailed("candidate_sbom_invalid") from None
    installed = build_bundle.stage_pins(stage, root=_rel_inputs.ROOT)
    if sbom_checks.completeness_violations(installed, document):
        raise StepFailed("candidate_sbom_invalid")
    return data


def _open_stages(
    tars: Sequence[Path], work: Path, pins: candidate.CommittedPins
) -> dict[Path, str]:
    """Each stage directory with its target, and the pin files checked. Nothing is rewritten."""
    stages: dict[Path, str] = {}
    for number, tar in enumerate(tars):
        stage = _rel_inputs.open_stage(tar, work / f"stage-{number}")
        stages[stage] = json.loads((stage / manifest_mod.MANIFEST_NAME).read_bytes())["target"]
        candidate.check_pin_files(stage, pins)
    return stages


def _sign(path: Path, key, *, raw: bool = True) -> None:
    """The `.sig` (unless ``raw`` is false: `finish_bundle` made a bundle's) and the `.sshsig`."""
    if raw:
        sign_release.sign_file(path, key)
    sign_release.sshsig_file(path, path.with_name(path.name + ".sshsig"), key)


def _stated(tag: str, expected: ReleaseExpectations, out: Path) -> None:
    """Link 7, then the three identity fields of the stored record equal the expectations."""
    _rel_chain.check_version(tag, candidate=out / candidate.CANDIDATE_NAME)
    try:
        record = candidate.read_candidate(out / candidate.CANDIDATE_NAME)
    except (OSError, ValueError):
        raise StepFailed("release_identity_mismatch") from None
    who = expected.identity
    if (record["cli_sha"], record["engine_tag"], record["engine_commit"]) != (
        who.cli_sha,
        who.engine_tag,
        who.engine_commit,
    ):
        raise StepFailed("release_identity_mismatch")


def sign_set(
    *,
    tag: str,
    stage_tars: Sequence[Path],
    wheels: Sequence[Path],
    out_dir: Path,
    ids: SetIdentity,
    run_created: dt.datetime,
    prior: PriorChannel,
) -> Path:
    """Sign the stages in ``stage_tars`` into ``out_dir`` and return it. ``ids`` is the identity
    the driver proposes; it must equal the one resolved from the checkout."""
    base = release_identity.ARTIFACT_BASE
    try:
        release_identity.validate()
    except release_identity.ReleaseIdentityError:
        raise StepFailed("release_identity_mismatch") from None
    version = _rel_chain.version_from_tag(tag)
    who = _resolve_identity()
    if who != ids:
        raise StepFailed("release_identity_mismatch")
    try:
        policy = document_policy(run_created, prior)
        meta = make_version_document.release_metadata(version, policy, artifact_base=base)
    except ValueError as error:
        raise _code(error) from None
    try:
        vd.check_fresh(meta)
    except ValueError:
        raise StepFailed("candidate_document_invalid") from None
    out = _rel_inputs._fresh_dir(out_dir)
    work = _rel_inputs._fresh_dir(out.with_name(out.name + ".work"), private=True)
    try:
        try:
            pins = candidate.committed_pins()
        except ValueError as error:
            raise _code(error) from None
        stages = _open_stages(stage_tars, work, pins)
        if sorted(stages.values()) != sorted(candidate.release_targets()):
            raise StepFailed("candidate_set_incomplete")
        _rel_chain.check_version(
            tag, tree=_rel_inputs.ROOT, wheels=list(wheels), stages=list(stages)
        )
        # The strict stage rules run after the chain, so a version fault is named as one.
        for stage, target in stages.items():
            if not build_bundle.stage_tree_clean(stage, version=version, target=target):
                raise StepFailed("candidate_bundle_identity")
        sboms = {target: _stage_sbom(stage, version) for stage, target in stages.items()}
        manifests = {t: (s / manifest_mod.MANIFEST_NAME).read_bytes() for s, t in stages.items()}
        expected = ReleaseExpectations(version, who, policy, manifests, sboms)
        sbom_names = {t: candidate.sbom_name(version, t) for t in sboms}
        for target, data in sboms.items():
            (out / sbom_names[target]).write_bytes(data)
        try:
            template = sign_release.INSTALLER_TEMPLATE.read_text(encoding="utf-8")
            installer = sign_release.render_installer(template, pins.main_pem)
        except (OSError, ValueError):
            raise StepFailed("candidate_installer_key") from None
        # The key is loaded only for stages whose licence review is the checkout's.
        for stage, target in stages.items():
            check_review_receipt(stage, target=target)
        key = _rel_key.release_key()
        for stage in stages:
            build_bundle.finish_bundle(stage, out_dir=out, private_key=key)
        try:
            document = make_version_document.release_document_bytes(
                out, expected=expected, artifact_base=base
            )
        except ValueError as error:
            raise _code(error) from None
        (out / "version.json").write_bytes(document)
        (out / "install.sh").write_bytes(installer.encode("utf-8"))
        for target in sorted(candidate.release_targets()):
            _sign(out / targets_mod.bundle_name(version, target), key, raw=False)
        for name in ("version.json", "install.sh", *sbom_names.values()):
            _sign(out / name, key)
            digest = manifest_mod.sha256_file(out / name)
            (out / f"{name}.sha256").write_bytes(manifest_mod.checksum_line(digest, name))
        candidate.write(
            out,
            cli_version=version,
            cli_sha=who.cli_sha,
            engine_tag=who.engine_tag,
            engine_commit=who.engine_commit,
        )
        _stated(tag, expected, out)
        _sign(out / candidate.CANDIDATE_NAME, key)
        candidate.verify_release_set(out, expected=expected, artifact_base=base)
        shutil.rmtree(work, ignore_errors=True)  # inside the guard: an interrupt here cleans up too
    except BaseException as error:
        for name in _CANDIDATE_FILES:
            (out / name).unlink(missing_ok=True)
        shutil.rmtree(work, ignore_errors=True)
        if isinstance(error, (RuntimeError, OSError)):
            raise StepFailed("release_tool_failed") from None
        if isinstance(error, ValueError):
            raise _code(error) from None
        raise
    return out
