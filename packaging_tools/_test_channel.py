"""The test side of the signed-document checks (`packaging_tools.signed_checks`).

A real bundle is copied, its pinned public key is replaced by a throwaway one and the copy is
signed again. Nothing else in it changes, so the installed copy runs the shipped code. The copy is
served with a signed version document from a loopback HTTPS endpoint and driven from a clean home.

The throwaway private key stays in memory. The one exception is the short-lived file
`ssh-keygen` needs, which `sign_release` puts under `tempfile.tempdir`: the run folder.

Nothing here may reach a release: every shipped client and `candidate.check_pin_files` refuse a
copy made this way, and the caller removes the run folder that holds it.
"""

from __future__ import annotations

import datetime as dt
import http.server
import ipaddress
import json
import os
import select
import shutil
import ssl
import subprocess
import tarfile
import threading
import time
from dataclasses import dataclass
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.x509.oid import NameOID

from decoy.distribution import (
    installer,
    release_identity,
    signing,
    targets,
    verify_extracted,
)
from decoy.distribution import manifest as manifest_mod
from decoy.distribution import version_document as vd
from packaging_tools import sign_release

_PIN_GLOB = "**/site-packages/decoy/distribution/release_key.pub.pem"
_COMMAND_TIMEOUT = 900
_DOCUMENT_PATH = "cli/version.json"
_ARTIFACT_DIR = "releases"
_SIDECARS = ("", ".sha256", ".sig", ".sshsig")


class Unusable(Exception):
    """An input the check cannot start from. The message is a fixed code."""


@dataclass(frozen=True)
class Bundle:
    """One test copy and what it was made from."""

    path: Path
    version: str
    target: str
    source_name: str
    source_sha256: str
    source_pin: str
    signed_by: str

    def record(self) -> dict[str, str]:
        return {
            "file": self.source_name,
            "version": self.version,
            "sha256": self.source_sha256,
            "pinned_key": self.source_pin,
            "signed_by": self.signed_by,
        }


def _files(manifest: dict) -> dict[str, dict]:
    return {entry["path"]: entry for entry in manifest["files"]}


def retrust(source: Path, *, trusted_pem: str, key: Ed25519PrivateKey, work: Path) -> Bundle:
    """A copy of the signed bundle ``source`` that pins ``key``'s public half, under ``work``.

    ``source`` must be signed by ``trusted_pem``. The pin file is the one file that may differ
    between the two manifests; anything else is refused."""
    try:
        data = source.read_bytes()
        signature = source.with_name(source.name + ".sig").read_text(encoding="ascii").strip()
    except (OSError, ValueError):
        raise Unusable("input_bundle_or_signature_unreadable") from None
    if not signing.verify_detached(data, signature, expected_public_pem=trusted_pem):
        raise Unusable("input_signature_invalid")
    unpacked = work / "unpacked"
    stage = installer.extract_bundle(data, unpacked)
    if verify_extracted.verify_extracted(stage, expected_public_pem=trusted_pem):
        raise Unusable("input_manifest_invalid")
    pins = list(stage.glob(_PIN_GLOB))
    if len(pins) != 1:
        raise Unusable("input_has_no_single_pinned_key")
    old = json.loads((stage / manifest_mod.MANIFEST_NAME).read_bytes())
    source_pin = signing.fingerprint(pins[0].read_text(encoding="utf-8"))
    pins[0].write_text(sign_release.public_key_pem(key), encoding="utf-8")
    new = manifest_mod.compute_manifest(stage, version=old["version"], target=old["target"])
    before, after = _files(old), _files(new)
    changed = {p for p in before.keys() | after.keys() if before.get(p) != after.get(p)}
    if changed != {pins[0].relative_to(stage).as_posix()}:
        raise Unusable("copy_differs_in_more_than_the_pinned_key")
    manifest_bytes = signing.canonical_bytes(new)
    (stage / manifest_mod.MANIFEST_NAME).write_bytes(manifest_bytes)
    (stage / manifest_mod.MANIFEST_SIG_NAME).write_text(
        sign_release.sign_bytes(manifest_bytes, key) + "\n", encoding="utf-8"
    )
    packed = work / targets.bundle_name(old["version"], old["target"])
    # Fast compression: this archive is read once and never published.
    with tarfile.open(packed, "w:gz", compresslevel=1) as tar:
        tar.add(stage, arcname=packed.name.removesuffix(".tar.gz"))
    shutil.rmtree(unpacked)
    sign_release.write_sidecars(packed, key)
    return Bundle(
        packed,
        old["version"],
        old["target"],
        source.name,
        manifest_mod.sha256_bytes(data),
        source_pin,
        signing.fingerprint(trusted_pem),
    )


def loopback_identity() -> tuple[bytes, bytes]:
    """A fresh self-signed certificate and key for 127.0.0.1, both PEM. Also used by the tests."""
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "127.0.0.1")])
    now = dt.datetime.now(dt.timezone.utc)
    cert = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - dt.timedelta(days=1))
        .not_valid_after(now + dt.timedelta(days=1))
        .add_extension(
            x509.SubjectAlternativeName([x509.IPAddress(ipaddress.ip_address("127.0.0.1"))]),
            critical=False,
        )
        .sign(key, hashes.SHA256())
    )
    return cert.public_bytes(serialization.Encoding.PEM), key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.TraditionalOpenSSL,
        serialization.NoEncryption(),
    )


class Endpoint:
    """A loopback HTTPS server over ``served`` that keeps each request's path and headers.

    ``trust_file`` holds the certificate only; the server's key file is removed once loaded."""

    def __init__(self, run: Path) -> None:
        self.served = run / "served"
        self.served.mkdir()
        self.requests: list[tuple[str, dict[str, str]]] = []
        self.trust_file = run / "trust.pem"
        cert, key = loopback_identity()
        self.trust_file.write_bytes(cert)
        identity = run / "server.pem"
        identity.write_bytes(cert + key)
        self._context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        try:
            self._context.load_cert_chain(identity)
        finally:
            identity.unlink()
        self._server: http.server.ThreadingHTTPServer | None = None
        self.base = ""

    def start(self) -> None:
        endpoint = self

        class Handler(http.server.SimpleHTTPRequestHandler):
            def do_GET(self) -> None:
                endpoint.requests.append((self.path, dict(self.headers.items())))
                super().do_GET()

            def log_message(self, format: str, *args: object) -> None:
                pass

        def make(*args, **kwargs):
            return Handler(*args, directory=str(self.served), **kwargs)

        self._server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), make)
        self._server.socket = self._context.wrap_socket(self._server.socket, server_side=True)
        self.base = f"https://127.0.0.1:{self._server.server_address[1]}"
        threading.Thread(target=self._server.serve_forever, daemon=True).start()

    def stop(self) -> None:
        if self._server is not None:
            self._server.shutdown()
            self._server.server_close()
            self._server = None

    def artifacts_asked(self, since: int) -> list[str]:
        return [p for p, _ in self.requests[since:] if p.startswith(f"/{_ARTIFACT_DIR}/")]

    def publish(
        self,
        key: Ed25519PrivateKey,
        *,
        latest: str,
        serial: int,
        bundles: tuple[Bundle, ...] = (),
        yanked: tuple[str, ...] = (),
        expired: bool = False,
    ) -> None:
        """Serve each bundle at its release path and a version document signed by ``key``."""
        artifacts: dict[str, dict[str, str]] = {}
        for bundle in bundles:
            name = bundle.path.name
            folder = self.served / _ARTIFACT_DIR / f"v{bundle.version}"
            folder.mkdir(parents=True, exist_ok=True)
            for suffix in _SIDECARS:
                link = folder / (name + suffix)
                if not link.exists():
                    link.symlink_to(bundle.path.with_name(name + suffix))
            if bundle.version == latest:
                url = release_identity.artifact_url(latest, name, f"{self.base}/{_ARTIFACT_DIR}")
                digest = manifest_mod.sha256_file(bundle.path)
                artifacts[bundle.target] = {"url": url, "sha256": digest, "sig": url + ".sig"}
        times = {}
        if expired:
            times = {"generated": "2000-01-01T00:00:00Z", "expires": "2000-01-31T00:00:00Z"}
        document = vd.build_document(
            latest=latest,
            min_supported="0.0.1",
            serial=serial,
            yanked=list(yanked),
            artifacts=artifacts,
            **times,
        )
        # The committed rotation statement names the real key; the test channel has none.
        document.pop("key_rotation", None)
        data = vd.canonical_document_bytes(document)
        path = self.served / _DOCUMENT_PATH
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        path.with_name(path.name + ".sig").write_text(
            sign_release.sign_bytes(data, key) + "\n", encoding="utf-8"
        )


@dataclass(frozen=True)
class Ran:
    code: int
    out: str
    err: str


def run_in_terminal(argv: list[str], *, env: dict[str, str], cwd: Path) -> Ran:
    """Run ``argv`` with a terminal on stdin and stdout and a second one on stderr, so the
    product sees an interactive session and the two streams stay apart."""
    import pty  # POSIX only, and this module is also imported for `loopback_identity`

    out_read, out_write = pty.openpty()
    err_read, err_write = pty.openpty()
    chunks: dict[int, list[bytes]] = {out_read: [], err_read: []}
    try:
        process = subprocess.Popen(
            argv, stdin=out_write, stdout=out_write, stderr=err_write, env=env, cwd=cwd
        )
    finally:
        os.close(out_write)
        os.close(err_write)
    deadline = time.monotonic() + _COMMAND_TIMEOUT
    open_ends = [out_read, err_read]
    try:
        while open_ends:
            if time.monotonic() > deadline:
                raise subprocess.TimeoutExpired(argv, _COMMAND_TIMEOUT)
            for end in select.select(open_ends, [], [], 1.0)[0]:
                try:
                    data = os.read(end, 65536)
                except OSError:  # Linux reports the closed far end as EIO
                    data = b""
                if data:
                    chunks[end].append(data)
                else:
                    open_ends.remove(end)
        code = process.wait(timeout=30)
    finally:
        if process.poll() is None:
            process.kill()
            process.wait()
        os.close(out_read)
        os.close(err_read)
    out, err = (
        b"".join(chunks[end]).decode("utf-8", "replace").replace("\r\n", "\n")
        for end in (out_read, err_read)
    )
    return Ran(code, out, err)


class Machine:
    """A clean home under ``root``. Nothing of the caller's environment but PATH reaches it."""

    def __init__(self, root: Path, endpoint: Endpoint) -> None:
        self.root = root
        self.home = root / "home"
        self.endpoint = endpoint
        for name in ("user", "tmp"):
            (root / name).mkdir(parents=True)

    def env(self, **extra: str) -> dict[str, str]:
        return {
            "PATH": os.environ.get("PATH", os.defpath),
            "LANG": "C.UTF-8",
            "TERM": "xterm",
            "SHELL": "/bin/sh",
            "HOME": str(self.root / "user"),
            "TMPDIR": str(self.root / "tmp"),
            "DECOY_HOME": str(self.home),
            "DECOY_BIN_DIR": str(self.root / "bin"),
            "DECOY_VERSION_URL": f"{self.endpoint.base}/{_DOCUMENT_PATH}",
            "DECOY_BUNDLE_BASE": f"{self.endpoint.base}/{_ARTIFACT_DIR}",
            "SSL_CERT_FILE": str(self.endpoint.trust_file),
            **extra,
        }

    def install(self, bundle: Bundle, public_pem: str) -> Ran:
        """The shipped installer, rendered with ``public_pem`` as a release renders it."""
        script = self.root / "install.sh"
        template = sign_release.INSTALLER_TEMPLATE.read_text(encoding="utf-8")
        script.write_text(sign_release.render_installer(template, public_pem), encoding="utf-8")
        return self._run(
            ["sh", str(script), "--version", bundle.version],
            self.env(DECOY_LOCAL_BUNDLE=str(bundle.path), DECOY_NO_UPDATE_CHECK="1"),
        )

    def decoy(self, *args: str, terminal: bool = False, **extra: str) -> Ran:
        argv = [str(self.root / "bin" / "decoy"), *args]
        if terminal:
            return run_in_terminal(argv, env=self.env(**extra), cwd=self.root)
        return self._run(argv, self.env(**extra))

    def _run(self, argv: list[str], env: dict[str, str]) -> Ran:
        done = subprocess.run(
            argv,
            env=env,
            cwd=self.root,
            capture_output=True,
            text=True,
            stdin=subprocess.DEVNULL,
            timeout=_COMMAND_TIMEOUT,
        )
        return Ran(done.returncode, done.stdout, done.stderr)
