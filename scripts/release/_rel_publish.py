"""Publish one approved release set, and read it back from its public URLs (build host only).

The expected bytes come from the `Inventory` the caller loaded by its approved digest; nothing
here makes an expected value of its own. All files are checked on disk before the host is called,
uploaded to the draft, then read back from the host, and only then is the release sealed. The
public URLs are read after the seal, so no cache can hold an early 404.

A second run completes a draft that a first run left partial, and only checks the public files of
a release that is already sealed with the exact set. Nothing is overwritten or deleted.
"""

from __future__ import annotations

import hashlib
from collections.abc import Callable
from pathlib import Path

import _rel_host
from packaging_tools import release_inventory, release_net
from packaging_tools.verified_install import StepFailed

Get = Callable[..., "bytes | None"]
Sleep = Callable[[float], None]

PUBLIC_RETRIES = 6
RETRY_SECONDS = 20.0


def publish_set(
    host: _rel_host.HostAdapter,
    *,
    directory: Path,
    inventory: release_inventory.Inventory,
    version: str,
    before_write: Callable[[], None],
    get: Get,
    sleep: Sleep,
) -> None:
    """Put the set in `directory` on the host as release `v<version>`, seal it and check it.
    ``before_write`` raises when the approval no longer holds. It is asked before the first write
    and again just before the seal, because the uploads and the read-back are slow. A release that
    is already sealed gets no write, so it is not asked."""
    _require_version(inventory, version)
    release_inventory.check_files(directory, inventory)
    _require_readable_sizes(directory, inventory)
    missing = _rel_host.missing_names(host.list(version), inventory.files)
    if not host.sealed(version):
        before_write()
        _complete_draft(host, directory, inventory, missing)
        before_write()
        host.seal(version)
    elif missing:
        _rel_host.refuse_conflict()
    check_public(inventory, version=version, get=get, sleep=sleep)


def check_public(
    inventory: release_inventory.Inventory, *, version: str, get: Get, sleep: Sleep
) -> None:
    """Every file of the inventory is served at its public URL with the approved bytes. A 404 or
    a failed read is tried again; other bytes are refused at once."""
    _require_version(inventory, version)
    for name, digest in sorted(inventory.files.items()):
        _require_bytes(_public_bytes(version, name, get, sleep), digest)


def _require_version(inventory: release_inventory.Inventory, version: str) -> None:
    """A correctly signed inventory of another release is not the one that was asked for."""
    if inventory.version != version:
        raise StepFailed("publish_digest_mismatch")


def _require_readable_sizes(directory: Path, inventory: release_inventory.Inventory) -> None:
    """A release sealed with a file the public read cannot take could never pass its check."""
    if any((Path(directory) / n).stat().st_size > release_net.ASSET_LIMIT for n in inventory.files):
        raise StepFailed("publish_asset_oversize")


def _require_bytes(data: bytes, digest: str) -> None:
    if hashlib.sha256(data).hexdigest() != digest:
        raise StepFailed("publish_digest_mismatch")


def _complete_draft(
    host: _rel_host.HostAdapter,
    directory: Path,
    inventory: release_inventory.Inventory,
    missing: list[str],
) -> None:
    """Upload the missing names, then require that the host holds the whole set and serves every
    file of it with the approved bytes. The read-back is slow, so the draft is listed again as the
    last act before the caller seals it."""
    version = inventory.version
    for name in missing:
        host.put_new(version, name, Path(directory) / name)
    _require_whole_draft(host, inventory)
    for name, digest in sorted(inventory.files.items()):
        _require_bytes(host.read_origin(version, name), digest)
    _require_whole_draft(host, inventory)


def _require_whole_draft(
    host: _rel_host.HostAdapter, inventory: release_inventory.Inventory
) -> None:
    if _rel_host.missing_names(host.list(inventory.version), inventory.files):
        raise StepFailed("publish_asset_unavailable")


def _public_bytes(version: str, name: str, get: Get, sleep: Sleep) -> bytes:
    for attempt in range(PUBLIC_RETRIES + 1):
        if attempt:
            sleep(RETRY_SECONDS)
        try:
            data = release_net.public_asset(version, name, read=get)
        except StepFailed:
            continue
        if data is not None:
            return data
    raise StepFailed("publish_asset_unavailable")
