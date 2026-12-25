"""AT-L2: the one prior rule. A document the old key signed is accepted only when a rotation
statement is committed, the document is the one the ceremony pinned, the statement revokes the old
key and the signature verifies under it."""

from __future__ import annotations

from pathlib import Path

import pytest
from packaging_tools import channel_document, release_evidence
from packaging_tools.release_expectations import PriorChannel
from tests.unit.release._set_fixture import rotate
from tests.unit.release.pipeline._channel_fixture import (
    NOW,
    document,
    pin_rotation_prior,
    refusal,
    signature,
    site,
)


def _old(release_pins, tmp_path, monkeypatch, *, signer=None, pin: bool = True, rotated=True):
    """A document made before the rotation, signed by ``signer`` (default the old key K1)."""
    data = document(latest="0.9.0", serial=50, message="old")
    sig = signature(data, signer or release_pins.k1)
    if rotated:
        rotate(release_pins, tmp_path, release_pins.k2, monkeypatch)
    else:
        release_pins.main_file.write_text(release_pins.pem(release_pins.k2), encoding="utf-8")
    pin_rotation_prior(monkeypatch, tmp_path, data if pin else data + b" ")
    return data, sig


def test_the_current_key_passes(release_pins) -> None:
    data = document(serial=9)
    assert channel_document.authenticate_prior(
        data, signature(data, release_pins.k1)
    ) == PriorChannel(9, (), "")


def test_the_old_key_passes_with_all_four_conditions(release_pins, tmp_path, monkeypatch) -> None:
    data, sig = _old(release_pins, tmp_path, monkeypatch)
    previous = release_pins.pem(release_pins.k1)
    got = channel_document.authenticate_prior(data, sig, previous_pem=previous)
    assert got == PriorChannel(50, (), "old")


@pytest.mark.parametrize(
    "cell", ["no-statement", "other-digest", "not-revoked", "other-signature", "no-previous-pin"]
)
def test_removing_one_condition_refuses(release_pins, tmp_path, monkeypatch, cell: str) -> None:
    previous = release_pins.pem(release_pins.k1)
    if cell == "no-statement":
        data, sig = _old(release_pins, tmp_path, monkeypatch, rotated=False)
    elif cell == "other-digest":
        data, sig = _old(release_pins, tmp_path, monkeypatch, pin=False)
    elif cell == "not-revoked":
        # K3 signed it and the caller offers K3, which no statement revokes.
        data, sig = _old(release_pins, tmp_path, monkeypatch, signer=release_pins.k3)
        previous = release_pins.pem(release_pins.k3)
    elif cell == "other-signature":
        data, sig = _old(release_pins, tmp_path, monkeypatch, signer=release_pins.k3)
    else:
        data, sig = _old(release_pins, tmp_path, monkeypatch)
        previous = None
    with pytest.raises(ValueError) as caught:
        channel_document.authenticate_prior(data, sig, previous_pem=previous)
    refusal(caught.value, "channel_unreadable")


def test_the_previous_pin_is_asked_only_after_the_digest_matches(
    release_pins, tmp_path, monkeypatch
) -> None:
    data, _ = _old(release_pins, tmp_path, monkeypatch, pin=False)
    asked: list[str] = []

    def previous_pin(version: str) -> str:
        asked.append(version)
        return release_pins.pem(release_pins.k1)

    with pytest.raises(ValueError) as caught:
        channel_document.read_live(site(data, release_pins.k1), previous_pin=previous_pin)
    refusal(caught.value, "channel_unreadable")
    assert asked == []
    pin_rotation_prior(monkeypatch, tmp_path, data)
    live = channel_document.read_live(site(data, release_pins.k1), previous_pin=previous_pin)
    assert asked == ["0.9.0"]
    assert live is not None and live.signer_pem == release_pins.pem(release_pins.k1)


def test_a_current_key_document_asks_for_no_previous_pin(release_pins) -> None:
    def previous_pin(version: str) -> str:
        raise AssertionError("asked")

    live = channel_document.read_live(site(document(), release_pins.k1), previous_pin=previous_pin)
    assert live is not None and live.signer_pem is None


def test_a_previous_pin_that_fails_is_channel_unreadable(
    release_pins, tmp_path, monkeypatch
) -> None:
    data, _ = _old(release_pins, tmp_path, monkeypatch)

    def previous_pin(version: str) -> str:
        raise RuntimeError("SENTINEL")

    with pytest.raises(ValueError) as caught:
        channel_document.read_live(site(data, release_pins.k1), previous_pin=previous_pin)
    refusal(caught.value, "channel_unreadable")


@pytest.mark.parametrize("pinned", [True, False], ids=["approved", "unapproved"])
def test_the_tag_and_evidence_paths_give_the_same_answer(
    release_pins, tmp_path: Path, monkeypatch, pinned: bool
) -> None:
    data, sig = _old(release_pins, tmp_path, monkeypatch)
    previous = release_pins.pem(release_pins.k1)
    live = channel_document.read_live(site(data, release_pins.k1), previous_pin=lambda _v: previous)
    assert live is not None
    out = tmp_path / "inputs"
    release_evidence.write_sign_inputs(out, run_id=1, version="1.0.1", created_at=NOW, live=live)
    if not pinned:
        pin_rotation_prior(monkeypatch, tmp_path, None)
        for read in (
            lambda: channel_document.authenticate_prior(data, sig, previous_pem=previous),
            lambda: release_evidence.load_sign_inputs(out),
        ):
            with pytest.raises(ValueError) as caught:
                read()
            refusal(caught.value, "channel_unreadable")
        return
    loaded = release_evidence.load_sign_inputs(out)
    assert loaded is not None
    assert loaded.prior() == live.prior == PriorChannel(50, (), "old")
    assert (out / "prior" / "signer.pub.pem").read_text(encoding="utf-8") == previous


def test_an_old_key_pem_with_extra_text_is_refused_and_never_written(
    release_pins, tmp_path, monkeypatch
) -> None:
    """A PEM loader ignores text around the key block. That text must not reach an artifact."""
    data, sig = _old(release_pins, tmp_path, monkeypatch)
    previous = release_pins.pem(release_pins.k1)
    padded = previous + "SENTINEL\n"
    for read in (
        lambda: channel_document.authenticate_prior(data, sig, previous_pem=padded),
        lambda: channel_document.read_live(
            site(data, release_pins.k1), previous_pin=lambda _v: padded
        ),
    ):
        with pytest.raises(ValueError) as caught:
            read()
        refusal(caught.value, "channel_unreadable")
    live = channel_document.read_live(site(data, release_pins.k1), previous_pin=lambda _v: previous)
    out = tmp_path / "inputs"
    release_evidence.write_sign_inputs(out, run_id=1, version="1.0.1", created_at=NOW, live=live)
    (out / "prior" / "signer.pub.pem").write_text(padded, encoding="utf-8")
    with pytest.raises(ValueError) as caught:
        release_evidence.load_sign_inputs(out)
    refusal(caught.value, "channel_unreadable")
