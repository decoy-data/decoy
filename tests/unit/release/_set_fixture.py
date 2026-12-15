"""A small valid release set for the verifier tests, built without `sign_set`.

`make_set` writes tiny signed bundles (a signed `manifest.json`, the three pin files under
`site-packages/decoy/distribution/`), a signed `version.json`, a keyed `install.sh`, an SBOM,
every sidecar, then `candidate.write` and the two candidate signatures. A cell breaks one file and
calls `SetFixture.refresh` for the layers above it, so the named fault is the only one left.
"""

from __future__ import annotations

import getpass
import gzip
import hashlib
import io
import json
import re
import tarfile
import tempfile
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import quote

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from packaging_tools import build_bundle, candidate, make_version_document, sign_release
from packaging_tools.release_expectations import (
    DocumentPolicy,
    ReleaseExpectations,
    SetIdentity,
)
from tests.conftest import ReleasePins, public_pem
from tests.unit.distribution._helpers import INSTALL_SH
from tests.unit.release._stage_fixture import write_receipt

from decoy.distribution import manifest as manifest_mod
from decoy.distribution import signing
from decoy.distribution import version_document as vd
from decoy.distribution.signing import canonical_bytes

BASE = "https://dl.example.test/decoy"
TARGETS = ("linux-x86_64", "linux-aarch64", "macos-arm64")
PIN_DIR = "python/lib/python3.12/site-packages/decoy/distribution"
SHA = "a" * 40
ENGINE_COMMIT = "b" * 40
ENGINE_TAG = "v0.28.16"
Member = tuple[tarfile.TarInfo, bytes]


def installer_text(key: Ed25519PrivateKey, ssh_key: Ed25519PrivateKey | None = None) -> str:
    """install.sh with the PEM pin from ``key`` and the ssh pin from ``ssh_key`` (default ``key``)."""
    text = INSTALL_SH.read_text(encoding="utf-8")
    text = text.replace("__DECOY_RELEASE_PUBLIC_KEY__", sign_release.pinned_forms(key)[0])
    return text.replace(
        "__DECOY_RELEASE_SSH_PUBLIC_KEY__", sign_release.pinned_forms(ssh_key or key)[1]
    )


def _canonical(name: str) -> str:
    """PEP 503 normalized name."""
    return re.sub(r"[-_.]+", "-", name).lower()


def sbom_document(version: str, components: tuple[tuple[str, str], ...] = ()) -> dict:
    """A minimal CycloneDX 1.6 SBOM whose root component is the release, with ``components`` listed.
    Each component's ``purl`` is the one the generator writes."""
    root = {"type": "application", "name": "decoy-cli", "version": version}
    document: dict = {
        "bomFormat": "CycloneDX",
        "specVersion": "1.6",
        "metadata": {"component": root},
    }
    if components:
        document["components"] = [
            {
                "type": "library",
                "name": name,
                "version": v,
                "purl": f"pkg:pypi/{_canonical(name)}@{quote(v, safe='')}",
            }
            for name, v in components
        ]
    return document


def target_dependency(target: str) -> tuple[str, str]:
    """The one dependency a fixture bundle of ``target`` holds, so the targets differ. The name has a
    "k" because U+212A (KELVIN SIGN) lowercases to it."""
    return (f"dep-k-{target}", "1.0")


def read_tar(path: Path) -> list[Member]:
    with tarfile.open(path, "r:gz") as tar:
        return [
            (m, tar.extractfile(m).read() if m.isfile() else b"")  # type: ignore[union-attr]
            for m in tar.getmembers()
        ]


def write_tar(path: Path, members: list[Member]) -> None:
    raw = io.BytesIO()
    with tarfile.open(fileobj=raw, mode="w") as tar:
        for info, data in members:
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data) if info.isfile() else None)
    with path.open("wb") as fh, gzip.GzipFile(filename="", mode="wb", fileobj=fh, mtime=0) as gz:
        gz.write(raw.getvalue())


def new_member(name: str, data: bytes) -> Member:
    info = tarfile.TarInfo(name)
    info.mode = 0o644
    return info, data


@dataclass
class SetFixture:
    dist: Path
    work: Path
    key: Ed25519PrivateKey
    pins: ReleasePins
    version: str = "1.0.0"
    base: str = BASE
    targets: tuple[str, ...] = TARGETS
    serial: int = 7
    generated: str = "2026-12-01T00:00:00Z"
    yanked: tuple[str, ...] = ()
    message: str = ""
    extra: dict[str, bytes] = field(default_factory=dict)
    # The manifest bytes each `make_bundle` call wrote, and the expectations `make_set` builds once
    # from them. A cell never refreshes `expected`: the fixture must not vouch for its own change.
    manifests: dict[str, bytes] = field(default_factory=dict)
    sbom_bytes: dict[str, bytes] = field(default_factory=dict)
    expected: ReleaseExpectations | None = None

    # ---- names
    def bundle(self, target: str) -> str:
        return f"decoy-{self.version}-{target}.tar.gz"

    def sbom_of(self, target: str) -> str:
        return candidate.sbom_name(self.version, target)

    def sboms(self) -> list[str]:
        return [self.sbom_of(t) for t in self.targets]

    def bundles(self) -> list[str]:
        return [self.bundle(t) for t in self.targets]

    def primaries(self) -> list[str]:
        return [*self.bundles(), "version.json", "install.sh", *self.sboms()]

    def path(self, name: str) -> Path:
        return self.dist / name

    def top(self, target: str) -> str:
        return read_tar(self.path(self.bundle(target)))[0][0].name.split("/")[0]

    # ---- building blocks
    def make_bundle(
        self,
        target: str,
        *,
        declared_version: str | None = None,
        declared_target: str | None = None,
        manifest_key: Ed25519PrivateKey | None = None,
        main_pin: bytes | None = None,
        backup_pin: bytes | None = ...,  # type: ignore[assignment]
        statement: bytes | None = ...,  # type: ignore[assignment]
        mutate: Callable[[Path], None] | None = None,
    ) -> Path:
        """One bundle at its file name. The pin files default to the committed ones. ``mutate``
        edits the stage tree after every file is written and before the manifest is computed."""
        version, tgt = declared_version or self.version, declared_target or target
        stage = Path(tempfile.mkdtemp(prefix=f"stage-{target}-", dir=self.work))
        pin_dir = stage / PIN_DIR
        pin_dir.mkdir(parents=True)
        (stage / "payload.txt").write_bytes(b"payload\n")
        (stage / "BUNDLE_INFO.json").write_bytes(build_bundle.bundle_info_bytes(version, tgt))
        for runnable in (stage / "decoy", stage / "python" / "bin" / "python3"):
            runnable.parent.mkdir(parents=True, exist_ok=True)
            runnable.write_bytes(b"#!/bin/sh\n")
            runnable.chmod(0o755)
        (pin_dir / "release_key.pub.pem").write_bytes(
            self.pins.main_file.read_bytes() if main_pin is None else main_pin
        )
        if backup_pin is ...:
            backup_pin = self.pins.backup_file.read_bytes()
        if backup_pin is not None:
            (pin_dir / "release_backup_key.pub.pem").write_bytes(backup_pin)
        if statement is ...:
            statement = (
                self.pins.statement_file.read_bytes() if self.pins.statement_file.exists() else None
            )
        if statement is not None:
            (pin_dir / "key_rotation.json").write_bytes(statement)
        # The bundle carries its own SBOM and the set file is a copy of it.
        document = sbom_document(self.version, (target_dependency(target),))
        self.sbom_bytes[target] = json.dumps(document).encode("utf-8")
        (stage / build_bundle.SBOM_NAME).write_bytes(self.sbom_bytes[target])
        self.path(self.sbom_of(target)).write_bytes(self.sbom_bytes[target])
        write_receipt(stage, tgt)
        if mutate is not None:
            mutate(stage)
        manifest = manifest_mod.compute_manifest(stage, version=version, target=tgt)
        (stage / manifest_mod.MANIFEST_NAME).write_bytes(canonical_bytes(manifest))
        self.manifests[target] = canonical_bytes(manifest)
        done = build_bundle.finish_bundle(
            stage, out_dir=self.work / "out", private_key=manifest_key or self.key
        )
        target_path = self.path(self.bundle(target))
        target_path.write_bytes(done["tarball"].read_bytes())
        return target_path

    def sidecars(self, name: str, key: Ed25519PrivateKey | None = None) -> None:
        """The three sidecars of ``name``, made with ``key`` (default the release key)."""
        key = key or self.key
        file = self.path(name)
        digest = manifest_mod.sha256_file(file)
        self.path(name + ".sha256").write_bytes(manifest_mod.checksum_line(digest, name))
        sign_release.sign_file(file, key)
        sign_release.sshsig_file(file, self.path(name + ".sshsig"), key)

    def document(self, **edits: object) -> dict:
        """The payload `release_document_bytes` should make from the files here, built from
        `vd.build_document` directly, with ``edits`` applied to its top-level fields."""
        artifacts = make_version_document.collect_artifacts(
            self.dist, version=self.version, base_url=self.base
        )
        doc = vd.build_document(
            latest=self.version,
            min_supported=make_version_document.committed_min_supported(),
            artifacts=artifacts,
            serial=self.serial,
            yanked=list(self.yanked),
            message=self.message,
            generated=self.generated,
        )
        doc.update(edits)
        return doc

    def write_document(self, doc: dict | None = None, *, raw: bytes | None = None) -> None:
        data = raw if raw is not None else vd.canonical_document_bytes(doc or self.document())
        self.path("version.json").write_bytes(data)

    def write_candidate(self) -> None:
        candidate.write(
            self.dist,
            cli_version=self.version,
            cli_sha=SHA,
            engine_tag=ENGINE_TAG,
            engine_commit=ENGINE_COMMIT,
        )

    def sign_candidate(self, key: Ed25519PrivateKey | None = None) -> None:
        file = self.path(candidate.CANDIDATE_NAME)
        sign_release.sign_file(file, key or self.key)
        sign_release.sshsig_file(
            file, self.path(candidate.CANDIDATE_NAME + ".sshsig"), key or self.key
        )

    # ---- layers
    def refresh(self, layer: str = "candidate") -> None:
        """Remake the layers above a fault. ``primaries``: the sidecars of every primary but the
        document, then the document from the files here, its sidecars, and the candidate.
        ``sidecars``: the sidecars of every primary and above. ``candidate``: the listing, the
        record and its signatures. ``sigs``: only the two candidate signatures."""
        if layer == "primaries":
            for name in (*self.bundles(), "install.sh", *self.sboms()):
                self.sidecars(name)
            self.write_document()
            self.sidecars("version.json")
        elif layer == "sidecars":
            for name in self.primaries():
                self.sidecars(name)
        if layer != "sigs":
            self.write_candidate()
        self.sign_candidate()

    def replace(self, name: str, data: bytes | str) -> None:
        """Write a primary file, remake its sidecars, then the candidate layers."""
        self.path(name).write_bytes(data.encode() if isinstance(data, str) else data)
        self.sidecars(name)
        self.refresh("candidate")

    def rewrite_sums(self, text: str) -> None:
        """Put ``text`` in `SHA256SUMS` with a record and signatures that match it, so only the
        listing is wrong."""
        self.path(candidate.SUMS_NAME).write_text(text, encoding="utf-8")
        record = json.loads(self.path(candidate.CANDIDATE_NAME).read_text(encoding="utf-8"))
        record["sha256sums_sha256"] = hashlib.sha256(text.encode()).hexdigest()
        self.path(candidate.CANDIDATE_NAME).write_text(
            json.dumps(record, sort_keys=True, indent=2) + "\n", encoding="utf-8"
        )
        self.sign_candidate()

    def edit_bundle(self, target: str, edit: Callable[[list[Member]], list[Member]]) -> None:
        """Rewrite a bundle's members with ``edit`` and remake everything above it."""
        path = self.path(self.bundle(target))
        write_tar(path, edit(read_tar(path)))
        self.refresh("primaries")

    def add_signed(self, name: str, data: bytes = b"x") -> None:
        """A file with every sidecar, then the candidate layers: a fully signed addition."""
        self.path(name).write_bytes(data)
        self.sidecars(name)
        self.refresh("candidate")


def rotate(
    pins: ReleasePins, tmp_path: Path, new: Ed25519PrivateKey, monkeypatch, epoch: int = 2
) -> None:
    """Commit a real rotation statement: the backup key revokes the current main key and names
    ``new``, then ``new`` becomes the main pin (the state after the commit)."""
    passphrase = "throwaway-pass"
    monkeypatch.setattr(getpass, "getpass", lambda prompt="": passphrase)
    backup = tmp_path / f"backup{epoch}.enc"
    backup.write_bytes(
        pins.b.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.BestAvailableEncryption(passphrase.encode()),
        )
    )
    new_pub = tmp_path / f"new{epoch}.pub"
    new_pub.write_text(public_pem(new), encoding="utf-8")
    argv = ["rotation", "--backup-key-file", str(backup), "--new-main-pub", str(new_pub)]
    argv += ["--epoch", str(epoch), "--revoke-pub", str(pins.main_file)]
    assert sign_release.main(argv) == 0
    pins.main_file.write_text(public_pem(new), encoding="utf-8")


def make_set(
    tmp_path: Path,
    pins: ReleasePins,
    *,
    key: Ed25519PrivateKey | None = None,
    targets: tuple[str, ...] = TARGETS,
    base: str = BASE,
    version: str = "1.0.0",
    yanked: tuple[str, ...] = (),
    message: str = "",
) -> SetFixture:
    """A valid signed set. ``key`` is the release key and defaults to the committed main key."""
    key = key or pins.k1
    assert signing.canonical_public_pem(public_pem(key)) == public_pem(key)
    dist, work = tmp_path / "dist", tmp_path / "work"
    dist.mkdir()
    work.mkdir()
    fx = SetFixture(
        dist, work, key, pins, version=version, base=base, targets=targets, yanked=yanked,
        message=message,
    )  # fmt: skip
    for target in targets:
        fx.make_bundle(target)
    fx.path("install.sh").write_text(installer_text(key), encoding="utf-8")
    for name in (*fx.bundles(), "install.sh", *fx.sboms()):
        fx.sidecars(name)
    fx.write_document()
    fx.sidecars("version.json")
    fx.write_candidate()
    fx.sign_candidate()
    fx.expected = ReleaseExpectations(
        version=version,
        identity=SetIdentity(SHA, ENGINE_TAG, ENGINE_COMMIT),
        policy=DocumentPolicy(fx.serial, fx.generated, yanked, message),
        stage_manifests=dict(fx.manifests),
        sboms=dict(fx.sbom_bytes),
    )
    return fx
