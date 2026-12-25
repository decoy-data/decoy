"""The two on-disk formats a release run hands to a later one: the sign inputs and the evidence.

Sign inputs (`decoy-release-sign-inputs/v1`): `sign-inputs.json` and, unless this is the first
release, `prior/version.json`, `prior/version.json.sig` and for a document the old key signed
`prior/signer.pub.pem`.

Evidence (`decoy-release-evidence/v1`): `run.json`, the approved `candidate.json`,
`manifests/<target>.json`, `sboms/<target>.cdx.json` and the sign inputs under `sign-inputs/`.

Both loaders take exactly those files, with exact types, and refuse an unknown schema. A prior
document is authenticated by `channel_document.authenticate_prior` on every load and again by
`Evidence.expectations`. A refusal is ``ValueError("<code>")``.
"""

from __future__ import annotations

import datetime as _dt
import os
import shutil
import tempfile
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from decoy.distribution import signing
from decoy.distribution import version_document as vd
from packaging_tools import candidate as candidate_mod
from packaging_tools import channel_document
from packaging_tools.release_expectations import (
    PriorChannel,
    ReleaseExpectations,
    SetIdentity,
    document_policy,
)

SIGN_SCHEMA = "decoy-release-sign-inputs/v1"
EVIDENCE_SCHEMA = "decoy-release-evidence/v1"
_HEAD = "sign-inputs.json"
_PRIOR = "prior/version.json"
_PRIOR_SIG = _PRIOR + ".sig"
_SIGNER = "prior/signer.pub.pem"
_SIGN_DIR = "sign-inputs/"
_RUN = "run.json"
_BUILD_FILES = ("manifest.json", "sbom.cdx.json")
_SIGN_FIELDS = {"schema", "run_id", "version", "created_at", "first_release"}
_RUN_FIELDS = {
    "schema",
    "run_id",
    "version",
    "created_at",
    "cli_sha",
    "engine_tag",
    "engine_commit",
}


@dataclass(frozen=True)
class SignInputs:
    """What a run signs from: its id, version and creation time, and the live document it was
    made over (None only for the first release)."""

    run_id: int
    version: str
    created_at: _dt.datetime
    live: channel_document.Live | None

    @property
    def first_release(self) -> bool:
        return self.live is None

    def prior(self) -> PriorChannel:
        """The prior policy, from the one prior rule run again now."""
        if self.live is not None:
            return channel_document.authenticate_prior(
                self.live.document, self.live.signature, previous_pem=self.live.signer_pem
            )
        if not channel_document.is_first_release(self.version):
            raise ValueError("release_evidence_invalid")
        return PriorChannel.first_release()


@dataclass(frozen=True)
class Evidence:
    """One run's record: who it was, the approved candidate, the stage manifests and SBOMs."""

    run_id: int
    version: str
    created_at: _dt.datetime
    identity: SetIdentity
    candidate: bytes
    manifests: Mapping[str, bytes]
    sboms: Mapping[str, bytes]
    sign_inputs: SignInputs

    def expectations(self) -> ReleaseExpectations:
        """What the run's release set must be. The prior is authenticated again here."""
        policy = document_policy(self.created_at, self.sign_inputs.prior())
        return ReleaseExpectations(self.version, self.identity, policy, self.manifests, self.sboms)


def _invalid() -> ValueError:
    return ValueError("release_evidence_invalid")


def _read_tree(root: Path, prefix: str = "") -> dict[str, bytes]:
    """Every regular file under ``root`` by its relative path. A link, a special file or an empty
    directory is refused, so an exact comparison of the names covers the whole tree."""
    files: dict[str, bytes] = {}
    with os.scandir(root) as entries:
        found = list(entries)
    if prefix and not found:
        raise _invalid()
    for entry in found:
        if entry.is_dir(follow_symlinks=False):
            files |= _read_tree(Path(entry.path), f"{prefix}{entry.name}/")
        elif entry.is_file(follow_symlinks=False):
            files[prefix + entry.name] = Path(entry.path).read_bytes()
        else:
            raise _invalid()
    return files


def _tree(root: Path) -> dict[str, bytes]:
    try:
        return _read_tree(Path(root))
    except (OSError, ValueError, RecursionError):
        pass  # refused below
    raise _invalid()


def _write_tree(out: Path, files: Mapping[str, bytes]) -> None:
    """Put ``files`` at ``out``, which must be absent or an empty directory, in one rename: a
    write that stops half way leaves ``out`` as it was, so it can be run again."""
    staged = None
    try:
        out = out.resolve()  # "." has no parent of its own to stage in
        out.parent.mkdir(parents=True, exist_ok=True)
        staged = Path(tempfile.mkdtemp(prefix=f".{out.name}.", dir=out.parent))
        for name, data in files.items():
            (staged / name).parent.mkdir(parents=True, exist_ok=True)
            (staged / name).write_bytes(data)
        staged.chmod(0o755)
        os.replace(staged, out)  # refused by the OS when ``out`` holds anything
        return
    except OSError:
        pass  # refused below
    finally:
        if staged is not None:
            shutil.rmtree(staged, ignore_errors=True)
    raise _invalid()


def _record(data: bytes, schema: str, fields: set[str]) -> dict[str, Any]:
    """A JSON object with exactly ``fields``, the ``schema``, a positive integer run id, a
    release version and a creation time in the document's time format."""
    value = candidate_mod.strict_json(data)
    if not isinstance(value, dict) or set(value) != fields or value["schema"] != schema:
        raise _invalid()
    run_id, version = value["run_id"], value["version"]
    if type(run_id) is not int or run_id < 1:
        raise _invalid()
    if type(version) is not str or not candidate_mod.is_release_version(version):
        raise _invalid()
    created = value["created_at"]
    if type(created) is not str or _time(created).strftime(vd.TIME_FORMAT) != created:
        raise _invalid()
    return value


def _time(text: str) -> _dt.datetime:
    return _dt.datetime.strptime(text, vd.TIME_FORMAT).replace(tzinfo=_dt.timezone.utc)


def _head(files: Mapping[str, bytes]) -> tuple[dict[str, Any], str | None]:
    """The checked `sign-inputs.json` and the old signer key, with the file set it implies."""
    try:
        head = _record(files[_HEAD], SIGN_SCHEMA, _SIGN_FIELDS)
        first = head["first_release"]
        signer = files[_SIGNER].decode("ascii") if _SIGNER in files else None
        wanted = {_HEAD}
        if first is False:
            wanted |= {_PRIOR, _PRIOR_SIG} | ({_SIGNER} if signer is not None else set())
        elif first is not True or not channel_document.is_first_release(head["version"]):
            raise _invalid()
        if set(files) == wanted:
            return head, signer
    except (ValueError, KeyError, TypeError, RecursionError):
        pass  # refused below
    raise _invalid()


def _sign_inputs(files: Mapping[str, bytes]) -> SignInputs:
    head, signer = _head(files)
    live = None
    if not head["first_release"]:
        document, signature = files[_PRIOR], files[_PRIOR_SIG]
        prior = channel_document.authenticate_prior(document, signature, previous_pem=signer)
        # A signer file beside a document the committed key signed is a file too many.
        if signer is not None and vd.verify_document(
            document,
            signature.decode("ascii").strip(),
            expected_public_pem=candidate_mod.committed_pins().main_pem,
        ):
            raise _invalid()
        live = channel_document.Live(document, signature, signer, prior)
    return SignInputs(head["run_id"], head["version"], _time(head["created_at"]), live)


def _sign_files(
    run_id: int, version: str, created_at: str, live: channel_document.Live | None
) -> dict[str, bytes]:
    head = {
        "schema": SIGN_SCHEMA,
        "run_id": run_id,
        "version": version,
        "created_at": created_at,
        "first_release": live is None,
    }
    files = {_HEAD: signing.canonical_bytes(head)}
    if live is not None:
        files[_PRIOR] = live.document
        files[_PRIOR_SIG] = live.signature
        if live.signer_pem is not None:
            files[_SIGNER] = live.signer_pem.encode("ascii")
    return files


def write_sign_inputs(
    out: Path,
    *,
    run_id: int,
    version: str,
    created_at: _dt.datetime,
    live: channel_document.Live | None,
) -> None:
    """Write the sign inputs. ``live`` is what `channel_document.read_live` returned; None is
    refused for any version that is not the first release. ``created_at`` is in UTC."""
    if live is None and not channel_document.is_first_release(version):
        channel_document.refuse_unreadable()
    if created_at.utcoffset() != _dt.timedelta(0):
        raise _invalid()
    files = _sign_files(run_id, version, created_at.strftime(vd.TIME_FORMAT), live)
    _sign_inputs(files)  # nothing is written that the loader would refuse
    _write_tree(Path(out), files)


def load_sign_inputs(directory: Path) -> SignInputs:
    return _sign_inputs(_tree(directory))


def _evidence_names(sign_files: Mapping[str, bytes]) -> set[str]:
    targets = candidate_mod.release_targets()
    return (
        {_RUN, candidate_mod.CANDIDATE_NAME}
        | {f"manifests/{t}.json" for t in targets}
        | {f"sboms/{t}.cdx.json" for t in targets}
        | {_SIGN_DIR + name for name in sign_files}
    )


def _evidence(files: Mapping[str, bytes]) -> Evidence:
    sign_files = {
        name.removeprefix(_SIGN_DIR): data
        for name, data in files.items()
        if name.startswith(_SIGN_DIR)
    }
    inputs = _sign_inputs(sign_files)
    try:
        if set(files) != _evidence_names(sign_files):
            raise _invalid()
        run = _record(files[_RUN], EVIDENCE_SCHEMA, _RUN_FIELDS)
        approved = files[candidate_mod.CANDIDATE_NAME]
        record = candidate_mod.check_candidate(candidate_mod.strict_json(approved))
        who = SetIdentity(run["cli_sha"], run["engine_tag"], run["engine_commit"])
        # The three records must describe one run and one checkout.
        agrees = (
            (run["run_id"], run["version"], _time(run["created_at"]))
            == (inputs.run_id, inputs.version, inputs.created_at)
            and record["cli_version"] == inputs.version
            and (record["cli_sha"], record["engine_tag"], record["engine_commit"])
            == (who.cli_sha, who.engine_tag, who.engine_commit)
        )
        if not agrees:
            raise _invalid()
        targets = sorted(candidate_mod.release_targets())
        return Evidence(
            inputs.run_id,
            inputs.version,
            inputs.created_at,
            who,
            approved,
            {t: files[f"manifests/{t}.json"] for t in targets},
            {t: files[f"sboms/{t}.cdx.json"] for t in targets},
            inputs,
        )
    except (ValueError, KeyError, TypeError, RecursionError):
        pass  # refused below
    raise _invalid()


def write_evidence(
    out: Path,
    *,
    sign_inputs: SignInputs,
    build: Mapping[str, Path],
    candidate: Path,
    identity: SetIdentity,
) -> None:
    """Write the evidence of one run. ``build`` maps each release target to its unpacked
    `evidence-<target>` directory and ``candidate`` is the approved `candidate.json`."""
    if set(build) != candidate_mod.release_targets():
        raise _invalid()
    created = sign_inputs.created_at.strftime(vd.TIME_FORMAT)
    sign_files = _sign_files(sign_inputs.run_id, sign_inputs.version, created, sign_inputs.live)
    run = {
        "schema": EVIDENCE_SCHEMA,
        "run_id": sign_inputs.run_id,
        "version": sign_inputs.version,
        "created_at": created,
        "cli_sha": identity.cli_sha,
        "engine_tag": identity.engine_tag,
        "engine_commit": identity.engine_commit,
    }
    files = {_RUN: signing.canonical_bytes(run)}
    files |= {_SIGN_DIR + name: data for name, data in sign_files.items()}
    for target, directory in build.items():
        found = _tree(directory)
        if set(found) != set(_BUILD_FILES):
            raise _invalid()
        files[f"manifests/{target}.json"] = found[_BUILD_FILES[0]]
        files[f"sboms/{target}.cdx.json"] = found[_BUILD_FILES[1]]
    approved = None
    try:
        approved = Path(candidate).read_bytes()
    except OSError:
        pass  # refused below
    if approved is None:
        raise _invalid()
    files[candidate_mod.CANDIDATE_NAME] = approved
    _evidence(files)  # nothing is written that the loader would refuse
    _write_tree(Path(out), files)


def load_evidence(directory: Path) -> Evidence:
    return _evidence(_tree(directory))
