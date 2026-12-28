"""The one fixed-secret `decoy demo` run and the digest of its masked CSV.

`decoy demo` makes a random mask secret per folder and keeps one that is already there, and its
keyed faker columns draw from that secret. A byte pin on `customers_masked.csv` therefore needs the
folder seeded with a fixed secret first. Every test that pins those bytes goes through here, so a
faker change moves one digest.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

from typer.testing import CliRunner

from decoy.__main__ import app
from tests.keyed_secret import TEST_MASK_SECRET

# Engine 0.28.24: the output of every keyed strategy except `hash` changed once. Regenerate from
# `run_pinned_demo` when the demo data or the faker streams change on purpose.
DEMO_MASKED_SHA256 = "91e23abcf8f34b5f511436511aaaff937b250e5f56e2312e476b687a941925ad"


def run_pinned_demo(runner: CliRunner, folder: Path) -> tuple[object, str]:
    """Seed `folder` with the fixed secret, run `decoy demo` there, return (result, masked sha256)."""
    folder.mkdir(parents=True, exist_ok=True)
    secret = folder / "demo.secret"
    secret.write_text(TEST_MASK_SECRET, encoding="ascii")
    secret.chmod(0o600)
    result = runner.invoke(app, ["demo", "--dir", str(folder)])
    masked = folder / "customers_masked.csv"
    digest = hashlib.sha256(masked.read_bytes()).hexdigest() if masked.exists() else ""
    return result, digest
