"""AT-UK2-5: the key rotation drill with real keys and the real `decoy upgrade`.

Each statement is the file the real `rotation` command wrote, each document comes from
`vd.build_document` and each signature from `sign_bytes`. The clients run the real command over a
file-backed channel. No verifier is mocked.
"""

from __future__ import annotations

import os
import sys

import pytest
from cryptography.hazmat.primitives import serialization

from decoy.distribution import key_rotation
from decoy.distribution.errors import TrustCode
from tests.conftest import public_pem
from tests.e2e.key_rotation.conftest import Client, Rig, plain_pem
from tests.unit.distribution._channel import fp

pytestmark = pytest.mark.skipif(
    sys.platform.startswith("win"), reason="no install lock on Windows until WIN-FEAS CW1"
)


def _assert_state(client: Client, *, epoch: int, main: str | None, revoked: set[str]) -> None:
    state = client.channel.state()
    assert state.epoch == epoch
    assert state.main_key == main
    assert state.revoked == frozenset(revoked)


def _install(rig: Rig, client: Client, version: str) -> None:
    result = rig.run(client)
    assert result.exit_code == 0, result.output
    assert client.channel.current() == version


def test_two_clients_follow_the_rotations_and_refuse_every_old_key(rig: Rig) -> None:
    pins = rig.pins
    one, two = rig.client("one", pins.k1), rig.client("two", pins.k1)
    k1, k2 = fp(pins.k1), fp(pins.k2)

    # Epoch 1: both clients install under K1 and keep a K1-signed slot.
    rig.publish(pins.k1, version="98.0.0", serial=4)
    _install(rig, one, "98.0.0")
    _install(rig, two, "98.0.0")

    # Epoch 2: client 1 follows; client 2 is offline.
    assert rig.rotate(pins.k2, 2) == 0
    rig.commit_main_pin(pins.k2)
    assert rig.release_problems() == []
    rig.publish(pins.k2, version="99.0.0", serial=5)
    _install(rig, one, "99.0.0")
    _assert_state(one, epoch=2, main=public_pem(pins.k2), revoked={k1})

    # Epoch 3: client 1 follows again; client 2 goes from epoch 1 straight to epoch 3.
    assert rig.rotate(pins.k3, 3) == 0
    rig.commit_main_pin(pins.k3)
    assert rig.release_problems() == []
    rig.publish(pins.k3, version="100.0.0", serial=6)
    _install(rig, one, "100.0.0")
    _install(rig, two, "100.0.0")
    for client in (one, two):
        _assert_state(client, epoch=3, main=public_pem(pins.k3), revoked={k1, k2})

    # Both refuse a K1-signed document and leave their home as it was.
    rig.publish(pins.k1, version="101.0.0", serial=50)
    for client in (one, two):
        before = client.channel.snapshot()
        assert rig.error(client)["code"] == TrustCode.KEY_REVOKED.value
        assert client.channel.snapshot() == before

    # A K2-signed document: the epoch-3 statement it carries names K3, so a K1-pinned runtime sees a
    # bad signature, and a K2-pinned build (what epoch 2 shipped) names its own pin as revoked.
    rig.publish(pins.k2, version="102.0.0", serial=51)
    for client in (one, two):
        before = client.channel.snapshot()
        assert rig.error(client)["code"] == TrustCode.SIGNATURE_INVALID.value
        client.pin(pins.k2)
        assert rig.error(client)["code"] == TrustCode.KEY_REVOKED.value
        assert client.channel.snapshot() == before
        client.pin(pins.k1)

    # Client 2 never saw epoch 2. Its retained K1-pinned runtime cannot activate its K1 slot.
    before = two.channel.snapshot()
    assert rig.error(two, "--version", "98.0.0")["code"] == TrustCode.KEY_REVOKED.value
    assert two.channel.snapshot() == before
    assert two.channel.current() == "100.0.0"


def test_a_lost_main_key_does_not_stop_the_rotation(rig: Rig, tmp_path) -> None:
    """4.11 case 1: K1 is gone and no signing variable is set. The backup key alone moves the
    release to K2, and a K1-pinned client follows."""
    pins = rig.pins
    key_file = tmp_path / "K1.key"
    key_file.write_bytes(plain_pem(pins.k1))
    client = rig.client("one", pins.k1)

    k1 = serialization.load_pem_private_key(key_file.read_bytes(), password=None)
    rig.publish(k1, version="98.0.0", serial=4)  # type: ignore[arg-type]
    _install(rig, client, "98.0.0")

    key_file.unlink()
    assert not key_file.exists()
    assert "DECOY_RELEASE_KEY_PEM" not in os.environ
    assert "DECOY_RELEASE_KEY_FILE" not in os.environ

    assert rig.rotate(pins.k2, 2) == 0
    rig.commit_main_pin(pins.k2)
    assert rig.release_problems() == []
    document = rig.publish(pins.k2, version="99.0.0", serial=5)
    assert document["key_rotation"] == key_rotation.committed_statement()
    _install(rig, client, "99.0.0")
    _assert_state(client, epoch=2, main=public_pem(pins.k2), revoked={fp(pins.k1)})
