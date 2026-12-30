"""A file-backed update channel for the `decoy upgrade` rotation tests.

Real Ed25519 keys, real signatures, a real (tiny) signed bundle and the real `decoy upgrade`
command: nothing about the trust decision is mocked. The channel serves the version document and
the bundle from a dict that replaces `upgrade._fetch`, and the post-swap check runs a real launcher
that prints the version.
"""

from __future__ import annotations

import base64
import json
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from tests.conftest import ReleasePins, public_pem
from tests.unit.test_distribution import _deterministic_targz
from typer.testing import CliRunner

from decoy.__main__ import app
from decoy.distribution import installer, layout, signing, trust_state
from decoy.distribution import manifest as manifest_mod
from decoy.distribution import version_document as vd

TARGET = "linux-x86_64"
DOC_URL = "https://channel.example.invalid/cli/version.json"
FUTURE = "2999-01-01T00:00:00Z"
STATEMENT_SCHEMA = "cli-key-rotation/v1"
runner = CliRunner()

skip_without_lock = pytest.mark.skipif(
    sys.platform.startswith("win"), reason="no install lock on Windows until WIN-FEAS CW1"
)


def b64(raw: bytes) -> str:
    return base64.b64encode(raw).decode("ascii")


def fp(key: Ed25519PrivateKey) -> str:
    return signing.fingerprint(public_pem(key))


def statement_field(
    signer: Ed25519PrivateKey,
    *,
    main: Ed25519PrivateKey,
    revokes: list[Ed25519PrivateKey],
    epoch: int = 2,
    schema: str = STATEMENT_SCHEMA,
) -> str:
    """The wire form of a rotation statement: base64 of its canonical envelope."""
    payload = {
        "schema_version": schema,
        "epoch": epoch,
        "main_key": public_pem(main),
        "revokes": sorted(fp(k) for k in revokes),
        "issued": "2027-03-01T00:00:00Z",
    }
    envelope = {
        "alg": signing.SIGNATURE_ALG,
        "payload": payload,
        "signature": b64(signer.sign(signing.canonical_bytes(payload))),
        "public_key": public_pem(signer),
    }
    return b64(signing.canonical_bytes(envelope))


def _write_bundle(
    root: Path,
    signer: Ed25519PrivateKey,
    version: str,
    extra: dict[str, str] | None = None,
) -> bytes:
    """A signed bundle whose launcher prints its version, as the post-swap check expects."""
    stage = root / f"decoy-{version}-{TARGET}"
    (stage / "python" / "bin").mkdir(parents=True)
    interpreter = stage / "python" / "bin" / "python3.12"
    interpreter.write_text("#!/bin/sh\necho ok\n")
    (stage / "python" / "bin" / "python3").symlink_to("python3.12")
    launcher = stage / "decoy"
    launcher.write_text(f'#!/bin/sh\necho "decoy {version}"\n')
    for script in (interpreter, launcher):
        script.chmod(0o755)
    (stage / "BUNDLE_INFO.json").write_text(json.dumps({"version": version, "target": TARGET}))
    for name, text in (extra or {}).items():
        (stage / name).parent.mkdir(parents=True, exist_ok=True)
        (stage / name).write_text(text)
    man = manifest_mod.compute_manifest(stage, version=version, target=TARGET)
    man_bytes = signing.canonical_bytes(man)
    (stage / manifest_mod.MANIFEST_NAME).write_bytes(man_bytes)
    (stage / manifest_mod.MANIFEST_SIG_NAME).write_text(b64(signer.sign(man_bytes)))
    tarball = root / f"decoy-{version}-{TARGET}.tar.gz"
    _deterministic_targz(stage, tarball)
    return tarball.read_bytes()


@dataclass
class Channel:
    """What the version endpoint serves, and how to run `decoy upgrade` against it."""

    pins: ReleasePins
    tmp: Path
    home: Path
    served: dict[str, bytes] = field(default_factory=dict)
    published: int = 0

    def _serve_bundle(self, url: str, data: bytes, signer: Ed25519PrivateKey) -> None:
        self.served[url] = data
        self.served[url + ".sig"] = b64(signer.sign(data)).encode("ascii")

    def publish(
        self,
        signer: Ed25519PrivateKey,
        *,
        version: str = "99.0.0",
        serial: int = 5,
        statement: str | None = None,
        bundle_signer: Ed25519PrivateKey | None = None,
        schema: str | None = None,
        also_bundle: str | None = None,
    ) -> tuple[bytes, str]:
        """Serve a version document signed by ``signer`` and a bundle signed by ``bundle_signer``
        (default ``signer``). ``statement`` is the base64 wire form; ``also_bundle`` serves a second,
        older version at its pinned-download URL. Returns the document bytes and detached
        signature, for tests that call the installer directly."""
        self.published += 1
        work = self.tmp / f"publish-{self.published}"
        work.mkdir()
        bundle_key = bundle_signer or signer
        tar_bytes = _write_bundle(work, bundle_key, version)
        bundle_url = f"https://channel.example.invalid/b/decoy-{version}-{TARGET}.tar.gz"
        self._serve_bundle(bundle_url, tar_bytes, bundle_key)
        if also_bundle is not None:
            older = _write_bundle(work / "older", bundle_key, also_bundle)
            base = installer.resolve_bundle_base(None)
            self._serve_bundle(installer._bundle_url(base, also_bundle, TARGET), older, bundle_key)
        document = vd.build_document(
            latest=version,
            min_supported="0.0.1",
            serial=serial,
            expires=FUTURE,
            artifacts={
                TARGET: {
                    "url": bundle_url,
                    "sha256": manifest_mod.sha256_bytes(tar_bytes),
                    "sig": bundle_url + ".sig",
                }
            },
        )
        if statement is not None:
            document["key_rotation"] = statement
        if schema is not None:
            document["schema_version"] = schema
        data = vd.canonical_document_bytes(document)
        sig = b64(signer.sign(data))
        self.served[DOC_URL] = data
        self.served[DOC_URL + ".sig"] = sig.encode("ascii")
        return data, sig

    def serve_raw(self, data: bytes, signer: Ed25519PrivateKey) -> None:
        """Serve exact document bytes, for shapes `build_document` will not make."""
        self.served[DOC_URL] = data
        self.served[DOC_URL + ".sig"] = b64(signer.sign(data)).encode("ascii")

    def fetch(self, url: str, purpose: str = "upgrade_artifact") -> bytes:
        if url not in self.served:
            raise OSError("not served")
        return self.served[url]

    def run(self, *args: str, json_out: bool = False):
        argv = ["upgrade", "--url", DOC_URL, *args, *(["--json"] if json_out else [])]
        return runner.invoke(app, argv)

    def error(self, *args: str) -> dict[str, Any]:
        """Run with `--json`, expect exit 3 and return the `decoy-error-v1` object."""
        result = self.run(*args, json_out=True)
        assert result.exit_code == 3, result.output
        return json.loads(result.stdout)

    def state_bytes(self) -> bytes | None:
        path = self.home / trust_state.TRUST_STATE_FILE
        return path.read_bytes() if path.exists() else None

    def state(self) -> trust_state.TrustState:
        return trust_state.read_trust_state(self.home)

    def current(self) -> str | None:
        return layout.read_current_version(self.home)

    def snapshot(self) -> tuple[bytes | None, str | None]:
        """What a refused run must leave untouched: the trust state bytes and `current`."""
        return self.state_bytes(), self.current()


def pin_main(pins: ReleasePins, key: Ed25519PrivateKey) -> None:
    """Make this runtime pin ``key`` as its main release key."""
    pins.main_file.write_text(public_pem(key), encoding="utf-8")
