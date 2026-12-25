"""The one place the release signing key is loaded (build host only).

`release_key()` is the only caller of `sign_release.load_private_key` under `scripts/release/`.
It checks the release identity and the committed pin before the key is read, and the loaded key
against that pin after. A refusal is one code and no key text: the loader's own message is
dropped, because it can name the key file.
"""

from __future__ import annotations

from pathlib import Path

import _rel_inputs  # noqa: F401  (puts the repo root on sys.path)
from cryptography.exceptions import UnsupportedAlgorithm
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from packaging_tools import candidate, sign_release
from packaging_tools.verified_install import StepFailed

from decoy.distribution import release_identity, signing
from decoy.distribution import release_key as pin

_REPO_ROOT = Path(__file__).resolve().parents[2]


def committed_pin() -> str:
    """The committed main pin, from the `decoy` of the checkout this script is in. A placeholder
    or another checkout's package is refused. The one pin check of the release scripts."""
    # The pin must come from the checkout this script is in, however the imports resolved.
    if not candidate.own_package(_REPO_ROOT):
        raise StepFailed("candidate_rotation_mismatch")
    placeholder = False
    try:
        return pin.committed_main_pem()
    except pin.NoPinnedKeyError:
        placeholder = True
    except (OSError, ValueError):
        pass
    # Raised outside the `except` block, so the refusal keeps no cause or context.
    if placeholder:
        raise StepFailed("preflight_placeholder_key")
    raise StepFailed("sign_key_mismatch")


def release_key() -> Ed25519PrivateKey:
    """The release private key, after its public half is shown to be the committed main pin."""
    try:
        release_identity.validate()
    except release_identity.ReleaseIdentityError:
        raise StepFailed("release_identity_mismatch") from None
    pinned = committed_pin()
    try:
        pinned_raw = signing.raw_public_bytes(pinned)  # the pin parses before any private read
    except (ValueError, UnsupportedAlgorithm):
        raise StepFailed("sign_key_mismatch") from None
    try:
        key = sign_release.load_private_key()
        same = key.public_key().public_bytes_raw() == pinned_raw
    except (RuntimeError, ValueError, TypeError, OSError, UnsupportedAlgorithm):
        raise StepFailed("sign_key_mismatch") from None
    if not same:
        raise StepFailed("sign_key_mismatch")
    return key
