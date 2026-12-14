"""The release-key pin pair that tests write, and the placeholder pair the product ships.

A test that needs a pinned key of a chosen kind (placeholder, or a generated real one) writes
the pair into its own directory and points `release_key._KEY_FILE` at it with its own
monkeypatch. It never reads the pair committed under `src/decoy/distribution/`, so a release
that commits the real key does not change what the test checks. Test-only: no fixture and no
environment behavior here.
"""

from __future__ import annotations

from pathlib import Path

from decoy.distribution import release_key

PLACEHOLDER_PEM = (
    b"-----BEGIN PUBLIC KEY-----\n__DECOY_RELEASE_PUBLIC_KEY__\n-----END PUBLIC KEY-----\n"
)
PLACEHOLDER_SIGNER = b"__DECOY_RELEASE_SSH_PUBLIC_KEY__\n"
MAIN_PEM_NAME = "release_key.pub.pem"
SIGNERS_NAME = release_key.SIGNERS_FILE_NAME


def write_pins(
    directory: Path, main_pem: bytes | str, signer_text: bytes | str
) -> tuple[Path, Path]:
    """Write the supplied pair under the two shipped file names in `directory` and return
    (pem path, signer path). The caller redirects `release_key._KEY_FILE` to the first."""
    directory.mkdir(parents=True, exist_ok=True)
    pem, signers = directory / MAIN_PEM_NAME, directory / SIGNERS_NAME
    for path, content in ((pem, main_pem), (signers, signer_text)):
        path.write_bytes(content.encode("utf-8") if isinstance(content, str) else content)
    return pem, signers
