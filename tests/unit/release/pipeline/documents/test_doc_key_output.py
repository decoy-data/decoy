"""AT-K3: `sign-doc` makes no network call, hands its key to no child and writes it nowhere. A
refusal and a no-op load no key."""

from __future__ import annotations

import base64
import socket
import subprocess
import tempfile

import pytest
from cryptography.hazmat.primitives import serialization
from packaging_tools import release_net
from tests.unit.release._sign_fixture import private_pem
from tests.unit.release.pipeline.documents import _doc_fixture as fix

from decoy.distribution import signing


def _secrets(key) -> list[str]:
    openssh = key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.OpenSSH,
        serialization.NoEncryption(),
    ).decode()
    seed = key.private_bytes_raw()
    body = lambda text: [ln for ln in text.splitlines() if ln and "-----" not in ln]  # noqa: E731
    return [*body(private_pem(key)), *body(openssh), seed.hex(), base64.b64encode(seed).decode()]


class Offline:
    """Every way out is a failure, and every child is recorded with its environment."""

    def __init__(self, monkeypatch) -> None:
        self.children: list[dict[str, str] | None] = []
        self.network: list[str] = []
        real_run = subprocess.run

        def run(argv, *args, **kwargs):
            self.children.append(kwargs.get("env"))
            return real_run(argv, *args, **kwargs)

        def refuse(*args, **kwargs):
            self.network.append("opened")
            raise AssertionError("network")

        monkeypatch.setattr(subprocess, "run", run)
        monkeypatch.setattr(socket, "socket", refuse)
        monkeypatch.setattr(socket, "create_connection", refuse)
        monkeypatch.setattr(release_net, "get", refuse)
        monkeypatch.setattr(release_net, "get_json", refuse)


@pytest.mark.parametrize("cell", ["publish", "resign", "rollback", "refused", "no-op"])
def test_sign_doc_is_offline_and_leaks_no_key(
    release_pins, tmp_path, monkeypatch, capfd, cell: str
) -> None:
    old = fix.make_release(tmp_path / "old", release_pins)
    new = fix.make_release(tmp_path / "new", release_pins, version="1.0.1")
    mode = cell if cell in ("publish", "resign", "rollback") else "resign"
    version = {"publish": "1.0.1", "resign": "1.0.1", "rollback": "1.0.0"}[mode]
    target = old if mode == "rollback" else new
    live_source = old if mode == "publish" else new
    age = 1 if cell == "no-op" else 20
    fields = {"artifacts": {}} if cell == "refused" else {}
    live = fix.live_bytes(fix.sealed_of(live_source), age_days=age, **fields)
    inventory, _ = fix.inventory_of(target, tmp_path / "verified.json")
    inputs, out = tmp_path / "inputs", tmp_path / "channel"
    digest, folder = fix.raw_doc_inputs(
        inputs,
        mode=mode,
        version=version,
        signer=signing.fingerprint(release_pins.pem(release_pins.k1)),
        live=fix.live_of(live, release_pins.k1),
        sealed=fix.sealed_of(target),
        inventory=inventory,
        current=fix.sealed_of(new) if mode == "rollback" else None,
    )
    calls: list[int] = []
    real = fix.rel_key.release_key
    monkeypatch.setattr(fix.rel_key, "release_key", lambda: (calls.append(1), real())[1])
    monkeypatch.setenv("DECOY_RELEASE_KEY_PEM", private_pem(release_pins.k1))
    monkeypatch.delenv("DECOY_RELEASE_KEY_FILE", raising=False)
    private_tmp = tmp_path / "private-tmp"
    private_tmp.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(private_tmp))
    capfd.readouterr()
    offline = Offline(monkeypatch)
    argv = ["sign-doc", "--inputs", str(inputs), "--inventory-sha256", digest, "--mode", mode]
    argv += ["--inputs-sha256", folder]
    argv += ["--out", str(out)] + ([] if mode == "resign" else ["--version", version])
    status = fix.pipeline.main(argv)
    seen = capfd.readouterr()
    signs = cell in ("publish", "resign", "rollback")
    assert status == (1 if cell == "refused" else 0), seen.err
    assert offline.network == []
    assert calls == ([1] if signs else [])
    assert out.exists() is signs
    if signs:
        assert offline.children, "ssh-keygen signs and verifies in a child"
    for env in offline.children:
        assert env is not None, "a child must not inherit the caller's environment"
        assert "DECOY_RELEASE_KEY_PEM" not in env
        assert not [s for s in _secrets(release_pins.k1) if s in "\n".join(env.values())]
    text = seen.out + seen.err
    for root in (inputs, out, private_tmp):
        text += fix.tree_text(root) if root.exists() else ""
    assert not [s for s in _secrets(release_pins.k1) if s in text]
    assert list(private_tmp.iterdir()) == []
