"""`first_install` resolves the trust decision itself and can replace an existing home.

Acceptance row AT-UK1-24 and the recovery half of AT-UK1-26 of the UPGRADE-KEY plan. Real keys,
real signatures and the real `first_install.main`; only the bundle is a bare directory, because
the bundle checks happen in `install.sh` before it hands over.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from tests.conftest import public_pem
from tests.unit.distribution._channel import (
    Channel,
    fp,
    pin_main,
    skip_without_lock,
    statement_field,
)

from decoy.distribution import first_install, layout, trust_state
from decoy.distribution.errors import TrustCode

pytestmark = skip_without_lock

SETTINGS = b'{"theme":"dark"}\n'
CORRUPT = b"{ not json CORRUPT-MARKER"


def _bundle(ch: Channel, version: str = "99.0.0") -> Path:
    root = ch.tmp / f"stage-{version}" / f"decoy-{version}-linux-x86_64"
    root.mkdir(parents=True)
    (root / "decoy").write_text("#!/bin/sh\n")
    return root


def _run(ch: Channel, signed: tuple[bytes, str], *, replace: bool = False, version="99.0.0"):
    data, sig = signed
    doc, sig_file = ch.tmp / "doc.json", ch.tmp / "doc.json.sig"
    doc.write_bytes(data)
    sig_file.write_text(sig)
    bundle = _bundle(ch, version)
    layout.versions_dir(ch.home).mkdir(parents=True, exist_ok=True)  # install.sh makes it first
    argv = [str(bundle), version, str(doc), str(sig_file)]
    return first_install.main(["--replace", *argv] if replace else argv), bundle


def _existing_home(ch: Channel, version: str = "0.1.0") -> None:
    slot = layout.version_dir(version, ch.home)
    slot.mkdir(parents=True)
    (slot / "decoy").write_text("#!/bin/sh\n")
    layout.atomic_point_current_at(version, ch.home)
    (ch.home / "settings.json").write_bytes(SETTINGS)


def _seed_epoch_two(ch: Channel, serial: int = 5) -> None:
    decision = trust_state.Decision(public_pem(ch.pins.k2), 2, frozenset({fp(ch.pins.k1)}))
    trust_state.write_trust_state(ch.home, decision, latest="1.0.0", document_serial=serial)


def _statement(ch: Channel) -> str:
    return statement_field(ch.pins.b, main=ch.pins.k2, revokes=[ch.pins.k1])


# ------------------------------------------------------------------ AT-UK1-24
def test_a_fresh_install_records_the_whole_rotation(channel: Channel, capsys) -> None:
    code, _ = _run(channel, channel.publish(channel.pins.k2, statement=_statement(channel)))

    assert code == 0, capsys.readouterr().err
    state = channel.state()
    assert (state.epoch, state.serial, state.latest) == (2, 5, "99.0.0")
    assert state.main_key == public_pem(channel.pins.k2)
    assert state.revoked == frozenset({fp(channel.pins.k1)})
    assert channel.current() == "99.0.0"


def test_a_revoked_key_is_refused_with_its_code_and_nothing_else(channel: Channel, capsys) -> None:
    _seed_epoch_two(channel)
    before = channel.snapshot()

    code, bundle = _run(channel, channel.publish(channel.pins.k1, version="77.7.7", serial=50))

    assert code == first_install.EXIT_STALE
    assert capsys.readouterr().err == f"first_install: refused ({TrustCode.KEY_REVOKED.value})\n"
    assert channel.snapshot() == before and bundle.is_dir()


def test_a_stale_document_is_refused_without_its_values(channel: Channel, capsys) -> None:
    _seed_epoch_two(channel, serial=10)
    before = channel.snapshot()

    code, _ = _run(channel, channel.publish(channel.pins.k2, version="77.7.7", serial=9))

    assert code == first_install.EXIT_STALE
    assert capsys.readouterr().err == "first_install: refused (stale or expired document)\n"
    assert channel.snapshot() == before


def test_the_old_document_only_form_is_a_usage_error(channel: Channel, tmp_path: Path) -> None:
    data, _ = channel.publish(channel.pins.k1)
    doc = tmp_path / "doc.json"
    doc.write_bytes(data)

    assert first_install.main([str(_bundle(channel)), "99.0.0", str(doc)]) == 2


# ------------------------------------------------------------------ corrupt state
def test_corrupt_state_is_still_a_refusal_without_replace(channel: Channel, capsys) -> None:
    (channel.home / trust_state.TRUST_STATE_FILE).write_bytes(CORRUPT)

    code, bundle = _run(channel, channel.publish(channel.pins.k1))

    assert code == first_install.EXIT_STALE
    assert capsys.readouterr().err == "first_install: refused (trust state unreadable)\n"
    assert channel.state_bytes() == CORRUPT and bundle.is_dir()


def test_replace_resets_corrupt_state_only_after_the_document_verifies(
    channel: Channel, capsys
) -> None:
    _existing_home(channel)
    (channel.home / trust_state.TRUST_STATE_FILE).write_bytes(CORRUPT)

    code, _ = _run(channel, channel.publish(channel.pins.k1, serial=8), replace=True)

    err = capsys.readouterr().err
    assert code == 0, err
    assert "reset" in err and "CORRUPT-MARKER" not in err
    state = channel.state()
    assert (state.epoch, state.serial, state.latest) == (1, 8, "99.0.0")
    assert (channel.home / "settings.json").read_bytes() == SETTINGS


def test_a_failed_verification_leaves_corrupt_state_and_settings_alone(
    channel: Channel, capsys
) -> None:
    _existing_home(channel)
    (channel.home / trust_state.TRUST_STATE_FILE).write_bytes(CORRUPT)

    code, bundle = _run(channel, channel.publish(channel.pins.k3), replace=True)

    assert code == first_install.EXIT_STALE
    assert capsys.readouterr().err == "first_install: refused (upgrade_signature_invalid)\n"
    assert channel.state_bytes() == CORRUPT
    assert (channel.home / "settings.json").read_bytes() == SETTINGS
    assert channel.current() == "0.1.0" and bundle.is_dir()


# ------------------------------------------------------------------ replace placement
def test_replace_keeps_the_revoked_set_the_settings_and_every_retained_version(
    channel: Channel,
) -> None:
    _existing_home(channel)
    _seed_epoch_two(channel)
    pin_main(channel.pins, channel.pins.k2)  # an installer whose pin the home has not revoked

    code, _ = _run(channel, channel.publish(channel.pins.k2, serial=7), replace=True)

    assert code == 0
    assert channel.current() == "99.0.0"
    assert layout.version_dir("0.1.0", channel.home).is_dir()
    state = channel.state()
    assert (state.epoch, state.serial) == (2, 7)
    assert state.revoked == frozenset({fp(channel.pins.k1)})
    assert (channel.home / "settings.json").read_bytes() == SETTINGS


def test_replace_of_the_same_version_uses_a_fresh_slot(channel: Channel) -> None:
    _existing_home(channel, "99.0.0")

    code, _ = _run(channel, channel.publish(channel.pins.k1), replace=True)

    assert code == 0
    slots = layout.slots_for_version("99.0.0", channel.home)
    assert len(slots) == 2 and slots[0] != "99.0.0"
    assert layout.read_current_slot(channel.home) == slots[0]


def test_replace_needs_an_existing_runtime(channel: Channel, capsys) -> None:
    code, bundle = _run(channel, channel.publish(channel.pins.k1), replace=True)

    assert code == first_install.EXIT_REFUSED
    assert capsys.readouterr().err == "first_install: refused (replace_no_existing_install)\n"
    assert bundle.is_dir() and channel.current() is None and channel.state_bytes() is None


def test_a_normal_install_still_refuses_an_existing_runtime(channel: Channel) -> None:
    _existing_home(channel)
    code, _ = _run(channel, channel.publish(channel.pins.k1))
    assert code == first_install.EXIT_REFUSED
    assert json.loads((channel.home / "settings.json").read_text()) == {"theme": "dark"}


# ------------------------------------------------------------------ recovery cannot undo a revocation
def test_recovery_refuses_a_document_signed_by_a_key_its_own_statement_revokes(
    channel: Channel, capsys
) -> None:
    """The state file is corrupt, so the stored revocations are gone. The document still names its
    revocation in its backup-signed statement, and a K1 signature on it must not be accepted."""
    _existing_home(channel)
    (channel.home / trust_state.TRUST_STATE_FILE).write_bytes(CORRUPT)

    code, bundle = _run(
        channel, channel.publish(channel.pins.k1, statement=_statement(channel)), replace=True
    )

    assert code == first_install.EXIT_STALE
    assert capsys.readouterr().err == f"first_install: refused ({TrustCode.KEY_REVOKED.value})\n"
    assert channel.state_bytes() == CORRUPT and bundle.is_dir()
    assert channel.current() == "0.1.0"


def test_recovery_from_a_statement_records_the_revocation_from_the_statement(
    channel: Channel,
) -> None:
    _existing_home(channel)
    (channel.home / trust_state.TRUST_STATE_FILE).write_bytes(CORRUPT)

    code, _ = _run(
        channel, channel.publish(channel.pins.k2, statement=_statement(channel)), replace=True
    )

    assert code == 0
    state = channel.state()
    assert state.epoch == 2 and state.revoked == frozenset({fp(channel.pins.k1)})


# ------------------------------------------------------------------ the pin is revoked in this home
OUT_OF_DATE = "decoy install: this installer is out of date; download the latest installer\n"


def _revoke_the_pin(ch: Channel) -> None:
    decision = trust_state.Decision(public_pem(ch.pins.k2), 2, frozenset({fp(ch.pins.k1)}))
    trust_state.write_trust_state(ch.home, decision, latest="1.0.0", document_serial=5)


def test_replace_refuses_a_revoked_pin_before_placing_anything(channel: Channel, capsys) -> None:
    """K1 is the pinned key and the home revoked it. There is no document on this path (an offline
    install), so only the state decides."""
    _existing_home(channel)
    _revoke_the_pin(channel)
    before = channel.snapshot()
    bundle = _bundle(channel)
    layout.versions_dir(channel.home).mkdir(parents=True, exist_ok=True)

    code = first_install.main(["--replace", str(bundle), "99.0.0"])

    assert code == first_install.EXIT_STALE
    assert capsys.readouterr().err == OUT_OF_DATE
    assert channel.snapshot() == before and bundle.is_dir()
    assert not layout.version_dir("99.0.0", channel.home).exists()


def test_a_nested_revoked_keys_decoy_does_not_hide_the_real_revocation(
    channel: Channel, capsys
) -> None:
    _existing_home(channel)
    _revoke_the_pin(channel)
    state = json.loads(channel.state_bytes())
    state["a_decoy"] = {"revoked_keys": []}  # sorts first; a text match would take this one
    (channel.home / trust_state.TRUST_STATE_FILE).write_text(json.dumps(state, indent=2))

    code = first_install.main(["--replace", str(_bundle(channel)), "99.0.0"])

    assert code == first_install.EXIT_STALE
    assert capsys.readouterr().err == OUT_OF_DATE


def test_replace_installs_offline_when_the_pin_is_not_revoked(channel: Channel) -> None:
    _existing_home(channel)
    decision = trust_state.Decision(
        public_pem(channel.pins.k2), 2, frozenset({fp(channel.pins.k3)})
    )
    trust_state.write_trust_state(channel.home, decision, latest="1.0.0", document_serial=5)

    code = first_install.main(["--replace", str(_bundle(channel)), "99.0.0"])

    assert code == 0
    assert channel.current() == "99.0.0"


# ------------------------------------------------------------------ write order and offline recovery
_SHELL_REVOKED = re.compile(r'"revoked_keys"[ \t\r\n]*:[ \t\r\n]*\[[^\]]*\]')


def test_the_writer_keeps_the_real_revocations_first_for_the_shell(channel: Channel) -> None:
    """A kept extra field that sorts before `revoked_keys` holds a nested list naming the pinned
    key. install.sh takes the first match of its pattern, so the file must put the real list
    first; the pinned key is then not revoked, and the Python check agrees."""
    _existing_home(channel)
    decoy = {"a_decoy": {"revoked_keys": [fp(channel.pins.k1)]}}
    (channel.home / trust_state.TRUST_STATE_FILE).write_text(
        json.dumps({"serial": 5, "latest": "1.0.0", **decoy})
    )
    decision = trust_state.Decision(
        public_pem(channel.pins.k2), 2, frozenset({fp(channel.pins.k3)})
    )
    trust_state.write_trust_state(channel.home, decision, latest="1.0.0", document_serial=6)

    text = channel.state_bytes().decode()

    assert text.startswith('{"serial":6,"revoked_keys":[')
    assert json.loads(_SHELL_REVOKED.search(text).group().split(":", 1)[1]) == [fp(channel.pins.k3)]
    assert first_install.main(["--replace", str(_bundle(channel)), "99.0.0"]) == 0


def test_an_offline_replace_with_an_unreadable_state_places_nothing(
    channel: Channel, capsys
) -> None:
    _existing_home(channel)
    (channel.home / trust_state.TRUST_STATE_FILE).write_bytes(CORRUPT)
    bundle = _bundle(channel)

    code = first_install.main(["--replace", str(bundle), "99.0.0"])

    assert code == first_install.EXIT_STALE
    assert capsys.readouterr().err == "first_install: refused (trust state unreadable)\n"
    assert channel.state_bytes() == CORRUPT and bundle.is_dir()
    assert channel.current() == "0.1.0"
