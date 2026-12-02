"""`decoy upgrade` across a key rotation: the install paths take their key from one resolver.

Acceptance rows AT-UK1-1, 2, 3, 7, 8, 10, 11, 13, 20, 22, 23 and 25 of the UPGRADE-KEY plan.
AT-UK1-28 (the offline `--bundle` route) belongs to the 88-O slice, which is not merged. Every test
runs the real `decoy upgrade` command over a file-backed channel with real keys and signatures.
"""

from __future__ import annotations

import inspect
from types import SimpleNamespace

import pytest
from tests.conftest import public_pem
from tests.unit.distribution._channel import (
    Channel,
    fp,
    pin_main,
    skip_without_lock,
    statement_field,
)

from decoy.distribution import installer, key_rotation, release_key, trust_state
from decoy.distribution.errors import TrustCode


def _k2_statement(ch: Channel, *, epoch: int = 2) -> str:
    """The backup-signed statement that names K2 and revokes K1."""
    return statement_field(ch.pins.b, main=ch.pins.k2, revokes=[ch.pins.k1], epoch=epoch)


def _seed_epoch_two(ch: Channel, *, serial: int = 5) -> None:
    """An install that already recorded the K1 -> K2 rotation."""
    decision = SimpleNamespace(
        main_pem=public_pem(ch.pins.k2), epoch=2, revoked=frozenset({fp(ch.pins.k1)})
    )
    trust_state.write_trust_state(ch.home, decision, latest="1.0.0", document_serial=serial)


# AT-UK1-1: guard rows
def test_a_k1_document_without_a_statement_upgrades_as_before(channel: Channel) -> None:
    channel.publish(channel.pins.k1)

    result = channel.run()

    assert result.exit_code == 0, result.output
    assert channel.current() == "99.0.0"
    state = channel.state()
    assert (state.epoch, state.main_key, state.revoked, state.serial) == (1, None, frozenset(), 5)


def test_a_k2_pinned_build_accepts_a_k2_document_that_names_k2(channel: Channel) -> None:
    pin_main(channel.pins, channel.pins.k2)
    channel.publish(channel.pins.k2, statement=_k2_statement(channel))

    result = channel.run()

    assert result.exit_code == 0, result.output
    assert channel.current() == "99.0.0"


# ------------------------------------------------------------------ AT-UK1-2, 3
def test_a_k1_client_follows_the_rotation_and_records_it(channel: Channel) -> None:
    channel.publish(channel.pins.k2, statement=_k2_statement(channel))

    result = channel.run()

    assert result.exit_code == 0, result.output
    assert channel.current() == "99.0.0"
    state = channel.state()
    assert state.epoch == 2
    assert state.main_key == public_pem(channel.pins.k2)
    assert state.revoked == frozenset({fp(channel.pins.k1)})
    assert state.serial == 5


def test_after_the_rotation_a_fresh_k1_document_is_refused_as_revoked(channel: Channel) -> None:
    channel.publish(channel.pins.k2, statement=_k2_statement(channel))
    assert channel.run().exit_code == 0
    channel.publish(channel.pins.k1, version="100.0.0", serial=50)
    before = channel.snapshot()

    error = channel.error()

    assert error["code"] == TrustCode.KEY_REVOKED.value
    assert channel.snapshot() == before


# ------------------------------------------------------------------ AT-UK1-7, 8
def test_a_k1_document_whose_statement_revokes_k1_is_refused(channel: Channel) -> None:
    channel.publish(channel.pins.k1, statement=_k2_statement(channel))

    error = channel.error()

    assert error["code"] == TrustCode.KEY_REVOKED.value
    assert channel.snapshot() == (None, None)


def test_a_placeholder_backup_pin_refuses_a_statement_but_not_a_plain_document(
    channel: Channel,
) -> None:
    channel.pins.backup_file.write_text(
        "-----BEGIN PUBLIC KEY-----\n" + release_key.BACKUP_PLACEHOLDER_MARKER + "\n"
    )
    channel.publish(channel.pins.k1, statement=_k2_statement(channel))
    assert channel.error()["code"] == TrustCode.ROTATION_UNAVAILABLE.value
    assert channel.snapshot() == (None, None)

    channel.publish(channel.pins.k1, statement=None)
    assert channel.run().exit_code == 0
    assert channel.current() == "99.0.0"


# ------------------------------------------------------------------ AT-UK1-10, 23
def test_check_across_a_rotation_reports_and_writes_nothing(channel: Channel) -> None:
    channel.publish(channel.pins.k2, statement=_k2_statement(channel))

    result = channel.run("--check")

    assert result.exit_code == 0, result.output
    assert "update available" in result.stdout
    assert channel.snapshot() == (None, None)


def test_an_up_to_date_client_records_the_rotation_under_the_lock(
    channel: Channel, monkeypatch: pytest.MonkeyPatch
) -> None:
    from decoy.cli import upgrade as upgrade_mod

    monkeypatch.setattr(upgrade_mod, "__version__", "99.0.0")
    channel.publish(channel.pins.k2, statement=_k2_statement(channel))

    checked = channel.run("--check")
    assert checked.exit_code == 0 and channel.state_bytes() is None

    result = channel.run()

    assert result.exit_code == 0 and "up to date" in result.stdout
    state = channel.state()
    assert state.epoch == 2 and state.main_key == public_pem(channel.pins.k2)
    assert state.revoked == frozenset({fp(channel.pins.k1)})
    assert channel.current() is None  # nothing was installed


def test_an_up_to_date_client_without_a_rotation_writes_nothing(
    channel: Channel, monkeypatch: pytest.MonkeyPatch
) -> None:
    from decoy.cli import upgrade as upgrade_mod

    monkeypatch.setattr(upgrade_mod, "__version__", "99.0.0")
    channel.publish(channel.pins.k1)

    assert channel.run().exit_code == 0
    assert channel.state_bytes() is None


# AT-UK1-11: the lock re-resolves the decision
@skip_without_lock
def test_a_rotation_recorded_between_the_early_check_and_the_install_is_seen(
    channel: Channel, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Process B resolves K2 before the lock. Process A then records epoch 3 (K1 and K2 revoked).
    B's install resolves again under the lock and refuses."""
    pin_main(channel.pins, channel.pins.k2)
    _seed_epoch_two(channel)
    k3_doc, k3_sig = channel.publish(
        channel.pins.k3,
        version="100.0.0",
        serial=7,
        statement=statement_field(
            channel.pins.b,
            main=channel.pins.k3,
            revokes=[channel.pins.k1, channel.pins.k2],
            epoch=3,
        ),
    )
    channel.publish(channel.pins.k2, serial=6)
    original = installer.install_version

    def process_a_then_b(**kwargs):
        installer.record_trust(k3_doc, k3_sig, channel.home)
        return original(**kwargs)

    monkeypatch.setattr(installer, "install_version", process_a_then_b)

    error = channel.error()

    assert error["code"] == TrustCode.KEY_REVOKED.value  # its own code, not install_failed
    assert channel.state().epoch == 3
    assert channel.current() is None


# ------------------------------------------------------------------ AT-UK1-13
def _rotated_install_with_a_k1_slot(ch: Channel) -> None:
    """Version 98 installed under K1, then the rotation installs 99 under K2."""
    ch.publish(ch.pins.k1, version="98.0.0")
    assert ch.run().exit_code == 0
    ch.publish(ch.pins.k2, version="99.0.0", serial=6, statement=_k2_statement(ch))
    assert ch.run().exit_code == 0
    assert ch.current() == "99.0.0" and ch.state().epoch == 2


def test_a_k1_slot_cannot_be_rolled_back_to_by_a_k2_runtime(channel: Channel) -> None:
    _rotated_install_with_a_k1_slot(channel)
    pin_main(channel.pins, channel.pins.k2)  # the running runtime pins K2

    error = channel.error("--version", "98.0.0")

    assert error["code"] == TrustCode.ROLLBACK_KEY_ROTATED.value
    assert channel.current() == "99.0.0"


def test_a_k1_pinned_runtime_names_its_own_revoked_key(channel: Channel) -> None:
    _rotated_install_with_a_k1_slot(channel)  # the running runtime still pins K1

    error = channel.error("--version", "98.0.0")

    assert error["code"] == TrustCode.KEY_REVOKED.value
    assert channel.current() == "99.0.0"


def test_a_local_slot_signed_by_the_pinned_key_still_activates_without_a_rotation(
    channel: Channel,
) -> None:
    channel.publish(channel.pins.k1, version="98.0.0")
    assert channel.run().exit_code == 0
    channel.publish(channel.pins.k1, version="99.0.0", serial=6)
    assert channel.run().exit_code == 0

    result = channel.run("--version", "98.0.0")

    assert result.exit_code == 0, result.output
    assert channel.current() == "98.0.0"


def test_a_tampered_local_slot_is_an_activation_failure_not_a_rotation_code(
    channel: Channel,
) -> None:
    channel.publish(channel.pins.k1, version="98.0.0")
    assert channel.run().exit_code == 0
    channel.publish(channel.pins.k1, version="99.0.0", serial=6)
    assert channel.run().exit_code == 0
    (channel.home / "versions" / "98.0.0" / "decoy").write_text("#!/bin/sh\necho evil\n")

    error = channel.error("--version", "98.0.0")

    assert error["code"] == "upgrade_activate_failed"
    assert channel.current() == "99.0.0"


# ------------------------------------------------------------------ AT-UK1-20
def test_a_serial_pushed_high_before_the_rotation_does_not_block_the_new_key(
    channel: Channel,
) -> None:
    channel.publish(channel.pins.k1, version="97.0.0", serial=2**53)
    assert channel.run().exit_code == 0
    assert channel.state().serial == 2**53

    channel.publish(
        channel.pins.k2, version="98.0.0", serial=1000, statement=_k2_statement(channel)
    )
    assert channel.run().exit_code == 0
    state = channel.state()
    assert (state.epoch, state.serial) == (2, 1000)

    channel.publish(channel.pins.k2, version="99.0.0", serial=999)
    assert channel.error()["code"] == "upgrade_document_stale"
    assert channel.state().serial == 1000


# ------------------------------------------------------------------ AT-UK1-22
def test_after_epoch_two_a_k2_document_needs_no_statement_and_another_key_is_refused(
    channel: Channel,
) -> None:
    channel.publish(channel.pins.k2, statement=_k2_statement(channel))
    assert channel.run().exit_code == 0

    channel.publish(channel.pins.k2, version="100.0.0", serial=6)
    assert channel.run().exit_code == 0
    assert channel.current() == "100.0.0"

    rival = statement_field(
        channel.pins.b, main=channel.pins.k3, revokes=[channel.pins.k1], epoch=2
    )
    channel.publish(channel.pins.k3, version="101.0.0", serial=7, statement=rival)
    before = channel.snapshot()

    assert channel.error()["code"] == TrustCode.ROTATION_INVALID.value
    assert channel.snapshot() == before


# ------------------------------------------------------------------ pinned and forced routes
def test_a_pinned_older_version_is_verified_with_the_resolved_key(channel: Channel) -> None:
    channel.publish(channel.pins.k2, statement=_k2_statement(channel), also_bundle="98.0.0")

    result = channel.run("--version", "98.0.0")

    assert result.exit_code == 0, result.output
    assert channel.current() == "98.0.0"
    assert channel.state().epoch == 2


def test_a_bundle_signed_by_the_revoked_key_is_refused_after_the_rotation(
    channel: Channel,
) -> None:
    channel.publish(
        channel.pins.k2, statement=_k2_statement(channel), bundle_signer=channel.pins.k1
    )

    error = channel.error()

    assert error["code"] == "upgrade_install_failed"
    assert channel.current() is None


# ------------------------------------------------------------------ AT-UK1-25
def test_the_install_functions_take_no_key_parameter() -> None:
    for function in (installer.install_version, installer.activate_local_version):
        assert "expected_public_pem" not in inspect.signature(function).parameters


def test_a_trust_refusal_under_the_lock_keeps_its_own_code(
    channel: Channel, monkeypatch: pytest.MonkeyPatch
) -> None:
    channel.publish(channel.pins.k1)

    def refuse(**_kwargs):
        raise key_rotation.TrustRefusal(TrustCode.KEY_REVOKED)

    monkeypatch.setattr(installer, "install_version", refuse)

    assert channel.error()["code"] == TrustCode.KEY_REVOKED.value


def test_record_trust_writes_only_when_the_epoch_rises(channel: Channel) -> None:
    plain, plain_sig = channel.publish(channel.pins.k1)
    assert installer.record_trust(plain, plain_sig, channel.home) is False
    assert channel.state_bytes() is None

    rotated, rotated_sig = channel.publish(
        channel.pins.k2, statement=_k2_statement(channel), serial=9
    )
    assert installer.record_trust(rotated, rotated_sig, channel.home) is True
    assert channel.state().epoch == 2 and channel.state().serial == 9
    assert installer.record_trust(rotated, rotated_sig, channel.home) is False
