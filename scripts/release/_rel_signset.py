"""The one signing pass of a release (build host only).

`sign_set` turns packed stages into one signed release set, in a fixed order. Every check that
needs no key runs before the first `release_key()` call. The pass ends in `verify_release_set` with
the same expectations it signed from, and returns the directory only when that passes. On a refusal
the output directory holds no `candidate.json`, so a caller cannot upload a set the verifier refused.

Every repository input comes from `_rel_inputs.ROOT`, read at call time: the identity, the versions,
the SBOM and the pin lists are all of one checkout. A refusal is `StepFailed("<code>")`.
"""

from __future__ import annotations

import datetime as dt
import json
import os
import shutil
import tempfile
from collections.abc import Sequence
from pathlib import Path

import _rel_chain
import _rel_inputs
import _rel_key
from packaging_tools import build_bundle, candidate, make_version_document, sign_release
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


def _make_sbom(version: str, work: Path) -> bytes:
    """`sbom.sh` over the checkout's pin list, then its own validation. One read of the bytes."""
    bash, uv = shutil.which("bash"), shutil.which("uv")
    if bash is None or uv is None:
        raise StepFailed("release_tool_failed")
    script = str(_rel_inputs.sbom_script())
    made = work / candidate.sbom_name(version)
    pins = str(_rel_inputs.ROOT / "requirements-certified.txt")
    with tempfile.TemporaryDirectory(prefix="decoy-sbom-") as cwd:
        if _rel_inputs._run_tool([bash, script, pins, str(made)], cwd=Path(cwd)).returncode != 0:
            raise StepFailed("release_tool_failed")
        checked = _rel_inputs._run_tool([bash, script, "--validate", str(made)], cwd=Path(cwd))
    if checked.returncode != 0:
        raise StepFailed("candidate_sbom_invalid")
    try:
        data = made.read_bytes()
        candidate.check_sbom_bytes(data, version)
    except OSError:
        raise StepFailed("candidate_sbom_invalid") from None
    except ValueError as error:
        raise _code(error) from None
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
        sbom = _make_sbom(version, work)
        manifests = {t: (s / manifest_mod.MANIFEST_NAME).read_bytes() for s, t in stages.items()}
        expected = ReleaseExpectations(version, who, policy, manifests, sbom)
        (out / candidate.sbom_name(version)).write_bytes(sbom)
        try:
            template = sign_release.INSTALLER_TEMPLATE.read_text(encoding="utf-8")
            installer = sign_release.render_installer(template, pins.main_pem)
        except (OSError, ValueError):
            raise StepFailed("candidate_installer_key") from None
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
        for name in ("version.json", "install.sh", candidate.sbom_name(version)):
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
