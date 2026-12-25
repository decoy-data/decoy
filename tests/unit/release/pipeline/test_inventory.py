"""AT-I1: the inventory names all 36 files of a set, including the four no other list covers."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
from pathlib import Path

import pytest
from packaging_tools import candidate, release_inventory
from tests.unit.release._set_fixture import TARGETS, SetFixture, make_set
from tests.unit.release.pipeline._channel_fixture import refusal

UNLISTED = ("SHA256SUMS", "candidate.json", "candidate.json.sig", "candidate.json.sshsig")


@pytest.fixture
def fx(release_pins, tmp_path) -> SetFixture:
    return make_set(tmp_path, release_pins)


def _written(fx: SetFixture, tmp_path: Path):
    out = tmp_path / "inventory.json"
    digest = release_inventory.write_inventory(fx.dist, out)
    return out, digest, release_inventory.load_inventory(out, sha256=digest)


def _released(fx: SetFixture) -> dict[str, bytes]:
    return {name: fx.path(name).read_bytes() for name in UNLISTED}


def _refused(call) -> None:
    with pytest.raises(ValueError) as caught:
        call()
    refusal(caught.value, "release_inventory_mismatch")


def test_the_inventory_holds_36_names_and_digests(fx, tmp_path) -> None:
    out, digest, inventory = _written(fx, tmp_path)
    assert digest == hashlib.sha256(out.read_bytes()).hexdigest()
    assert set(inventory.files) == set(candidate.expected_release_set("1.0.0", frozenset(TARGETS)))
    assert len(inventory.files) == 36
    assert inventory.version == "1.0.0"
    assert (
        inventory.files["candidate.json"]
        == hashlib.sha256(fx.path("candidate.json").read_bytes()).hexdigest()
    )
    body = json.loads(out.read_bytes())
    assert body["schema"] == "decoy-release-inventory/v1"
    assert inventory.to_bytes() == out.read_bytes()
    release_inventory.check_files(fx.dist, inventory)


@pytest.mark.parametrize("name", UNLISTED)
def test_a_changed_unlisted_file_is_refused(fx, tmp_path, name: str) -> None:
    _, _, inventory = _written(fx, tmp_path)
    fx.path(name).write_bytes(fx.path(name).read_bytes() + b"\n")
    _refused(lambda: release_inventory.check_files(fx.dist, inventory))


@pytest.mark.parametrize("name", ["install.sh", "decoy-1.0.0-linux-x86_64.tar.gz", *UNLISTED])
def test_a_set_that_changed_after_its_check_gets_no_inventory(fx, tmp_path, name: str) -> None:
    fx.path(name).write_bytes(fx.path(name).read_bytes() + b"\n")
    out = tmp_path / "inventory.json"
    _refused(lambda: release_inventory.write_inventory(fx.dist, out))
    assert not out.exists()


@pytest.mark.parametrize("cell", ["missing", "extra", "symlink", "directory"])
def test_another_name_set_is_refused(fx, tmp_path, cell: str) -> None:
    _, _, inventory = _written(fx, tmp_path)
    if cell == "missing":
        fx.path("install.sh.sig").unlink()
    elif cell == "extra":
        fx.path("install.ps1").write_bytes(b"x")
    elif cell == "symlink":
        real = tmp_path / "real"
        fx.path("install.sh").rename(real)
        fx.path("install.sh").symlink_to(real)
    else:
        fx.path("extra").mkdir()
    _refused(lambda: release_inventory.check_files(fx.dist, inventory))
    _refused(lambda: release_inventory.write_inventory(fx.dist, tmp_path / "second.json"))


@pytest.mark.parametrize(
    "cell", ["other", "upper", "newline", "short-set", "extra-field", "schema", "not-canonical"]
)
def test_a_wrong_inventory_is_refused(fx, tmp_path, cell: str) -> None:
    out, digest, _ = _written(fx, tmp_path)
    body = json.loads(out.read_bytes())
    if cell in ("other", "upper", "newline"):
        wanted = {"other": "0" * 64, "upper": digest.upper(), "newline": digest + "\n"}[cell]
    else:
        if cell == "short-set":
            del body["files"]["install.sh"]
        elif cell == "extra-field":
            body["note"] = ""
        elif cell == "schema":
            body["schema"] = "decoy-release-inventory/v2"
        data = json.dumps(body, sort_keys=True, separators=(",", ":")).encode()
        if cell == "not-canonical":
            data = json.dumps(body, indent=1).encode()
        out.write_bytes(data)
        wanted = hashlib.sha256(data).hexdigest()
    _refused(lambda: release_inventory.load_inventory(out, sha256=wanted))


def test_from_release_equals_write_inventory(fx, tmp_path) -> None:
    out, digest, inventory = _written(fx, tmp_path)
    rebuilt = release_inventory.from_release(_released(fx))
    assert rebuilt == inventory
    assert rebuilt.to_bytes() == out.read_bytes()
    assert hashlib.sha256(rebuilt.to_bytes()).hexdigest() == digest


@pytest.mark.parametrize(
    "cell", ["sums", "candidate", "sig", "sshsig", "other-key", "missing", "extra"]
)
def test_from_release_authenticates_the_record(fx, release_pins, tmp_path, cell: str) -> None:
    files = _released(fx)
    if cell == "sums":
        files["SHA256SUMS"] = files["SHA256SUMS"].replace(b"a", b"b", 1)
    elif cell == "candidate":
        files["candidate.json"] += b"\n"
    elif cell == "sig":
        files["candidate.json.sig"] = b"AAAA\n"
    elif cell == "sshsig":
        files["candidate.json.sshsig"] = b"x\n"
    elif cell == "other-key":
        release_pins.main_file.write_text(release_pins.pem(release_pins.k2), encoding="utf-8")
    elif cell == "missing":
        del files["candidate.json.sshsig"]
    else:
        files["version.json"] = b"x"
    with pytest.raises(ValueError) as caught:
        release_inventory.from_release(files)
    if cell == "other-key":
        # The committed statement and pins no longer agree with the set: still a refusal.
        assert str(caught.value) == "release_inventory_mismatch"
    refusal(caught.value, "release_inventory_mismatch")


@pytest.mark.parametrize("cell", ["short", "listed-twice", "wrong-digest-in-record"])
def test_from_release_needs_exactly_the_listed_names(fx, tmp_path, cell: str) -> None:
    """A listing signed by the right key is still refused when its names are not the set's."""
    lines = fx.path("SHA256SUMS").read_text(encoding="utf-8").splitlines(keepends=True)
    if cell == "short":
        fx.rewrite_sums("".join(lines[1:]))
    elif cell == "listed-twice":
        fx.rewrite_sums("".join(lines) + "0" * 64 + "  candidate.json\n")
    else:
        shutil.copy(fx.path("SHA256SUMS"), tmp_path / "sums")
        fx.rewrite_sums("".join(lines[1:]))
        shutil.copy(tmp_path / "sums", fx.path("SHA256SUMS"))
    _refused(lambda: release_inventory.from_release(_released(fx)))


def test_an_interrupted_write_keeps_the_previous_inventory(fx, tmp_path, monkeypatch) -> None:
    out = tmp_path / "out" / "inventory.json"
    out.parent.mkdir()
    out.write_bytes(b"previous")
    real = Path.write_bytes

    def half(self: Path, data) -> int:
        real(self, data[: len(data) // 2])
        raise OSError(28, "SENTINEL")

    def full(*_args, **_kwargs) -> None:
        raise OSError(28, "SENTINEL")

    with monkeypatch.context() as patched:
        patched.setattr(Path, "write_bytes", half)
        patched.setattr(os, "replace", full)
        with pytest.raises((ValueError, OSError)) as caught:
            release_inventory.write_inventory(fx.dist, out)
    assert out.read_bytes() == b"previous"
    assert [p.name for p in out.parent.iterdir()] == ["inventory.json"]
    refusal(caught.value, "release_inventory_mismatch")
    release_inventory.write_inventory(fx.dist, out)
    assert release_inventory.load_inventory(
        out, sha256=hashlib.sha256(out.read_bytes()).hexdigest()
    ).files
