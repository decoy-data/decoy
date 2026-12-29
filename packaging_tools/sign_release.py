"""Release signing: Ed25519 key custody + detached signatures (build host only).

Established methodology: Ed25519 via `cryptography`, the same scheme and key format as
the platform's output-passport / air-gapped-manifest signer
(`decoy-platform/api/passport/signing.py`, `api/crypto/signed_envelope.py`). No
hand-rolled crypto. The verify side ships in `decoy.distribution.signing`; this is the only
place a private key is ever read.

Key custody (config-secrets-and-supply-chain): the private key is sourced from the
environment, NEVER committed. ``DECOY_RELEASE_KEY_FILE`` points at a PEM/PKCS8 private
key (0600) held in the release secret store; ``DECOY_RELEASE_KEY_PEM`` may carry the
PEM inline for a CI secret. The public key is published in the repo
(`packaging_tools/release-key (public half shipped in the CLI)`) and on the site, and is what `install.sh` pins and
`decoy upgrade` trusts. Rotation: generate a new key, publish the new public key in a
signed release, and keep the old public key in a documented trust set for one
deprecation window so in-flight installers still verify prior releases.

Signatures are DETACHED and over the EXACT on-disk bytes of the file being signed, so
the identical signature verifies three ways: `openssl pkeyutl -verify -rawin` in the
shell installer, `decoy.distribution.signing.verify_detached` in `decoy upgrade`, and the
platform primitive on an auditor's host.

A second sidecar, ``<file>.sshsig``, carries the same key's signature in the SSHSIG format
(PROTOCOL.sshsig, OpenSSH 8.1+), made by the established ``ssh-keygen -Y sign`` and checked by
``ssh-keygen -Y verify``. It exists for hosts that ship ``ssh-keygen`` but an OpenSSL too old for
``pkeyutl -rawin`` (stock macOS). ``pubkeys``/``inject-keys``/``check-keys`` keep the two pinned
forms of the public key in ``install.sh`` as one key; ``sshsig`` writes the sidecar.
"""

from __future__ import annotations

import argparse
import base64
import getpass
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey

# Single source of truth for the public key: the one shipped in the CLI package
# (also what `decoy upgrade` pins). install.sh embeds a copy of the same key.
_PUBLIC_KEY_FILE = (
    Path(__file__).resolve().parents[1] / "src" / "decoy" / "distribution" / "release_key.pub.pem"
)


def load_private_key() -> Ed25519PrivateKey:
    """Load the release private key from the environment. Raises if neither source is
    set -- signing must never silently proceed without the real release key."""
    pem_inline = os.environ.get("DECOY_RELEASE_KEY_PEM")
    key_file = os.environ.get("DECOY_RELEASE_KEY_FILE")
    if pem_inline:
        data = pem_inline.encode("utf-8")
    elif key_file:
        data = Path(key_file).read_bytes()
    else:
        raise RuntimeError(
            "no release signing key: set DECOY_RELEASE_KEY_FILE or DECOY_RELEASE_KEY_PEM"
        )
    key = serialization.load_pem_private_key(data, password=None)
    if not isinstance(key, Ed25519PrivateKey):
        raise ValueError("release key is not an Ed25519 private key")
    return key


_PEM_PLACEHOLDER = "__DECOY_RELEASE_PUBLIC_KEY__"
_SSH_PLACEHOLDER = "__DECOY_RELEASE_SSH_PUBLIC_KEY__"
_SSHSIG_NAMESPACE = "decoy-release"
# The one name of the tool behind both SSHSIG calls; a test points it at a name that is not on PATH.
SSH_KEYGEN = "ssh-keygen"
_PEM_RE = re.compile(
    r"^PINNED_PUBKEY='-----BEGIN PUBLIC KEY-----\n(.*?)\n-----END PUBLIC KEY-----'", re.M | re.S
)
_SSH_RE = re.compile(r"^PINNED_SSH_PUBKEY='([^'\n]*)'", re.M)
# One fixed line per failure: key material or tool output must never reach a CI log.
_KEYS_BAD = "release keys in install.sh are not one valid key"


def public_key_pem(key: Ed25519PrivateKey) -> str:
    return (
        key.public_key()
        .public_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PublicFormat.SubjectPublicKeyInfo,
        )
        .decode("utf-8")
    )


def published_public_key_pem() -> str:
    """The committed public key the installer pins. Build tooling asserts the loaded
    private key matches this before signing, so a release can never be signed with a key
    the installer will not trust."""
    return _PUBLIC_KEY_FILE.read_text(encoding="utf-8")


def sign_bytes(data: bytes, key: Ed25519PrivateKey) -> str:
    """Return a base64 detached Ed25519 signature over exactly ``data``."""
    return base64.b64encode(key.sign(data)).decode("ascii")


def sign_file(path: str | Path, key: Ed25519PrivateKey) -> Path:
    """Write ``<path>.sig`` holding the base64 detached signature over the file's bytes.
    Returns the signature path."""
    path = Path(path)
    sig = sign_bytes(path.read_bytes(), key)
    sig_path = path.with_name(path.name + ".sig")
    sig_path.write_text(sig + "\n", encoding="utf-8")
    return sig_path


def _public_forms(pub: Ed25519PublicKey) -> tuple[str, str]:
    pem = pub.public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
    )
    ssh = pub.public_bytes(serialization.Encoding.OpenSSH, serialization.PublicFormat.OpenSSH)
    return "".join(pem.decode("ascii").splitlines()[1:-1]), ssh.decode("ascii").split()[1]


def pinned_forms(key: Ed25519PrivateKey) -> tuple[str, str]:
    """The two forms install.sh pins for one key: the PEM body line and the base64 ssh-ed25519 blob."""
    return _public_forms(key.public_key())


def check_keys(text: str) -> None:
    """Raise ValueError unless install.sh pins one valid Ed25519 key in both forms. Each pinned
    string must equal the form re-derived from the PEM key, character for character: a lenient
    base64 decoder would accept a stray character that ssh-keygen rejects. A placeholder is
    checked by name for the same reason."""
    # Exactly one assignment of each: the shell runs the last one, so a validated first
    # assignment would say nothing about the key the installer really uses.
    pems, sshs = _PEM_RE.findall(text), _SSH_RE.findall(text)
    if (
        len(pems) != 1
        or len(sshs) != 1
        or text.count("PINNED_PUBKEY=") != 1
        or text.count("PINNED_SSH_PUBKEY=") != 1
    ):
        raise ValueError(_KEYS_BAD)
    pem_body, ssh_body = pems[0], sshs[0]
    if _PEM_PLACEHOLDER in pem_body or _SSH_PLACEHOLDER in ssh_body:
        raise ValueError(_KEYS_BAD)
    try:
        key = serialization.load_pem_public_key(
            f"-----BEGIN PUBLIC KEY-----\n{pem_body}\n-----END PUBLIC KEY-----\n".encode()
        )
    except Exception:
        raise ValueError(_KEYS_BAD) from None
    if not isinstance(key, Ed25519PublicKey):
        raise ValueError(_KEYS_BAD)
    pem_form, ssh_form = _public_forms(key)
    if (pem_body, ssh_body) != (pem_form, ssh_form):
        raise ValueError(_KEYS_BAD)


def child_env(bin_dir: str | Path) -> dict[str, str]:
    """The whole environment of a release child process. Built from an allowlist, never from
    ``os.environ``, because one inherited variable (``PIP_PYTHON``, a config file) can change what pip does."""
    return {"LC_ALL": "C.UTF-8", "LANG": "C.UTF-8", "PATH": f"{bin_dir}:/usr/bin:/bin"}


def _ssh_keygen() -> str | None:
    """The tool found on the caller's PATH, so it is run by absolute path with a fixed PATH."""
    return shutil.which(SSH_KEYGEN)


def sshsig_file(path: str | Path, out: str | Path, key: Ed25519PrivateKey) -> None:
    """Write the SSHSIG over ``path`` to ``out`` via ``ssh-keygen -Y sign`` (stdin form, so it
    never writes ``<path>.sig``). The output is a 0600 temp file beside ``out`` and is renamed
    over it only after a clean exit, so a failed run leaves an existing ``out`` untouched."""
    out = Path(out)
    tool = _ssh_keygen()
    if tool is None:
        raise RuntimeError("ssh-keygen failed")
    keydir = Path(tempfile.mkdtemp(prefix="decoy-sshsig-"))
    tmpout: str | None = None
    try:
        keyfile = keydir / "key"
        fd = os.open(keyfile, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "wb") as fh:
            fh.write(
                key.private_bytes(
                    serialization.Encoding.PEM,
                    serialization.PrivateFormat.OpenSSH,
                    serialization.NoEncryption(),
                )
            )
        # Open the input first so a missing file cannot leak the temp file's descriptor.
        with open(path, "rb") as fin:
            fd, tmpout = tempfile.mkstemp(dir=out.parent, prefix=out.name + ".", suffix=".tmp")
            with os.fdopen(fd, "wb") as fout:
                r = subprocess.run(
                    [tool, "-Y", "sign", "-f", str(keyfile), "-n", _SSHSIG_NAMESPACE],
                    stdin=fin,
                    stdout=fout,
                    stderr=subprocess.DEVNULL,
                    check=False,
                    # The caller's environment holds the release key in the sign job.
                    env=child_env("/usr/bin"),
                )
        if r.returncode != 0:
            raise RuntimeError("ssh-keygen failed")
        # mkstemp makes 0600; a sidecar is a public download like its .sig, so publish it 0644.
        os.chmod(tmpout, 0o644)
        os.replace(tmpout, out)
        tmpout = None
    finally:
        shutil.rmtree(keydir, ignore_errors=True)
        if tmpout:
            Path(tmpout).unlink(missing_ok=True)


def sign_pair(path: str | Path, key: Ed25519PrivateKey, *, raw: bool = True) -> None:
    """The `.sig` and `.sshsig` of one file, beside it. ``raw`` false keeps the `.sig` that is
    already there (a bundle's) and adds the `.sshsig` only."""
    path = Path(path)
    if raw:
        sign_file(path, key)
    sshsig_file(path, path.with_name(path.name + ".sshsig"), key)


def write_sidecars(path: str | Path, key: Ed25519PrivateKey) -> None:
    """The `.sig`, `.sshsig` and `.sha256` of one served file, beside it. A release set and the
    update channel take their sidecars from here."""
    from decoy.distribution import manifest

    path = Path(path)
    sign_pair(path, key)
    digest = manifest.sha256_file(path)
    write_atomic(path.with_name(path.name + ".sha256"), manifest.checksum_line(digest, path.name))


def allowed_signers_line(public_pem: str) -> str:
    """The one ``allowed_signers`` line for ``public_pem``, UTF-8 with a final LF. The committed
    signer file and `sshsig_verify` both use it, so the two cannot describe different keys."""
    from decoy.distribution import signing
    from decoy.distribution.release_identity import SIGNING_PRINCIPAL

    signing.require_canonical_pem(public_pem)
    blob = _public_forms(Ed25519PublicKey.from_public_bytes(signing.raw_public_bytes(public_pem)))[
        1
    ]
    return f'{SIGNING_PRINCIPAL} namespaces="{_SSHSIG_NAMESPACE}" ssh-ed25519 {blob}\n'


_PLACEHOLDER_PEM = f"-----BEGIN PUBLIC KEY-----\n{_PEM_PLACEHOLDER}\n-----END PUBLIC KEY-----\n"


# The checkout this script file is in, from its own location and nothing imported. The pair paths
# come from here so a `decoy` or `packaging_tools` that another checkout supplies cannot move them.
_CHECKOUT_ROOT = Path(__file__).resolve().parent.parent
_PAIR_DIR = _CHECKOUT_ROOT / "src" / "decoy" / "distribution"
_SIGNERS_NAME = "release_key.allowed_signers"


def pair_paths() -> tuple[Path, Path]:
    """(main PEM, signer file) of the checkout this script file is in. The one choke point before
    any read or write of the pair. The paths come from `__file__`, and the imported `decoy` and its
    `release_key` must resolve under that same checkout, else this raises: a `decoy` that another
    checkout puts first on `PYTHONPATH` cannot make this command check or write that tree."""
    import decoy
    from decoy.distribution import release_key

    package = _CHECKOUT_ROOT / "src" / "decoy"
    for module in (decoy, release_key):
        if not Path(module.__file__ or "").resolve().is_relative_to(package):
            raise ValueError("decoy is imported from another checkout")
    return _PAIR_DIR / "release_key.pub.pem", _PAIR_DIR / _SIGNERS_NAME


def expected_signers_text() -> str:
    """What the committed signer file must hold for the committed main PEM: the SSH marker and LF
    for the exact placeholder PEM bytes, else the line for that key. The PEM is read as bytes, so
    a CRLF placeholder is not the placeholder. Raises on a missing or malformed PEM."""
    raw = pair_paths()[0].read_bytes()
    if raw == _PLACEHOLDER_PEM.encode("ascii"):
        return _SSH_PLACEHOLDER + "\n"
    return allowed_signers_line(raw.decode("utf-8"))


def sshsig_verify(path: str | Path, sig_path: str | Path, public_pem: str) -> bool:
    """True when ``sig_path`` is an SSHSIG over the bytes of ``path`` made by the key
    ``public_pem``. A tool that is missing, cannot start or exits non-zero is False, so a checking
    host without ``ssh-keygen`` refuses and never accepts."""
    from decoy.distribution.release_identity import SIGNING_PRINCIPAL

    tool = _ssh_keygen()
    if tool is None:
        return False
    try:
        with tempfile.TemporaryDirectory(prefix="decoy-sshsig-") as tmp:
            allowed = Path(tmp) / "allowed_signers"
            allowed.write_text(allowed_signers_line(public_pem), encoding="utf-8")
            argv = [tool, "-Y", "verify", "-f", str(allowed), "-I", SIGNING_PRINCIPAL]
            argv += ["-n", _SSHSIG_NAMESPACE, "-s", str(sig_path)]
            with open(path, "rb") as fin:
                run = subprocess.run(
                    argv, stdin=fin, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                    env=child_env("/usr/bin"), check=False,
                )  # fmt: skip
    except (OSError, ValueError):
        return False
    return run.returncode == 0


def write_atomic(out: str | Path, data: bytes) -> None:
    """Write ``out``, mode 0644, through a temp file in its directory: a write that fails leaves
    ``out`` as it was and nothing beside it. The one writer of a public build-host file."""
    out = Path(out)
    fd, tmp = tempfile.mkstemp(dir=out.parent, prefix=out.name + ".", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
        os.chmod(tmp, 0o644)
        os.replace(tmp, out)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def _key_file(path: str) -> Ed25519PrivateKey:
    key = serialization.load_pem_private_key(Path(path).read_bytes(), password=None)
    if not isinstance(key, Ed25519PrivateKey):
        raise ValueError("not an Ed25519 key")
    return key


def _cmd_pubkeys(args: argparse.Namespace) -> int:
    pem, ssh = pinned_forms(_key_file(args.key))
    sys.stdout.write(json.dumps({"pem": pem, "ssh": ssh}) + "\n")
    return 0


# The committed installer template, with both key placeholders still in it.
INSTALLER_TEMPLATE = Path(__file__).resolve().parent / "install" / "install.sh"


def render_installer(template: str, public_pem: str) -> str:
    """``template`` with both placeholders replaced by the two pinned forms of ``public_pem``,
    then `check_keys`. No private key is needed, so a checking host can render the installer."""
    # Exactly one of each: replacing a second copy (a literal in a case pattern, say) would make
    # the released installer read its own real key as a placeholder.
    if template.count(_PEM_PLACEHOLDER) != 1 or template.count(_SSH_PLACEHOLDER) != 1:
        raise ValueError("placeholder missing or repeated")
    public = serialization.load_pem_public_key(public_pem.encode("ascii"))
    if not isinstance(public, Ed25519PublicKey):
        raise ValueError("not an Ed25519 key")
    pem, ssh = _public_forms(public)
    text = template.replace(_PEM_PLACEHOLDER, pem).replace(_SSH_PLACEHOLDER, ssh)
    check_keys(text)
    return text


def _cmd_inject_keys(args: argparse.Namespace) -> int:
    template = Path(args.infile).read_text(encoding="utf-8")
    installer = render_installer(template, public_key_pem(_key_file(args.key)))
    write_atomic(args.out, installer.encode("utf-8"))
    return 0


def _cmd_write_allowed_signers(args: argparse.Namespace) -> int:
    """Public-key-only: derive the signer file from the committed PEM beside it. No key arguments
    and no environment override. The text is computed before anything is replaced."""
    text = expected_signers_text()
    write_atomic(pair_paths()[1], text.encode("utf-8"))
    return 0


_PEM_BLOCK = re.compile(r"-----BEGIN PUBLIC KEY-----[^-]*-----END PUBLIC KEY-----")
_INSTALLER_PIN_OTHER = "check-keys: the installer pins another key than release_key.pub.pem"
_SIGNERS_OTHER = "check-keys: release_key.allowed_signers does not match release_key.pub.pem"


def pem_body(pem: str) -> str:
    return "".join(pem.replace("-----BEGIN PUBLIC KEY-----", "")
                   .replace("-----END PUBLIC KEY-----", "").split())  # fmt: skip


def installer_pin_matches(text: str, public_pem: str) -> bool:
    """True when every public key block in the installer text is ``public_pem``, and there is at
    least one. The one comparison behind `check-keys` and the smoke step."""
    pinned = {pem_body(block) for block in _PEM_BLOCK.findall(text)}
    return pinned == {pem_body(public_pem)}


def _cmd_check_keys(args: argparse.Namespace) -> int:
    """The shell-format checks of ``check_keys``, then, only when the committed main pin is a real
    key, the installer against that pin and `key_rotation.check_release_pins` on the committed
    pins and statement. These live here, not in ``check_keys``, because `inject-keys` calls that
    function with a throwaway key in a dev checkout."""
    from decoy.distribution import key_rotation, release_key

    text = Path(args.installer).read_text(encoding="utf-8")
    check_keys(text)
    # Before the placeholder return: a placeholder PEM beside a real signer file is also a mismatch.
    try:
        if pair_paths()[1].read_bytes() != expected_signers_text().encode("utf-8"):
            raise ValueError("pair differs")
    except (OSError, ValueError):
        sys.stderr.write(_SIGNERS_OTHER + "\n")
        return 1
    try:
        main_pem = release_key.committed_main_pem()
    except release_key.NoPinnedKeyError:
        sys.stdout.write("release keys ok\n")
        return 0
    if not installer_pin_matches(text, main_pem):
        sys.stderr.write(_INSTALLER_PIN_OTHER + "\n")
        return 1
    try:
        backup_text = release_key.committed_backup_pem()
    except release_key.NoPinnedKeyError:
        backup_text = release_key.BACKUP_PLACEHOLDER_MARKER
    statement = key_rotation.committed_statement_bytes()
    problems = key_rotation.check_release_pins(main_pem, backup_text, statement)
    if problems:
        sys.stderr.write("\n".join(f"check-keys: {line}" for line in problems) + "\n")
        return 1
    sys.stdout.write("release keys ok\n")
    return 0


def _cmd_sshsig(args: argparse.Namespace) -> int:
    sshsig_file(args.infile, args.out, load_private_key())
    return 0


def _new_passphrase() -> bytes | None:
    """Ask twice, without echo. None (nothing written) on a mismatch or an empty passphrase."""
    first = getpass.getpass("passphrase for the new key: ")
    if not first or first != getpass.getpass("repeat the passphrase: "):
        return None
    return first.encode("utf-8")


def _cmd_keygen(args: argparse.Namespace) -> int:
    """Dev/bootstrap helper: generate a release keypair. Writes the private key 0600 and
    prints the public key (to commit as release-key.pub.pem). The main key is made on the release
    workstation, into the ceremony directory outside any checkout; it stays unencrypted until the
    rotation ceremony ends and is then deleted. ``--encrypt`` asks for a passphrase and writes
    encrypted PKCS8, for the offline backup key, which is made offline."""
    key = Ed25519PrivateKey.generate()
    protection: serialization.KeySerializationEncryption = serialization.NoEncryption()
    if args.encrypt:
        passphrase = _new_passphrase()
        if passphrase is None:
            sys.stderr.write("keygen: passphrases differ or are empty; no key written\n")
            return 2
        protection = serialization.BestAvailableEncryption(passphrase)
    priv_pem = key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=protection,
    )
    out = Path(args.out)
    fd = os.open(str(out), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "wb") as fh:
        fh.write(priv_pem)
    pub = public_key_pem(key)
    if args.pub:
        Path(args.pub).write_text(pub, encoding="utf-8")
    sys.stderr.write(f"wrote private key (0600) to {out}\n")
    sys.stdout.write(pub)
    return 0


_BACKUP_BAD = "backup-check: failed; the key file does not match the committed backup key"
_BACKUP_UNPINNED = "backup-check: no backup key is committed yet; commit the public half first"


def _load_backup_key(path: str) -> Ed25519PrivateKey:
    """The one loader of the offline backup key, for `backup-check` and `rotation`: the file must
    be encrypted PKCS8, decrypt with a `getpass` passphrase, be Ed25519 and match the committed
    backup pin. It never reads DECOY_RELEASE_KEY_PEM or DECOY_RELEASE_KEY_FILE. Raises
    ``NoPinnedKeyError`` when no backup key is committed, ValueError on any other failure; no
    message carries key text."""
    from decoy.distribution import release_key, signing

    pinned = signing.fingerprint(release_key.committed_backup_pem())
    data = Path(path).read_bytes()
    if not data.lstrip().startswith(b"-----BEGIN ENCRYPTED PRIVATE KEY-----"):
        raise ValueError("not encrypted")
    key = serialization.load_pem_private_key(
        data, password=getpass.getpass("backup key passphrase: ").encode("utf-8")
    )
    if not isinstance(key, Ed25519PrivateKey):
        raise ValueError("not Ed25519")
    if signing.fingerprint(public_key_pem(key)) != pinned:
        raise ValueError("pin mismatch")
    return key


def _cmd_backup_check(args: argparse.Namespace) -> int:
    """Restore test for the offline backup key: decrypt the file and confirm its public half is
    the committed backup pin. Prints the fingerprint only. One fixed line and exit 1 on any
    failure; the passphrase, the path and key bytes never reach output."""
    from decoy.distribution import release_key, signing

    try:
        key = _load_backup_key(args.backup_key_file)
    except release_key.NoPinnedKeyError:
        sys.stderr.write(_BACKUP_UNPINNED + "\n")
        return 1
    except Exception:
        sys.stderr.write(_BACKUP_BAD + "\n")
        return 1
    sys.stdout.write(signing.fingerprint(public_key_pem(key)) + "\n")
    return 0


def _now_utc() -> str:
    from datetime import datetime, timezone

    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _read_pem(path: str) -> str | None:
    try:
        return Path(path).read_text(encoding="utf-8")
    except (OSError, ValueError):
        # ValueError includes UnicodeDecodeError, whose message would quote an input byte.
        return None


def _read_public_pem(path: str) -> str | None:
    """The canonical public PEM in a file, or None when the file is unreadable, holds a private
    key block or is not one Ed25519 public key. Only this form is ever written to a statement."""
    from decoy.distribution import signing

    text = _read_pem(path)
    try:
        return None if text is None else signing.canonical_public_pem(text)
    except ValueError:
        return None


def _rotation_refusal(lines: list[str]) -> int:
    sys.stderr.write("\n".join(lines) + "\n")
    return 1


def _cmd_rotation(args: argparse.Namespace) -> int:
    """Sign the statement that moves the main key. Reads the pins and the committed statement of
    the installed package, builds the payload with `key_rotation.next_statement`, signs it with the
    backup key file and writes `key_rotation.json`. A refusal writes nothing."""
    from decoy.distribution import key_rotation, release_key, signing

    try:
        outgoing = release_key.committed_main_pem()
    except release_key.NoPinnedKeyError:
        return _rotation_refusal([key_rotation.ROTATION_PLACEHOLDER])
    try:
        backup_pem = release_key.committed_backup_pem()
        checked_with = (
            _read_pem(args.previous_backup_pub) if args.previous_backup_pub else backup_pem
        )
        if checked_with is None:
            raise ValueError("unreadable")
    except Exception:
        return _rotation_refusal([_ROTATION_BAD_FILE])
    try:
        previous = key_rotation.committed_previous(checked_with)
    except (key_rotation.TrustRefusal, ValueError):
        return _rotation_refusal([key_rotation.ROTATION_NOT_BACKUP_SIGNED])
    new_main = _read_public_pem(args.new_main_pub)
    if new_main is None:
        return _rotation_refusal([key_rotation.ROTATION_INVALID])
    revoke_pems = [_read_public_pem(p) for p in args.revoke_pub]
    if any(pem is None for pem in revoke_pems):
        return _rotation_refusal([key_rotation.ROTATION_BAD_REVOKE])
    payload = key_rotation.next_statement(
        previous, outgoing, new_main, args.epoch, [p for p in revoke_pems if p], _now_utc()
    )
    if isinstance(payload, list):
        return _rotation_refusal(payload)
    try:
        key = _load_backup_key(args.backup_key_file)
    except Exception:
        return _rotation_refusal([_ROTATION_BAD_FILE])
    envelope = {
        "alg": signing.SIGNATURE_ALG,
        "payload": payload,
        "signature": sign_bytes(signing.canonical_bytes(payload), key),
        "public_key": public_key_pem(key),
    }
    try:
        key_rotation.validate_statement(envelope, backup_pem=backup_pem)
    except (key_rotation.TrustRefusal, ValueError):
        return _rotation_refusal([key_rotation.ROTATION_INVALID])
    wire = signing.canonical_bytes(envelope)
    # The release check of the state after the commit: new main pin, committed backup pin, this
    # statement. A statement it would refuse (a revoked backup key, say) is never written.
    if key_rotation.check_release_pins(new_main, backup_pem, wire):
        return _rotation_refusal([key_rotation.ROTATION_INVALID])
    write_atomic(key_rotation.statement_path(), wire)
    sys.stdout.write(f"rotation: wrote the statement for epoch {args.epoch}\n")
    return 0


_ROTATION_BAD_FILE = "rotation: failed; the key file does not match the committed backup key"


def _cmd_sign(args: argparse.Namespace) -> int:
    key = load_private_key()
    if args.assert_published:
        from decoy.distribution.signing import raw_public_bytes

        if raw_public_bytes(public_key_pem(key)) != raw_public_bytes(published_public_key_pem()):
            sys.stderr.write("refusing to sign: loaded key != committed release-key.pub.pem\n")
            return 2
    for f in args.files:
        sig_path = sign_file(f, key)
        sys.stderr.write(f"signed {f} -> {sig_path}\n")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="sign_release")
    sub = ap.add_subparsers(dest="cmd", required=True)
    kg = sub.add_parser("keygen", help="generate a release keypair")
    kg.add_argument("--out", required=True, help="private key output path (written 0600)")
    kg.add_argument("--pub", help="also write the public key PEM here")
    kg.add_argument(
        "--encrypt",
        action="store_true",
        help="protect the private key with a passphrase (asked twice)",
    )
    kg.set_defaults(func=_cmd_keygen)
    sg = sub.add_parser("sign", help="detached-sign one or more files")
    sg.add_argument("files", nargs="+")
    sg.add_argument(
        "--assert-published",
        action="store_true",
        help="refuse unless the loaded key matches the committed public key",
    )
    sg.set_defaults(func=_cmd_sign)
    for name, func, helptext in (
        ("pubkeys", _cmd_pubkeys, "print both public forms of a key as JSON"),
        ("inject-keys", _cmd_inject_keys, "fill both key placeholders in install.sh"),
    ):
        p = sub.add_parser(name, help=helptext)
        p.add_argument("--key", required=True, help="private key PEM")
        if name == "inject-keys":
            p.add_argument("--in", dest="infile", required=True)
            p.add_argument("--out", required=True)
        p.set_defaults(func=func)
    ck = sub.add_parser("check-keys", help="fail unless install.sh pins one key in both forms")
    ck.add_argument("installer")
    ck.set_defaults(func=_cmd_check_keys)
    ws = sub.add_parser(
        "write-allowed-signers", help="write release_key.allowed_signers from the committed PEM"
    )
    ws.set_defaults(func=_cmd_write_allowed_signers)
    ss = sub.add_parser("sshsig", help="write an SSHSIG sidecar (key from the sign env vars)")
    ss.add_argument("--in", dest="infile", required=True)
    ss.add_argument("--out", required=True)
    ss.set_defaults(func=_cmd_sshsig)
    bc = sub.add_parser(
        "backup-check", help="confirm an encrypted backup key file matches the committed pin"
    )
    bc.add_argument("--backup-key-file", required=True, help="encrypted PKCS8 backup private key")
    bc.set_defaults(func=_cmd_backup_check)
    ro = sub.add_parser("rotation", help="sign the statement that moves the main release key")
    ro.add_argument("--backup-key-file", required=True, help="encrypted PKCS8 backup private key")
    ro.add_argument("--new-main-pub", required=True, help="public PEM of the new main key")
    ro.add_argument("--epoch", required=True, type=int, help="one above the committed epoch")
    ro.add_argument(
        "--revoke-pub", required=True, action="append", help="public PEM to revoke (repeatable)"
    )
    ro.add_argument(
        "--previous-backup-pub",
        help="recovery release only: key that signed the committed statement",
    )
    ro.set_defaults(func=_cmd_rotation)
    args = ap.parse_args(argv)
    if args.cmd in {
        "pubkeys",
        "inject-keys",
        "check-keys",
        "sshsig",
        "rotation",
        "write-allowed-signers",
    }:
        try:
            return args.func(args)
        except Exception:
            sys.stderr.write(
                f"{args.cmd}: failed\n" if args.cmd != "check-keys" else _KEYS_BAD + "\n"
            )
            return 1
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
