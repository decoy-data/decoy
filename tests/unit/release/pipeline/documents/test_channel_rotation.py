"""AT-V2: after a key rotation, the first new-key publish passes over the pinned old-key live
document, and a target the revoked key signed is never re-signed or rolled back to."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import pytest
from packaging_tools import channel_document, release_net
from packaging_tools.release_expectations import PriorChannel
from packaging_tools.verified_install import StepFailed
from tests.unit.release._rel_loader import load_rel
from tests.unit.release._set_fixture import rotate
from tests.unit.release._sign_fixture import private_pem
from tests.unit.release.pipeline._channel_fixture import pin_rotation_prior
from tests.unit.release.pipeline.documents import _doc_fixture as fix

from decoy.distribution import signing

load_rel("release_pipeline")


def _command(name: str):
    import importlib

    return importlib.import_module(f"rel_commands.{name}")


def _run(name: str, argv: list[str], **extra) -> int:
    module = _command(name)
    parser = argparse.ArgumentParser()
    module.add_arguments(parser)
    return module.run(parser.parse_args(argv), **extra)


@pytest.fixture
def key_calls(monkeypatch) -> list[int]:
    calls: list[int] = []
    real = fix.rel_key.release_key

    def counted():
        calls.append(1)
        return real()

    monkeypatch.setattr(fix.rel_key, "release_key", counted)
    monkeypatch.delenv("DECOY_RELEASE_KEY_FILE", raising=False)
    return calls


def _pin_at_tag(pins, **by_version):
    def read(version: str) -> str:
        return by_version.get("v" + version.replace(".", "_"), pins.pem(pins.k1))

    return read


def _first_rotation(release_pins, tmp_path, monkeypatch):
    """1.0.0 published and live under K1, then the rotation to K2 with the live digest pinned."""
    old = fix.make_release(tmp_path / "old", release_pins)
    live = fix.live_bytes(fix.sealed_of(old), age_days=20, serial=60, yanked=("0.9.0",))
    rotate(release_pins, tmp_path, release_pins.k2, monkeypatch)
    pin_rotation_prior(monkeypatch, tmp_path, live)
    monkeypatch.setenv("DECOY_RELEASE_KEY_PEM", private_pem(release_pins.k2))
    return old, live


def _publish_argv(tmp_path: Path, fx, signer: str, inputs: Path) -> list[str]:
    _, digest = fix.inventory_of(fx, tmp_path / "verified.json")
    argv = ["--mode", "publish", "--version", fx.version, "--out", str(inputs)]
    argv += ["--inventory", str(tmp_path / "verified.json"), "--inventory-sha256", digest]
    return [*argv, "--sealed", str(fx.path("version.json")), "--signer", signer]


def test_the_first_new_key_publish_passes(
    release_pins, tmp_path, monkeypatch, capfd, key_calls
) -> None:
    _old, live = _first_rotation(release_pins, tmp_path, monkeypatch)
    patch = fix.make_release(
        tmp_path / "new",
        release_pins,
        version="1.0.1",
        key=release_pins.k2,
        prior=PriorChannel(60, ("0.9.0",), ""),
    )
    monkeypatch.setattr(release_net, "get", fix.public_table(live=live, live_key=release_pins.k1))
    inputs, out = tmp_path / "inputs", tmp_path / "channel"
    signer = signing.fingerprint(release_pins.pem(release_pins.k2))
    argv = _publish_argv(tmp_path, patch, signer, inputs)
    capfd.readouterr()
    assert _run("sign_doc_inputs", argv, previous_pin=_pin_at_tag(release_pins)) == 0
    printed = dict(line.split("=", 1) for line in capfd.readouterr().out.splitlines())
    assert (inputs / "prior" / "signer.pub.pem").read_text() == release_pins.pem(release_pins.k1)
    argv = ["--inputs", str(inputs), "--inventory-sha256", printed["inventory_sha256"]]
    argv += ["--inputs-sha256", printed["inputs_sha256"]]
    argv += ["--mode", "publish", "--version", "1.0.1", "--out", str(out)]
    assert _run("sign_doc", argv) == 0
    checked = channel_document.check_channel_files(out, sealed=fix.sealed_of(patch))
    doc = json.loads(checked.files["version.json"])
    assert doc["yanked"] == ["0.9.0"] and doc["serial"] > 60 and "key_rotation" in doc
    assert key_calls == [1]


def test_the_command_reads_the_old_pin_from_the_live_tag(
    release_pins, tmp_path, monkeypatch, capfd
) -> None:
    """As the workflow runs it, with no reader handed in. The tag holds the old key file."""
    fix.make_checkout(tmp_path, monkeypatch, tags=())
    root = tmp_path / "checkout"
    pin = root / "src" / "decoy" / "distribution" / "release_key.pub.pem"
    pin.parent.mkdir(parents=True)
    pin.write_text(release_pins.pem(release_pins.k1), encoding="utf-8")
    fix.git(root, "add", "-A")
    fix.git(root, "commit", "-q", "-m", "pin")
    fix.git(root, "tag", "v1.0.0")
    _old, live = _first_rotation(release_pins, tmp_path, monkeypatch)
    patch = fix.make_release(
        tmp_path / "new",
        release_pins,
        version="1.0.1",
        key=release_pins.k2,
        prior=PriorChannel(60, ("0.9.0",), ""),
    )
    monkeypatch.setattr(release_net, "get", fix.public_table(live=live, live_key=release_pins.k1))
    inputs = tmp_path / "inputs"
    signer = signing.fingerprint(release_pins.pem(release_pins.k2))
    argv = ["sign-doc-inputs", *_publish_argv(tmp_path, patch, signer, inputs)]
    assert fix.pipeline.main(argv) == 0, capfd.readouterr().err
    assert (inputs / "prior" / "signer.pub.pem").read_text() == release_pins.pem(release_pins.k1)


@pytest.mark.parametrize("cell", ["no-previous-pin", "other-digest", "not-revoked"])
def test_the_dispatch_commands_apply_the_one_prior_rule(
    release_pins, tmp_path, monkeypatch, cell: str, key_calls
) -> None:
    old, live = _first_rotation(release_pins, tmp_path, monkeypatch)
    if cell == "other-digest":
        pin_rotation_prior(monkeypatch, tmp_path, live + b" ")
    signed_by = release_pins.k3 if cell == "not-revoked" else release_pins.k1
    monkeypatch.setattr(release_net, "get", fix.public_table(old, live=live, live_key=signed_by))
    previous_pin = None if cell == "no-previous-pin" else (lambda v: release_pins.pem(signed_by))
    argv = ["--mode", "resign", "--out", str(tmp_path / "inputs")]
    with pytest.raises(ValueError, match="channel_unreadable"):
        _run("sign_doc_inputs", argv, previous_pin=previous_pin)
    assert key_calls == [] and not (tmp_path / "inputs").exists()


@pytest.mark.parametrize("mode", ["resign", "rollback"])
def test_a_target_of_the_revoked_key_is_refused(
    release_pins, tmp_path, monkeypatch, mode: str, key_calls
) -> None:
    old, live = _first_rotation(release_pins, tmp_path, monkeypatch)
    sets = [old]
    if mode == "rollback":
        new = fix.make_release(tmp_path / "new", release_pins, version="1.0.1", key=release_pins.k2)
        live = fix.live_bytes(fix.sealed_of(new), age_days=20)
        sets.append(new)
    live_key = release_pins.k2 if mode == "rollback" else release_pins.k1
    monkeypatch.setattr(release_net, "get", fix.public_table(*sets, live=live, live_key=live_key))
    argv = ["--mode", mode, "--out", str(tmp_path / "inputs")]
    argv += ["--version", "1.0.0"] if mode == "rollback" else []
    with pytest.raises(StepFailed) as caught:
        _run("sign_doc_inputs", argv, previous_pin=_pin_at_tag(release_pins))
    assert caught.value.code == "rollback_key_rotated"
    assert key_calls == [] and not (tmp_path / "inputs").exists()


def test_without_a_pin_reader_a_revoked_target_is_still_refused(
    release_pins, tmp_path, monkeypatch, key_calls
) -> None:
    old, _live = _first_rotation(release_pins, tmp_path, monkeypatch)
    new = fix.make_release(tmp_path / "new", release_pins, version="1.0.1", key=release_pins.k2)
    live = fix.live_bytes(fix.sealed_of(new))
    monkeypatch.setattr(
        release_net, "get", fix.public_table(old, new, live=live, live_key=release_pins.k2)
    )
    argv = ["--mode", "rollback", "--version", "1.0.0", "--out", str(tmp_path / "inputs")]
    with pytest.raises(ValueError, match="release_inventory_mismatch"):
        _run("sign_doc_inputs", argv)
    assert key_calls == []


def test_a_publish_of_a_set_the_old_key_signed_is_refused(
    release_pins, tmp_path, monkeypatch, key_calls
) -> None:
    """The tag verifier read the old pin from the tag's own checkout."""
    patch = fix.make_release(tmp_path / "new", release_pins, version="1.0.1")
    argv = _publish_argv(
        tmp_path, patch, signing.fingerprint(release_pins.pem(release_pins.k1)), tmp_path / "in"
    )
    _old, live = _first_rotation(release_pins, tmp_path, monkeypatch)
    monkeypatch.setattr(release_net, "get", fix.public_table(live=live, live_key=release_pins.k1))
    with pytest.raises(StepFailed) as caught:
        _run("sign_doc_inputs", argv, previous_pin=_pin_at_tag(release_pins))
    assert caught.value.code == "rollback_key_rotated"
    assert key_calls == [] and not (tmp_path / "in").exists()


def test_after_a_second_rotation_a_first_epoch_target_is_refused(
    release_pins, tmp_path, monkeypatch, key_calls
) -> None:
    first, _live = _first_rotation(release_pins, tmp_path, monkeypatch)
    rotate(release_pins, tmp_path, release_pins.k3, monkeypatch, epoch=3)
    current = fix.make_release(tmp_path / "new", release_pins, version="1.0.2", key=release_pins.k3)
    live = fix.live_bytes(fix.sealed_of(current))
    monkeypatch.setattr(
        release_net, "get", fix.public_table(first, current, live=live, live_key=release_pins.k3)
    )
    argv = ["--mode", "rollback", "--version", "1.0.0", "--out", str(tmp_path / "inputs")]
    with pytest.raises(StepFailed) as caught:
        _run("sign_doc_inputs", argv, previous_pin=_pin_at_tag(release_pins))
    assert caught.value.code == "rollback_key_rotated"
    assert key_calls == []


@pytest.mark.parametrize(
    "name",
    [
        "doc-inputs.json",
        "version.json",
        "inventory.json",
        "prior/version.json",
        "prior/version.json.sig",
        "prior/signer.pub.pem",
    ],
)
def test_any_changed_file_of_an_old_key_folder_is_refused(
    release_pins, tmp_path, monkeypatch, capfd, key_calls, name: str
) -> None:
    _old, live = _first_rotation(release_pins, tmp_path, monkeypatch)
    patch = fix.make_release(tmp_path / "new", release_pins, version="1.0.1", key=release_pins.k2)
    monkeypatch.setattr(release_net, "get", fix.public_table(live=live, live_key=release_pins.k1))
    inputs = tmp_path / "inputs"
    signer = signing.fingerprint(release_pins.pem(release_pins.k2))
    argv = _publish_argv(tmp_path, patch, signer, inputs)
    capfd.readouterr()
    assert _run("sign_doc_inputs", argv, previous_pin=_pin_at_tag(release_pins)) == 0
    printed = dict(line.split("=", 1) for line in capfd.readouterr().out.splitlines())
    (inputs / name).write_bytes((inputs / name).read_bytes() + b"\n")
    argv = ["--inputs", str(inputs), "--inventory-sha256", printed["inventory_sha256"]]
    argv += ["--inputs-sha256", printed["inputs_sha256"], "--mode", "publish"]
    argv += ["--version", "1.0.1", "--out", str(tmp_path / "channel")]
    with pytest.raises(ValueError, match="release_evidence_invalid"):
        _run("sign_doc", argv)
    assert key_calls == [] and not (tmp_path / "channel").exists()
