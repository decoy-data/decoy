"""Assemble + sign the hosted version document from a set of built bundles (build host).

Reads the tarballs (+ their ``.sha256`` sidecars) in a dist dir, builds the v1 version
document (`decoy.distribution.version_document`), writes it as canonical bytes to
``version.json``, and detached-signs it to ``version.json.sig`` with the release key.
The signed document + its sidecar are what the install script and `decoy upgrade`
fetch from the Decoy-hosted endpoint.

The document is served static behind a CDN for V1 (packaging spec: "a static file is
acceptable for V1"); nothing here assumes a live service.
"""

from __future__ import annotations

import argparse
import datetime as _dt
import sys
import time
from pathlib import Path
from typing import Any

from packaging.version import InvalidVersion, Version

from decoy.distribution import manifest as manifest_mod
from decoy.distribution import release_identity
from decoy.distribution import targets as targets_mod
from decoy.distribution import version_document as vd
from decoy.distribution.errors import InstallError
from packaging_tools import candidate
from packaging_tools.release_expectations import DocumentPolicy, ReleaseExpectations

try:
    import tomllib
except ModuleNotFoundError:  # Python 3.10
    import tomli as tomllib  # type: ignore[no-redef]

_RELEASE_INPUTS = Path(__file__).resolve().parent / "release_inputs.toml"


def _read_sha256(sha_path: Path) -> str:
    # sha256sum format: "<hex>  <filename>"
    return sha_path.read_text(encoding="utf-8").split()[0]


def _artifact_entry(version: str, target: str, base_url: str, sha256: str) -> dict[str, str]:
    """The {url, sha256, sig} of one bundle: the one place an artifact URL is made for a document."""
    name = targets_mod.bundle_name(version, target)
    return {
        "url": release_identity.artifact_url(version, name, base_url),
        "sha256": sha256,
        "sig": release_identity.artifact_url(version, name + ".sig", base_url),
    }


def collect_artifacts(dist_dir: Path, *, version: str, base_url: str) -> dict[str, dict[str, str]]:
    """One {url, sha256, sig} per target that has a built tarball in ``dist_dir``.

    ``base_url`` is the artifact base (no version); URLs come from
    `release_identity.artifact_url`: ``<base>/v<version>/decoy-<version>-<target>.tar.gz`` + ``.sig``."""
    artifacts: dict[str, dict[str, str]] = {}
    for target in targets_mod.SUPPORTED_TARGETS:
        name = targets_mod.bundle_name(version, target)
        tarball = dist_dir / name
        sha_path = dist_dir / (name + ".sha256")
        sig_path = dist_dir / (name + ".sig")
        if not (tarball.exists() and sha_path.exists() and sig_path.exists()):
            continue
        # Cross-check the sidecar against the actual bytes so a stale sidecar can never
        # ship a wrong (signed) checksum.
        actual = manifest_mod.sha256_file(tarball)
        declared = _read_sha256(sha_path)
        if actual != declared:
            raise ValueError(f"{name}: sidecar sha256 {declared} != actual {actual}")
        artifacts[target] = _artifact_entry(version, target, base_url, actual)
    return artifacts


def committed_min_supported() -> str:
    """The floor every release `version.json` carries, from ``release_inputs.toml``."""
    value = tomllib.loads(_RELEASE_INPUTS.read_text(encoding="utf-8"))["min_supported"]
    # `vd.below_floor` reads an unparsable floor as "not below", so the floor is checked here.
    try:
        Version(value)
    except (InvalidVersion, TypeError):
        raise ValueError("candidate_document_invalid") from None
    return str(value)


def _release_document(
    version: str, policy: DocumentPolicy, artifacts: dict[str, dict[str, str]]
) -> dict[str, Any]:
    """The one place a release document is built. ``expires`` is not passed, so `vd.build_document`
    derives it from ``generated``. The floor and yank refusals are the installer's own predicates.
    Any failure is ``candidate_document_invalid``."""
    try:
        document = vd.build_document(
            latest=version,
            min_supported=committed_min_supported(),
            artifacts=artifacts,
            serial=policy.serial,
            yanked=list(policy.yanked),
            message=policy.message,
            generated=policy.generated,
        )
        stamp = _dt.datetime.strptime(policy.generated, vd.TIME_FORMAT).strftime(vd.TIME_FORMAT)
        if stamp != policy.generated or vd.below_floor(version, document):
            raise ValueError("document")
        if vd.is_yanked(document, version):
            raise ValueError("document")
        return document
    except (ValueError, KeyError, TypeError, OSError, InstallError):
        raise ValueError("candidate_document_invalid") from None


def release_metadata(version: str, policy: DocumentPolicy, *, artifact_base: str) -> dict[str, Any]:
    """The document check a caller can run before any bundle is signed. It builds the document
    over a planned artifact map (a digest is always 64 hex characters), so its size, floor and yank
    answers equal those of the final document."""
    planned = {
        target: _artifact_entry(version, target, artifact_base, "0" * 64)
        for target in sorted(candidate.release_targets())
    }
    return _release_document(version, policy, planned)


def release_document_bytes(dist: Path, *, expected: ReleaseExpectations, artifact_base: str) -> bytes:
    """The one writer of a release ``version.json``: the canonical bytes of a document with one
    artifact per release target found in ``dist``, the committed floor and the committed rotation
    statement, and the policy of ``expected``. The verifier calls it again, so a file that differs
    from this output in any byte is refused. Any failure is ``candidate_document_invalid``."""
    try:
        artifacts = collect_artifacts(dist, version=expected.version, base_url=artifact_base)
        if set(artifacts) != candidate.release_targets():
            raise ValueError("artifacts")
    except (ValueError, KeyError, TypeError, OSError, InstallError):
        raise ValueError("candidate_document_invalid") from None
    document = _release_document(expected.version, expected.policy, artifacts)
    return vd.canonical_document_bytes(document)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="make_version_document")
    ap.add_argument("--version", required=True, help="the latest release version")
    ap.add_argument("--min-supported", required=True)
    ap.add_argument("--dist", required=True, help="dir holding the built tarballs + sidecars")
    ap.add_argument("--base-url", required=True, help="artifact base URL, without the v<version> directory")
    ap.add_argument("--out", required=True, help="output path for version.json")
    ap.add_argument("--serial", type=int, default=None,
                    help="monotonic document serial (default: current unix time, always rising)")
    ap.add_argument("--valid-days", type=int, default=vd.DEFAULT_VALIDITY_DAYS,
                    help="days until the signed document expires; republish before then")
    ap.add_argument("--message", default="")
    ap.add_argument("--yanked", nargs="*", default=[])
    ap.add_argument("--sign", action="store_true")
    args = ap.parse_args(argv)

    dist = Path(args.dist)
    artifacts = collect_artifacts(dist, version=args.version, base_url=args.base_url)
    if not artifacts:
        sys.stderr.write("no bundles found in dist dir; nothing to publish\n")
        return 2

    doc = vd.build_document(
        latest=args.version,
        min_supported=args.min_supported,
        artifacts=artifacts,
        serial=args.serial if args.serial is not None else int(time.time()),
        expires=(_dt.datetime.now(tz=_dt.timezone.utc) + _dt.timedelta(days=args.valid_days)).strftime(vd.TIME_FORMAT),
        yanked=list(args.yanked),
        message=args.message,
    )
    data = vd.canonical_document_bytes(doc)
    out = Path(args.out)
    out.write_bytes(data)
    sys.stderr.write(f"wrote {out} ({len(artifacts)} target(s): {', '.join(sorted(artifacts))})\n")

    if args.sign:
        from packaging_tools.sign_release import load_private_key, sign_file

        sign_file(out, load_private_key())
        sys.stderr.write(f"signed {out} -> {out}.sig\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
