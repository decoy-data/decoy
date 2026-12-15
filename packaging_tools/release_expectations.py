"""What a release set must be, stated before the set exists.

`ReleaseExpectations` holds every value a verifier compares a set with: the version, the commits,
the document policy, the bytes of each stage manifest and of each stage SBOM. The caller resolves them from
the checkout, the committed pins and the run inputs, never from the directory under check, so a file
cannot vouch for itself. The class has no constructor that reads a directory.

This module imports `decoy.distribution` and the standard library only, so `candidate` and
`make_version_document` can both import it with no cycle. It raises its one code as
``ValueError("candidate_document_invalid")``.
"""

from __future__ import annotations

import datetime as _dt
from collections.abc import Mapping
from dataclasses import dataclass

from decoy.distribution import version_document as vd


@dataclass(frozen=True)
class SetIdentity:
    """The three candidate fields that are not derived from the stages."""

    cli_sha: str
    engine_tag: str
    engine_commit: str


@dataclass(frozen=True)
class PriorChannel:
    """The policy of the last authenticated channel document: its serial, the yanked versions and
    the message the next document keeps."""

    serial: int
    yanked: tuple[str, ...]
    message: str

    @classmethod
    def first_release(cls) -> PriorChannel:
        """Serial 0, no yanks, an empty message. The only way to say "no prior document"; a caller
        picks it by name, and nothing here falls back to it."""
        return cls(0, (), "")


def prior_from_document(data: bytes, signature_b64: str, public_pem: str) -> PriorChannel:
    """The policy of a channel document that verifies under ``public_pem``. Any failure of the
    signature, the parse or a field type is ``candidate_document_invalid``."""
    try:
        if not vd.verify_document(data, signature_b64, expected_public_pem=public_pem):
            raise ValueError("candidate_document_invalid")
        payload = vd.parse_document(data)
        serial, yanked, message = payload["serial"], payload["yanked"], payload["message"]
        if (
            type(serial) is not int
            or serial < 1
            or not isinstance(yanked, list)
            or not all(isinstance(v, str) for v in yanked)
            or not isinstance(message, str)
        ):
            raise ValueError("candidate_document_invalid")
    except (ValueError, KeyError, TypeError):
        raise ValueError("candidate_document_invalid") from None
    return PriorChannel(serial, tuple(yanked), message)


@dataclass(frozen=True)
class DocumentPolicy:
    """The four fields of a release document that are policy, not content. There is no
    ``expires``: `vd.build_document` derives it from ``generated``."""

    serial: int
    generated: str
    yanked: tuple[str, ...]
    message: str


def document_policy(run_created: _dt.datetime, prior: PriorChannel) -> DocumentPolicy:
    """The policy of the next document. ``run_created`` is a timezone-aware UTC clock, cut to whole
    seconds. The serial rises past the prior one and past the epoch second; yanks and the message
    carry over."""
    if run_created.tzinfo is None or run_created.utcoffset() != _dt.timedelta(0):
        raise ValueError("candidate_document_invalid")
    created = run_created.replace(microsecond=0)
    return DocumentPolicy(
        serial=max(prior.serial + 1, int(created.timestamp())),
        generated=created.strftime(vd.TIME_FORMAT),
        yanked=prior.yanked,
        message=prior.message,
    )


@dataclass(frozen=True)
class ReleaseExpectations:
    """Everything a set is compared with. ``stage_manifests`` maps each release target to the bytes
    of that stage's ``manifest.json``; ``sboms`` maps each target to the bytes of the SBOM its bundle
    carries."""

    version: str
    identity: SetIdentity
    policy: DocumentPolicy
    stage_manifests: Mapping[str, bytes]
    sboms: Mapping[str, bytes]
