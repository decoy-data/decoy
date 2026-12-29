"""The signed-document checks: what the test copy may differ in, what the channel serves and
what a run leaves behind. The checks themselves run against real bundles (docs/release/gates.md)."""

from __future__ import annotations

import base64
import json
import os
import signal
import ssl
import sys
import tempfile
import urllib.request
from pathlib import Path

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from tests.conftest import public_pem
from tests.unit.distribution._channel import _write_bundle

from decoy.distribution import installer, verify_extracted
from decoy.distribution import version_document as vd

pytestmark = pytest.mark.skipif(sys.platform.startswith("win"), reason="the checks are POSIX only")

if not sys.platform.startswith("win"):
    from packaging_tools import _test_channel as channel
    from packaging_tools import candidate, signed_checks

PIN = "python/lib/python3.12/site-packages/decoy/distribution/release_key.pub.pem"


def _source(tmp_path: Path, key: Ed25519PrivateKey, version: str = "1.0.0") -> Path:
    data = _write_bundle(tmp_path / "source", key, version, extra={PIN: public_pem(key)})
    path = tmp_path / "source" / f"decoy-{version}-linux-x86_64.tar.gz"
    path.write_bytes(data)
    path.with_name(path.name + ".sig").write_text(base64.b64encode(key.sign(data)).decode("ascii"))
    return path


def _extract(tmp_path: Path, bundle: Path, name: str) -> Path:
    return installer.extract_bundle(bundle.read_bytes(), tmp_path / name)


def _contents(root: Path) -> dict[str, object]:
    return {
        p.relative_to(root).as_posix(): os.readlink(p) if p.is_symlink() else p.read_bytes()
        for p in root.rglob("*")
        if p.is_symlink() or p.is_file()
    }


def test_copy_differs_only_in_the_pinned_key(tmp_path: Path) -> None:
    release, test = Ed25519PrivateKey.generate(), Ed25519PrivateKey.generate()
    source = _source(tmp_path, release)
    before = source.read_bytes()
    work = tmp_path / "work"
    work.mkdir()

    made = channel.retrust(source, trusted_pem=public_pem(release), key=test, work=work)

    old, new = _extract(tmp_path, source, "old"), _extract(tmp_path, made.path, "new")
    a, b = _contents(old), _contents(new)
    assert {name for name in a.keys() | b.keys() if a.get(name) != b.get(name)} == {
        PIN,
        "manifest.json",
        "manifest.json.sig",
    }
    assert b[PIN] == public_pem(test).encode()
    assert verify_extracted.verify_extracted(new, expected_public_pem=public_pem(test)) == []
    assert verify_extracted.verify_extracted(new, expected_public_pem=public_pem(release))
    assert source.read_bytes() == before
    assert made.version == "1.0.0"
    assert made.record()["signed_by"] == made.source_pin


def test_the_release_set_check_refuses_a_copy(tmp_path: Path) -> None:
    release, test = Ed25519PrivateKey.generate(), Ed25519PrivateKey.generate()
    made = channel.retrust(
        _source(tmp_path, release), trusted_pem=public_pem(release), key=test, work=tmp_path
    )
    pins = candidate.CommittedPins(public_pem(release), public_pem(release), None)
    with pytest.raises(ValueError, match="candidate_bundle_key"):
        candidate.check_pin_files(_extract(tmp_path, made.path, "check"), pins)


@pytest.mark.parametrize("broken", ["other_key", "changed_byte", "no_signature"])
def test_an_input_that_does_not_verify_is_refused(tmp_path: Path, broken: str) -> None:
    release = Ed25519PrivateKey.generate()
    source = _source(tmp_path, release)
    trusted = release
    if broken == "other_key":
        trusted = Ed25519PrivateKey.generate()
    elif broken == "changed_byte":
        source.write_bytes(source.read_bytes() + b"x")
    else:
        source.with_name(source.name + ".sig").unlink()
    with pytest.raises(channel.Unusable):
        channel.retrust(
            source, trusted_pem=public_pem(trusted), key=Ed25519PrivateKey.generate(), work=tmp_path
        )


def _session(tmp_path: Path, fault: str | None):
    endpoint = channel.Endpoint(tmp_path)
    key = Ed25519PrivateKey.generate()
    return signed_checks.Session(tmp_path, endpoint, key, None, None, fault, [])


@pytest.mark.parametrize("fault", [None, "bad-signature", "expired", "withdrawn"])
def test_published_document_carries_the_fault(tmp_path: Path, fault: str | None) -> None:
    session = _session(tmp_path, fault)
    session.publish("2.0.0", 10, yanked=("1.0.0",))
    path = session.endpoint.served / "cli" / "version.json"
    data = path.read_bytes()
    signature = path.with_name("version.json.sig").read_text().strip()
    payload = vd.parse_document(data)

    signed = vd.verify_document(data, signature, expected_public_pem=public_pem(session.key))
    assert signed is (fault != "bad-signature")
    assert payload["serial"] == 10
    assert "key_rotation" not in payload
    assert vd.is_yanked(payload, "1.0.0")
    assert vd.is_yanked(payload, "2.0.0") is (fault == "withdrawn")
    if fault == "expired":
        with pytest.raises(ValueError, match="expired"):
            vd.check_fresh(payload)
    else:
        vd.check_fresh(payload)


def test_endpoint_serves_https_and_keeps_the_request(tmp_path: Path) -> None:
    session = _session(tmp_path, None)
    session.publish("2.0.0", 10)
    session.endpoint.start()
    try:
        context = ssl.create_default_context(cafile=str(session.endpoint.trust_file))
        url = f"{session.endpoint.base}/cli/version.json"
        with urllib.request.urlopen(url, context=context) as response:
            assert vd.parse_document(response.read())["latest"] == "2.0.0"
    finally:
        session.endpoint.stop()
    assert [path for path, _ in session.endpoint.requests] == ["/cli/version.json"]
    assert b"PRIVATE KEY" not in session.endpoint.trust_file.read_bytes()
    assert not (tmp_path / "server.pem").exists()


def test_a_terminal_run_sees_two_terminals(tmp_path: Path) -> None:
    code = (
        "import sys; print('out', sys.stdout.isatty(), sys.stdin.isatty());"
        "print('err', sys.stderr.isatty(), file=sys.stderr); sys.exit(3)"
    )
    ran = channel.run_in_terminal([sys.executable, "-c", code], env=dict(os.environ), cwd=tmp_path)
    assert (ran.code, ran.out, ran.err) == (3, "out True True\n", "err True\n")


def test_the_machine_passes_nothing_of_the_caller_on(tmp_path: Path, monkeypatch) -> None:
    for name in ("CI", "DECOY_NO_UPDATE_CHECK", "DECOY_RELEASE_PUBKEY_FILE", "HTTPS_PROXY"):
        monkeypatch.setenv(name, "1")
    machine = channel.Machine(tmp_path / "m", channel.Endpoint(tmp_path))
    env = machine.env()
    assert not {"CI", "DECOY_NO_UPDATE_CHECK", "DECOY_RELEASE_PUBKEY_FILE", "HTTPS_PROXY"} & set(
        env
    )
    assert env["HOME"].startswith(str(tmp_path))


@pytest.mark.parametrize("how", ["error", "interrupt", "terminate"])
def test_the_run_folder_is_gone_after_any_exit(how: str) -> None:
    before = tempfile.tempdir
    handler = signal.getsignal(signal.SIGTERM)
    seen: list[Path] = []
    expected = RuntimeError if how == "error" else KeyboardInterrupt
    with pytest.raises(expected), signed_checks.run_folder() as root:
        seen.append(root)
        # What `sign_release.sshsig_file` does with the key it writes.
        assert Path(tempfile.mkdtemp()).is_relative_to(root)
        if how == "error":
            raise RuntimeError
        if how == "interrupt":
            raise KeyboardInterrupt
        os.kill(os.getpid(), signal.SIGTERM)
    assert not seen[0].exists()
    assert tempfile.tempdir == before
    assert signal.getsignal(signal.SIGTERM) == handler


def test_an_unusable_input_is_recorded(tmp_path: Path) -> None:
    release = Ed25519PrivateKey.generate()
    pubkey = tmp_path / "pub.pem"
    pubkey.write_text(public_pem(Ed25519PrivateKey.generate()))
    source = _source(tmp_path, release)
    record = tmp_path / "record.json"
    code = signed_checks.main(
        [
            *("inst09", "--bundle", str(source), "--previous", str(source)),
            *("--previous-pubkey", str(pubkey), "--record", str(record)),
        ]
    )
    written = json.loads(record.read_text())
    assert code == 2
    assert (written["result"], written["error"]) == ("fail", "input_signature_invalid")
    assert written["test_pin"] is True
    assert "PRIVATE KEY" not in record.read_text()


def test_a_fault_of_another_check_is_refused(tmp_path: Path) -> None:
    with pytest.raises(SystemExit) as stopped:
        signed_checks.main(
            ["inst07", "--bundle", "a", "--previous", "b", "--fault", "not-withdrawn"]
        )
    assert stopped.value.code == 2


def test_a_failed_step_stops_the_check(tmp_path: Path) -> None:
    session = _session(tmp_path, None)
    session.expect("first", True, "not kept")
    with pytest.raises(signed_checks.CheckFailed):
        session.expect("second", False, "why")
    assert session.steps == [
        {"name": "first", "result": "pass", "detail": ""},
        {"name": "second", "result": "fail", "detail": "why"},
    ]
