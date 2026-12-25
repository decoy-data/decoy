"""Signed channel documents, a fake network reader and a rotation-digest pin for the channel tests.

Every key is a throwaway made by the `release_pins` fixture. Nothing here opens a connection.
"""

from __future__ import annotations

import datetime as dt
import hashlib
from collections.abc import Mapping
from pathlib import Path

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from packaging_tools import channel_document, sign_release

from decoy.distribution import manifest as manifest_mod
from decoy.distribution import version_document as vd

URL = "https://trydecoy.com/cli/version.json"
NOW = dt.datetime.now(tz=dt.timezone.utc).replace(microsecond=0)
ARTIFACTS = {
    "linux-x86_64": {"url": "https://a.test/b", "sha256": "0" * 64, "sig": "https://a.test/s"}
}


def document(
    *,
    latest: str = "1.0.0",
    min_supported: str = "0.1.0",
    serial: int = 100,
    yanked: tuple[str, ...] = (),
    message: str = "",
    age_days: int = 0,
    artifacts: dict | None = None,
) -> bytes:
    generated = (NOW - dt.timedelta(days=age_days)).strftime(vd.TIME_FORMAT)
    return vd.canonical_document_bytes(
        vd.build_document(
            latest=latest,
            min_supported=min_supported,
            artifacts=ARTIFACTS if artifacts is None else artifacts,
            serial=serial,
            yanked=list(yanked),
            message=message,
            generated=generated,
        )
    )


def signature(data: bytes, key: Ed25519PrivateKey) -> bytes:
    return (sign_release.sign_bytes(data, key) + "\n").encode("ascii")


class FakeGet:
    """The network reader, as a table of URL to bytes, None (a 404) or an exception to raise."""

    def __init__(self, table: Mapping[str, object]) -> None:
        self.table = dict(table)
        self.calls: list[tuple[str, frozenset[str], int]] = []

    def __call__(self, url: str, *, hosts, limit: int, token: str | None = None) -> bytes | None:
        assert token is None
        self.calls.append((url, frozenset(hosts), limit))
        found = self.table.get(url)
        if isinstance(found, BaseException):
            raise found
        return found  # type: ignore[return-value]


def site(data: bytes, key: Ed25519PrivateKey) -> FakeGet:
    return FakeGet({URL: data, URL + ".sig": signature(data, key)})


def pin_rotation_prior(monkeypatch, tmp_path: Path, data: bytes | None) -> None:
    """Commit ``data``'s digest as `rotation_prior_sha256` in a copy of the release inputs."""
    lines = ['first_release = "1.0.0"']
    if data is not None:
        lines.append(f'rotation_prior_sha256 = "{hashlib.sha256(data).hexdigest()}"')
    path = tmp_path / "release_inputs.toml"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    monkeypatch.setattr(channel_document, "RELEASE_INPUTS", path)


def write_channel(directory: Path, data: bytes, key: Ed25519PrivateKey) -> Path:
    """`version.json` and its three sidecars, signed with ``key``."""
    directory.mkdir(exist_ok=True)
    path = directory / "version.json"
    path.write_bytes(data)
    sign_release.sign_file(path, key)
    sign_release.sshsig_file(path, directory / "version.json.sshsig", key)
    digest = hashlib.sha256(data).hexdigest()
    (directory / "version.json.sha256").write_bytes(
        manifest_mod.checksum_line(digest, "version.json")
    )
    return directory


def refusal(exc: BaseException, code: str) -> None:
    """The refusal is exactly ``code`` with no exception chain that could carry a value."""
    assert str(exc) == code
    assert exc.__cause__ is None and exc.__context__ is None
