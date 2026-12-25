"""AT-C1: the four channel files are checked together, and the checked bytes are what is returned."""

from __future__ import annotations

from pathlib import Path

import pytest
from packaging_tools import channel_document
from tests.unit.release.pipeline._channel_fixture import (
    ARTIFACTS,
    document,
    refusal,
    write_channel,
)

NAMES = ("version.json", "version.json.sig", "version.json.sshsig", "version.json.sha256")


def _bytes_of(directory: Path) -> dict[str, bytes]:
    return {name: (directory / name).read_bytes() for name in NAMES}


def test_the_sealed_files_pass_and_their_bytes_are_returned(release_pins, tmp_path) -> None:
    sealed = document()
    directory = write_channel(tmp_path / "c", sealed, release_pins.k1)
    checked = channel_document.check_channel_files(directory, sealed=sealed)
    assert dict(checked.files) == _bytes_of(directory)


def test_a_later_serial_with_the_same_artifacts_passes(release_pins, tmp_path) -> None:
    sealed = document(serial=100)
    later = document(serial=101, message="renewed", yanked=("0.9.0",))
    directory = write_channel(tmp_path / "c", later, release_pins.k1)
    checked = channel_document.check_channel_files(directory, sealed=sealed)
    assert checked.files["version.json"] == later


@pytest.mark.parametrize(
    "served",
    [
        {"serial": 101, "artifacts": {**ARTIFACTS, "macos-arm64": ARTIFACTS["linux-x86_64"]}},
        {"serial": 101, "min_supported": "0.2.0"},
        {"serial": 101, "latest": "1.0.1"},
        {"serial": 100, "message": "other bytes"},
        {"serial": 99},
        {"serial": 101, "yanked": ("1.0.0",)},
        {"serial": 101, "age_days": 31},
    ],
    ids=["artifacts", "floor", "version", "equal-serial", "lower-serial", "yanked", "expired"],
)
def test_a_document_that_differs_from_the_sealed_one_is_refused(
    release_pins, tmp_path, served: dict
) -> None:
    sealed = document(serial=100)
    directory = write_channel(tmp_path / "c", document(**served), release_pins.k1)
    with pytest.raises(ValueError) as caught:
        channel_document.check_channel_files(directory, sealed=sealed)
    refusal(caught.value, "channel_document_mismatch")


@pytest.mark.parametrize(
    "cell",
    ["other-key", "bad-sig", "bad-sshsig", "other-sshsig", "bad-sha256", "no-sshsig", "symlink"],
)
def test_a_damaged_sidecar_is_refused(release_pins, tmp_path, cell: str) -> None:
    sealed = document()
    directory = write_channel(
        tmp_path / "c", sealed, release_pins.k2 if cell == "other-key" else release_pins.k1
    )
    if cell == "bad-sig":
        (directory / "version.json.sig").write_bytes(b"AAAA\n")
    elif cell == "bad-sshsig":
        (directory / "version.json.sshsig").write_bytes(b"-----BEGIN SSH SIGNATURE-----\n")
    elif cell == "other-sshsig":
        other = write_channel(tmp_path / "o", sealed, release_pins.k2)
        (directory / "version.json.sshsig").write_bytes(
            (other / "version.json.sshsig").read_bytes()
        )
    elif cell == "bad-sha256":
        (directory / "version.json.sha256").write_bytes(b"0" * 64 + b"  version.json\n")
    elif cell == "no-sshsig":
        (directory / "version.json.sshsig").unlink()
    elif cell == "symlink":
        real = tmp_path / "real.json"
        (directory / "version.json").rename(real)
        (directory / "version.json").symlink_to(real)
    with pytest.raises(ValueError) as caught:
        channel_document.check_channel_files(directory, sealed=sealed)
    refusal(caught.value, "channel_document_mismatch")
