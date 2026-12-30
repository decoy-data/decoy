"""The signed-document checks: what the test copy may differ in, what the channel serves and
what a run leaves behind. The checks themselves run against real bundles (docs/release/gates.md)."""

from __future__ import annotations

import base64
import json
import os
import signal
import ssl
import subprocess
import sys
import tempfile
import urllib.error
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
    from packaging_tools._verified_install import StepFailed

PIN = "python/lib/python3.12/site-packages/decoy/distribution/release_key.pub.pem"


def _source(
    tmp_path: Path,
    key: Ed25519PrivateKey,
    version: str = "1.0.0",
    *,
    pin: Ed25519PrivateKey | None = None,
) -> Path:
    extra = {PIN: public_pem(pin or key)}
    data = _write_bundle(tmp_path / "source", key, version, extra=extra)
    path = tmp_path / "source" / f"decoy-{version}-linux-x86_64.tar.gz"
    path.write_bytes(data)
    path.with_name(path.name + ".sig").write_text(base64.b64encode(key.sign(data)).decode("ascii"))
    return path


def _extract(tmp_path: Path, bundle: Path, name: str) -> Path:
    return installer.extract_bundle(bundle.read_bytes(), tmp_path / name)


def _contents(root: Path) -> dict[str, object]:
    return {
        p.relative_to(root).as_posix(): p.readlink() if p.is_symlink() else p.read_bytes()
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


def test_the_release_set_check_refuses_a_copy(tmp_path: Path) -> None:
    release, test = Ed25519PrivateKey.generate(), Ed25519PrivateKey.generate()
    made = channel.retrust(
        _source(tmp_path, release), trusted_pem=public_pem(release), key=test, work=tmp_path
    )
    pins = candidate.CommittedPins(public_pem(release), public_pem(release), None)
    with pytest.raises(ValueError, match="candidate_bundle_key"):
        candidate.check_pin_files(_extract(tmp_path, made.path, "check"), pins)


@pytest.mark.parametrize(
    ("broken", "code"),
    [
        ("other_key", "signed_check_input_signature"),
        ("changed_byte", "signed_check_input_signature"),
        ("no_signature", "signed_check_input_unreadable"),
        ("foreign_pin", "signed_check_foreign_pin"),
    ],
)
def test_an_input_that_does_not_verify_is_refused(tmp_path: Path, broken: str, code: str) -> None:
    release = Ed25519PrivateKey.generate()
    foreign = Ed25519PrivateKey.generate() if broken == "foreign_pin" else None
    source = _source(tmp_path, release, pin=foreign)
    trusted = release
    if broken == "other_key":
        trusted = Ed25519PrivateKey.generate()
    elif broken == "changed_byte":
        source.write_bytes(source.read_bytes() + b"x")
    elif broken == "no_signature":
        source.with_name(source.name + ".sig").unlink()
    with pytest.raises(StepFailed) as refused:
        channel.retrust(
            source, trusted_pem=public_pem(trusted), key=Ed25519PrivateKey.generate(), work=tmp_path
        )
    assert refused.value.code == code


def test_two_bundles_that_pin_different_keys_are_refused(tmp_path: Path) -> None:
    old, new = Ed25519PrivateKey.generate(), Ed25519PrivateKey.generate()
    pubkeys = []
    for name, key in (("old", old), ("new", new)):
        pubkeys.append(tmp_path / f"{name}.pem")
        pubkeys[-1].write_text(public_pem(key))
    record = tmp_path / "record.json"
    code = signed_checks.main(
        [
            "inst07",
            *("--previous", str(_source(tmp_path / "a", old, "1.0.0"))),
            *("--bundle", str(_source(tmp_path / "b", new, "2.0.0"))),
            *("--previous-pubkey", str(pubkeys[0]), "--pubkey", str(pubkeys[1])),
            *("--record", str(record)),
        ]
    )
    assert code == 2
    assert json.loads(record.read_text())["error"] == "signed_check_key_changed"


def _session(tmp_path: Path, fault: str | None):
    endpoint = channel.Endpoint(tmp_path)
    key = Ed25519PrivateKey.generate()
    return signed_checks.Session(tmp_path, endpoint, key, None, None, fault, [])


@pytest.mark.parametrize("fault", [None, "wrong-url", "first-artifact"])
def test_the_document_looks_like_a_release_document(tmp_path: Path, fault: str | None) -> None:
    release = Ed25519PrivateKey.generate()
    work = tmp_path / "work"
    work.mkdir()
    bundle = channel.retrust(
        _source(tmp_path, release),
        trusted_pem=public_pem(release),
        key=Ed25519PrivateKey.generate(),
        work=work,
    )
    session = _session(tmp_path, fault)
    session.endpoint.start()
    try:
        named = session.publish("1.0.0", 10, bundles=(bundle,))
    finally:
        session.endpoint.stop()
    endpoint = session.endpoint
    payload = vd.parse_document((endpoint.served / "cli" / "version.json").read_bytes())
    artifacts = payload["artifacts"]
    assert endpoint.download_base != endpoint.base
    assert set(candidate.release_targets()) < set(artifacts)
    assert min(artifacts) not in candidate.release_targets()
    url, signature = named
    assert url.startswith(endpoint.download_base) and signature.startswith(endpoint.download_base)
    assert bundle.path.name not in signature
    assert (endpoint.downloads / signature.removeprefix(endpoint.download_base + "/")).exists()
    entry = artifacts[bundle.target]
    if fault == "first-artifact":
        assert entry == artifacts[min(artifacts)]
    else:
        assert [entry["url"], entry["sig"]] == named
    served = endpoint.downloads / url.removeprefix(endpoint.download_base + "/")
    assert served.exists() is (fault != "wrong-url")
    assert not (endpoint.served / "releases").exists()
    assert (endpoint.downloads / "releases" / "v1.0.0" / bundle.path.name).exists()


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


def test_endpoint_serves_https_and_keeps_every_request(tmp_path: Path) -> None:
    session = _session(tmp_path, None)
    session.publish("2.0.0", 10)
    session.endpoint.start()
    try:
        context = ssl.create_default_context(cafile=str(session.endpoint.trust_file))
        url = f"{session.endpoint.base}/cli/version.json"
        with urllib.request.urlopen(url, context=context) as response:
            assert vd.parse_document(response.read())["latest"] == "2.0.0"
        post = urllib.request.Request(url, data=b"x", method="POST")
        with pytest.raises(urllib.error.HTTPError):
            urllib.request.urlopen(post, context=context)
    finally:
        session.endpoint.stop()
    assert [(r.line, r.status) for r in session.endpoint.requests] == [
        ("GET /cli/version.json HTTP/1.1", 200),
        ("POST /cli/version.json HTTP/1.1", 501),
    ]
    assert session.endpoint.bundles_asked(0) == []
    assert b"PRIVATE KEY" not in session.endpoint.trust_file.read_bytes()
    assert not (tmp_path / "server.pem").exists()


_BARE = [
    ("Host", "127.0.0.1:5"),
    ("User-Agent", "decoy-update-check"),
    ("Accept-Encoding", "identity"),
    ("Connection", "close"),
]
_LINE = "GET /cli/version.json HTTP/1.1"


@pytest.mark.parametrize(
    ("requests", "bare"),
    [
        ([(_LINE, _BARE)], True),
        ([(_LINE, _BARE), (_LINE, _BARE)], False),
        ([], False),
        ([(_LINE.replace("GET", "POST"), _BARE)], False),
        ([(_LINE.replace(".json", ".json?id=1"), _BARE)], False),
        ([(_LINE, [*_BARE, ("Authorization", "secret")])], False),
        ([(_LINE, [*_BARE, _BARE[1]])], False),
        ([(_LINE, [("Host", "elsewhere:5"), *_BARE[1:]])], False),
        ([(_LINE, [*_BARE[:2], ("Accept-Encoding", "gzip"), _BARE[3]])], False),
    ],
)
def test_the_notice_request_contract(requests: list, bare: bool) -> None:
    seen = [channel.Request(line, headers, "https://127.0.0.1:5") for line, headers in requests]
    assert signed_checks.bare_request(seen, 5) is bare


@pytest.mark.parametrize("asked", [["/signed/b", "/signed/b.sig"], ["/releases/v2/b"], []])
def test_an_upgrade_must_use_the_urls_of_the_document(
    tmp_path: Path, monkeypatch, asked: list[str]
) -> None:
    session = _session(tmp_path, None)

    class Upgraded:
        def decoy(self, *args: str, **how: object) -> subprocess.CompletedProcess:
            session.endpoint.requests.extend(
                channel.Request(f"GET {path} HTTP/1.1", [], "") for path in asked
            )
            return subprocess.CompletedProcess(args, 0, "", "")

    monkeypatch.setattr(session, "active", lambda *args: None)
    expected = ["/signed/b", "/signed/b.sig"]
    if asked == expected:
        session.upgraded(Upgraded(), "upgrade", "2", expected)
        return
    with pytest.raises(signed_checks.CheckFailed):
        session.upgraded(Upgraded(), "upgrade", "2", expected)
    assert session.steps[-1]["reason"] == "other_bundle_requests"


def test_a_terminal_run_sees_two_terminals(tmp_path: Path) -> None:
    code = (
        "import sys; print('out', sys.stdout.isatty(), sys.stdin.isatty());"
        "print('err', sys.stderr.isatty(), file=sys.stderr); sys.exit(3)"
    )
    ran = channel.run_in_terminal([sys.executable, "-c", code], env=dict(os.environ), cwd=tmp_path)
    assert (ran.returncode, ran.stdout, ran.stderr) == (3, "out True True\n", "err True\n")


def test_the_machine_passes_nothing_of_the_caller_on(tmp_path: Path, monkeypatch) -> None:
    for name in ("CI", "DECOY_NO_UPDATE_CHECK", "DECOY_RELEASE_PUBKEY_FILE", "HTTPS_PROXY"):
        monkeypatch.setenv(name, "1")
    machine = channel.Machine(tmp_path / "m", channel.Endpoint(tmp_path))
    env = machine.env()
    assert not {"CI", "DECOY_NO_UPDATE_CHECK", "DECOY_RELEASE_PUBKEY_FILE", "HTTPS_PROXY"} & set(
        env
    )
    assert env["HOME"].startswith(str(tmp_path))
    assert "DECOY_BUNDLE_BASE" not in env
    assert env["no_proxy"] == env["NO_PROXY"] == "127.0.0.1"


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
    assert (written["result"], written["error"]) == ("fail", "signed_check_input_signature")
    assert written["test_pin"] is True
    assert "PRIVATE KEY" not in record.read_text()


def test_a_fault_of_another_check_is_refused(tmp_path: Path) -> None:
    with pytest.raises(SystemExit) as stopped:
        signed_checks.main(
            ["inst07", "--bundle", "a", "--previous", "b", "--fault", "not-withdrawn"]
        )
    assert stopped.value.code == 2


def test_a_failed_step_keeps_no_child_output(tmp_path: Path) -> None:
    session = _session(tmp_path, None)
    session.expect("first", True, "not_kept")
    ran = subprocess.CompletedProcess(["decoy"], 3, "token=abc", "Authorization: abc")
    with pytest.raises(signed_checks.CheckFailed):
        session.expect("second", False, "why", ran=ran, count=2)
    assert session.steps == [
        {"name": "first", "result": "pass"},
        {"name": "second", "result": "fail", "reason": "why", "exit": 3, "count": 2},
    ]


@pytest.mark.parametrize("taken", ["file", "link_to_input", "dangling_link", "no_folder"])
def test_the_record_may_not_replace_anything(tmp_path: Path, taken: str) -> None:
    source = _source(tmp_path, Ed25519PrivateKey.generate())
    before = source.read_bytes()
    record = tmp_path / "record.json"
    if taken == "file":
        record.write_text("an earlier record")
    elif taken == "link_to_input":
        record.symlink_to(source)
    elif taken == "dangling_link":
        record.symlink_to(tmp_path / "nowhere")
    else:
        record = tmp_path / "missing" / "record.json"
    code = signed_checks.main(
        [
            *("inst09", "--bundle", str(source), "--previous", str(source)),
            *("--record", str(record)),
        ]
    )
    assert code == 2
    assert source.read_bytes() == before
    assert not (tmp_path / "nowhere").exists()
    if taken == "file":
        assert record.read_text() == "an earlier record"


def test_the_record_is_readable_by_its_owner_only(tmp_path: Path) -> None:
    record = tmp_path / "record.json"
    source = _source(tmp_path, Ed25519PrivateKey.generate())
    signed_checks.main(
        ["inst09", "--bundle", str(source), "--previous", str(source), "--record", str(record)]
    )
    assert record.stat().st_mode & 0o777 == 0o600
