"""AT-V3: re-sign and rollback read their target from the public release alone, so they work
after the run's artifacts expire, and they trust nothing the candidate signatures do not cover."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest
from packaging_tools import release_inventory, release_net
from tests.unit.release.pipeline.documents import _doc_fixture as fix

from decoy.distribution import release_identity


@pytest.fixture
def released(release_pins, tmp_path):
    fx = fix.make_release(tmp_path / "old", release_pins)
    new = fix.make_release(tmp_path / "new", release_pins, version="1.0.1")
    return fx, new


def _inputs(monkeypatch, pins, released, out: Path, table=None) -> tuple[int, object]:
    old, new = released
    live = fix.live_bytes(fix.sealed_of(new), age_days=20)
    table = table or fix.public_table(old, new, live=live, live_key=pins.k1)
    monkeypatch.setattr(release_net, "get", table)
    argv = ["sign-doc-inputs", "--mode", "rollback", "--version", "1.0.0", "--out", str(out)]
    return fix.pipeline.main(argv), table


def test_the_target_is_read_from_the_public_release_alone(
    release_pins, released, tmp_path, monkeypatch, capfd
) -> None:
    old, _new = released
    status, table = _inputs(monkeypatch, release_pins, released, tmp_path / "in")
    assert status == 0
    base = f"{release_identity.ARTIFACT_BASE}/v1.0.0/"
    read = [url for url, _hosts, _limit in table.calls if url.startswith(base)]
    assert sorted(read) == sorted(base + name for name in fix.FILES)
    assert all(
        hosts == release_net.ASSET_HOSTS for url, hosts, _ in table.calls if url.startswith(base)
    )
    printed = dict(line.split("=", 1) for line in capfd.readouterr().out.splitlines())
    digest = printed["inventory_sha256"]
    inventory = release_inventory.load_inventory(tmp_path / "in" / "inventory.json", sha256=digest)
    release_inventory.check_files(old.dist, inventory)


def _refused(monkeypatch, pins, released, tmp_path, capfd, edit) -> None:
    old, new = released
    live = fix.live_bytes(fix.sealed_of(new), age_days=20)
    table = fix.public_table(old, new, live=live, live_key=pins.k1)
    edit(table.table, f"{release_identity.ARTIFACT_BASE}/v1.0.0/")
    status, _ = _inputs(monkeypatch, pins, released, tmp_path / "in", table)
    assert status == 1
    assert capfd.readouterr().err == "release_pipeline: release_inventory_mismatch\n"
    assert not (tmp_path / "in").exists()


@pytest.mark.parametrize("name", ["candidate.json.sig", "candidate.json.sshsig"])
def test_a_damaged_candidate_signature_is_refused(
    release_pins, released, tmp_path, monkeypatch, capfd, name: str
) -> None:
    def damage(table: dict, base: str) -> None:
        data = bytearray(table[base + name])
        data[len(data) // 2] ^= 1
        table[base + name] = bytes(data)

    _refused(monkeypatch, release_pins, released, tmp_path, capfd, damage)


def test_a_sums_file_that_does_not_match_the_candidate_is_refused(
    release_pins, released, tmp_path, monkeypatch, capfd
) -> None:
    def other_sums(table: dict, base: str) -> None:
        lines = table[base + "SHA256SUMS"].decode().splitlines()
        lines[0] = "0" * 64 + lines[0][64:]
        table[base + "SHA256SUMS"] = ("\n".join(lines) + "\n").encode()

    _refused(monkeypatch, release_pins, released, tmp_path, capfd, other_sums)


def test_a_document_that_the_sums_do_not_name_is_refused(
    release_pins, released, tmp_path, monkeypatch, capfd
) -> None:
    def other_document(table: dict, base: str) -> None:
        doc = json.loads(table[base + "version.json"]) | {"message": "swapped"}
        table[base + "version.json"] = json.dumps(doc).encode()
        assert hashlib.sha256(table[base + "version.json"]).hexdigest()

    _refused(monkeypatch, release_pins, released, tmp_path, capfd, other_document)


@pytest.mark.parametrize("name", fix.FILES)
def test_a_missing_file_is_refused(
    release_pins, released, tmp_path, monkeypatch, capfd, name: str
) -> None:
    def drop(table: dict, base: str) -> None:
        del table[base + name]

    _refused(monkeypatch, release_pins, released, tmp_path, capfd, drop)


def test_another_releases_files_at_the_targets_address_are_refused(
    release_pins, released, tmp_path, monkeypatch, capfd
) -> None:
    """A correctly signed set of another version passes `from_release`, so its version is compared."""
    _old, new = released

    def swap(table: dict, base: str) -> None:
        for name in fix.FILES:
            table[base + name] = new.path(name).read_bytes()

    _refused(monkeypatch, release_pins, released, tmp_path, capfd, swap)
