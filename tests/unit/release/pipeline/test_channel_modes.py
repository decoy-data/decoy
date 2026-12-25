"""AT-V1: the publish, re-sign and rollback documents, and the commands that sign them."""

from __future__ import annotations

import datetime as dt
import json
from pathlib import Path

import pytest
from packaging_tools import channel_document, release_net
from packaging_tools.verified_install import StepFailed
from tests.unit.release._sign_fixture import private_pem
from tests.unit.release.pipeline import _doc_fixture as fix
from tests.unit.release.pipeline._channel_fixture import NOW, document, refusal

from decoy.distribution import signing
from decoy.distribution import version_document as vd

EPOCH = int(NOW.timestamp())
ARTIFACTS = {"linux-x86_64": {"url": "https://a.test/b", "sha256": "0" * 64, "sig": "s"}}
OTHER = {"linux-x86_64": {"url": "https://a.test/c", "sha256": "1" * 64, "sig": "s"}}


def _sealed(latest: str, **over) -> bytes:
    return document(latest=latest, serial=7, artifacts=ARTIFACTS, **over)


def _live(release_pins, latest: str, *, serial: int = 100, **over):
    data = document(latest=latest, serial=serial, **({"artifacts": ARTIFACTS} | over))
    return fix.live_of(data, release_pins.k1)


@pytest.mark.parametrize(
    ("prior", "expected"),
    [(EPOCH - 500, EPOCH), (EPOCH, EPOCH + 1), (EPOCH + 500, EPOCH + 501)],
    ids=["past", "equal-now", "future"],
)
@pytest.mark.parametrize("mode", ["publish", "resign", "rollback"])
def test_the_serial_rises(release_pins, mode: str, prior: int, expected: int) -> None:
    live = _live(release_pins, "1.0.1", serial=prior)
    sealed = {"publish": "1.0.2", "resign": "1.0.1", "rollback": "1.0.0"}[mode]
    built = fix.rel_version.next_document(mode, live=live, sealed=_sealed(sealed), now=NOW)
    assert json.loads(built)["serial"] == expected


def test_publish_takes_the_release_from_the_sealed_document(release_pins) -> None:
    live = _live(release_pins, "1.0.1", artifacts=OTHER, yanked=("0.9.0",), message="keep me")
    sealed = _sealed("1.0.2", min_supported="0.5.0", message="stale", yanked=("9.9.9",))
    doc = json.loads(fix.rel_version.publish_document(live, sealed, now=NOW))
    assert (doc["latest"], doc["min_supported"], doc["artifacts"]) == ("1.0.2", "0.5.0", ARTIFACTS)
    assert (doc["yanked"], doc["message"]) == (["0.9.0"], "keep me")
    assert doc["generated"] == NOW.strftime(vd.TIME_FORMAT)
    assert doc["expires"] == (NOW + dt.timedelta(days=30)).strftime(vd.TIME_FORMAT)


def test_the_first_publish_has_no_live_document() -> None:
    doc = json.loads(fix.rel_version.publish_document(None, _sealed("1.0.0"), now=NOW))
    assert (doc["serial"], doc["yanked"], doc["message"]) == (EPOCH, [], "")
    assert doc["latest"] == "1.0.0"


def test_resign_keeps_the_release_and_renews_the_dates(release_pins) -> None:
    live = _live(release_pins, "1.0.1", yanked=("0.9.0",), message="m", age_days=20)
    doc = json.loads(fix.rel_version.resign_document(live, now=NOW))
    before = json.loads(live.document)
    for field in ("latest", "min_supported", "artifacts", "yanked", "message"):
        assert doc[field] == before[field], field
    assert doc["serial"] > before["serial"]
    assert doc["generated"] > before["generated"] and doc["expires"] > before["expires"]


def test_a_renewed_document_can_be_renewed_again(release_pins) -> None:
    """The live document differs from the sealed one in `serial`, `generated` and `expires`
    after its first renewal. That is not a mismatch."""
    sealed = _sealed("1.0.0")
    first = fix.rel_version.next_document(
        "resign",
        live=_live(release_pins, "1.0.0", age_days=20),
        sealed=sealed,
        now=NOW - dt.timedelta(days=15),
    )
    renewed = fix.live_of(first, release_pins.k1)
    assert renewed.document != sealed
    again = fix.rel_version.next_document("resign", live=renewed, sealed=sealed, now=NOW)
    assert json.loads(again)["serial"] > json.loads(first)["serial"]


def test_rollback_takes_the_target_and_yanks_the_version_being_left(release_pins) -> None:
    live = _live(release_pins, "1.0.2", artifacts=OTHER, yanked=("0.9.0",), message="m")
    doc = json.loads(fix.rel_version.rollback_document(live, _sealed("1.0.1"), now=NOW))
    assert (doc["latest"], doc["artifacts"]) == ("1.0.1", ARTIFACTS)
    assert doc["yanked"] == ["0.9.0", "1.0.2"]
    assert doc["message"] == "m"


def _refuses(mode: str, live, sealed: bytes, code: str) -> None:
    with pytest.raises((StepFailed, ValueError)) as caught:
        fix.rel_version.next_document(mode, live=live, sealed=sealed, now=NOW)
    refusal(caught.value, code)


@pytest.mark.parametrize("version", ["1.0.2rc1", "1.1.0rc2"])
def test_publish_refuses_a_pre_release(release_pins, version: str) -> None:
    live = _live(release_pins, "1.0.1")
    _refuses("publish", live, _sealed(version), "publish_prerelease_refused")


@pytest.mark.parametrize(
    ("version", "yanked"),
    [("1.0.1", ()), ("1.0.0", ()), ("1.0.3", ("1.0.3",))],
    ids=["same", "older", "yanked"],
)
def test_publish_refuses_a_version(release_pins, version: str, yanked: tuple) -> None:
    live = _live(release_pins, "1.0.1", yanked=yanked)
    _refuses("publish", live, _sealed(version), "publish_version_refused")


@pytest.mark.parametrize(
    "edit",
    [{"latest": "1.0.2"}, {"min_supported": "0.0.1"}, {"artifacts": OTHER}],
    ids=["latest", "floor", "artifacts"],
)
def test_resign_refuses_another_release_than_the_target(release_pins, edit: dict) -> None:
    live = _live(release_pins, **({"latest": "1.0.1"} | edit))
    _refuses("resign", live, _sealed("1.0.1"), "channel_document_mismatch")


@pytest.mark.parametrize(
    ("target", "live_over"),
    [
        ("1.0.0", {"yanked": ("1.0.0",)}),
        ("1.0.0", {"min_supported": "1.0.1"}),
        ("1.0.2", {}),
        ("1.0.3", {}),
        ("1.0.1rc1", {}),
    ],
    ids=["yanked", "below-floor", "current", "newer", "pre-release"],
)
def test_rollback_refuses(release_pins, target: str, live_over: dict) -> None:
    live = _live(release_pins, "1.0.2", **live_over)
    _refuses("rollback", live, _sealed(target), "rollback_refused")


@pytest.mark.parametrize("mode", ["resign", "rollback"])
def test_resign_and_rollback_need_a_live_document(mode: str) -> None:
    _refuses(mode, None, _sealed("1.0.0"), "channel_unreadable")


@pytest.mark.parametrize(
    ("left", "due"),
    [
        (dt.timedelta(days=16), True),
        (dt.timedelta(days=17), False),
        (dt.timedelta(days=18), False),
        (dt.timedelta(days=17, seconds=-1), True),
        (dt.timedelta(days=-1), True),
    ],
    ids=["16", "17", "18", "one-second-under-17", "expired"],
)
def test_resign_is_due_under_17_days(release_pins, left: dt.timedelta, due: bool) -> None:
    live = _live(release_pins, "1.0.0")
    expires = NOW + dt.timedelta(days=30)
    assert fix.rel_version.resign_due(live, now=expires - left) is due


# ---------------------------------------------------------------- the commands


@pytest.fixture
def channel(release_pins, tmp_path, monkeypatch):
    """Two published releases, 1.0.0 and 1.0.1, and a key counter."""
    old = fix.make_release(tmp_path / "old", release_pins, version="1.0.0")
    new = fix.make_release(tmp_path / "new", release_pins, version="1.0.1")
    calls: list[int] = []
    real = fix.rel_key.release_key

    def counted():
        calls.append(1)
        return real()

    monkeypatch.setattr(fix.rel_key, "release_key", counted)
    monkeypatch.setenv("DECOY_RELEASE_KEY_PEM", private_pem(release_pins.k1))
    monkeypatch.delenv("DECOY_RELEASE_KEY_FILE", raising=False)
    return old, new, calls


def _inputs_command(monkeypatch, pins, fx_sets, live: bytes | None, argv: list[str]) -> int:
    table = fix.public_table(*fx_sets, live=live, live_key=pins.k1)
    monkeypatch.setattr(release_net, "get", table)
    return fix.pipeline.main(["sign-doc-inputs", *argv])


def _outputs(capfd) -> dict[str, str]:
    return dict(line.split("=", 1) for line in capfd.readouterr().out.splitlines())


def _sign(inputs: Path, digest: str, out: Path, mode: str, version: str | None = None) -> int:
    argv = ["sign-doc", "--inputs", str(inputs), "--inventory-sha256", digest]
    argv += ["--mode", mode, "--out", str(out)]
    return fix.pipeline.main(argv + (["--version", version] if version else []))


def _publish_argv(tmp_path: Path, pins, fx, inputs: Path) -> list[str]:
    _, digest = fix.inventory_of(fx, tmp_path / "verified.json")
    argv = ["--mode", "publish", "--version", fx.version, "--out", str(inputs)]
    argv += ["--inventory", str(tmp_path / "verified.json"), "--inventory-sha256", digest]
    signer = signing.fingerprint(pins.pem(pins.k1))
    return [*argv, "--sealed", str(fx.path("version.json")), "--signer", signer]


@pytest.mark.parametrize(
    ("mode", "live_version", "latest", "yanked"),
    [
        ("publish", "1.0.0", "1.0.1", []),
        ("resign", "1.0.1", "1.0.1", []),
        ("rollback", "1.0.1", "1.0.0", ["1.0.1"]),
    ],
)
def test_each_mode_signs_the_four_files(
    release_pins, channel, tmp_path, monkeypatch, capfd, mode, live_version, latest, yanked
) -> None:
    old, new, calls = channel
    source = {"1.0.0": old, "1.0.1": new}[live_version]
    live = fix.live_bytes(fix.sealed_of(source), age_days=20)
    inputs, out = tmp_path / "inputs", tmp_path / "channel"
    if mode == "publish":
        argv = _publish_argv(tmp_path, release_pins, new, inputs)
    else:
        argv = ["--mode", mode, "--out", str(inputs)]
        argv += ["--version", "1.0.0"] if mode == "rollback" else []
    assert _inputs_command(monkeypatch, release_pins, (old, new), live, argv) == 0
    printed = _outputs(capfd)
    assert printed["changed"] == "true" and set(printed) == {"changed", "inventory_sha256"}
    assert calls == []
    version = {"publish": "1.0.1", "resign": None, "rollback": "1.0.0"}[mode]
    assert _sign(inputs, printed["inventory_sha256"], out, mode, version) == 0
    assert capfd.readouterr().out == "changed=true\n"
    assert calls == [1]
    assert sorted(p.name for p in out.iterdir()) == [
        "version.json",
        "version.json.sha256",
        "version.json.sig",
        "version.json.sshsig",
    ]
    sealed = fix.sealed_of({"1.0.0": old, "1.0.1": new}[latest])
    checked = channel_document.check_channel_files(out, sealed=sealed)
    doc = json.loads(checked.files["version.json"])
    assert (doc["latest"], doc["yanked"]) == (latest, yanked)
    assert doc["serial"] > json.loads(live)["serial"]


def test_a_resign_that_is_not_due_writes_changed_false(
    release_pins, channel, tmp_path, monkeypatch, capfd
) -> None:
    _old, new, calls = channel
    live = fix.live_bytes(fix.sealed_of(new), age_days=12)
    inputs, out = tmp_path / "inputs", tmp_path / "channel"
    argv = ["--mode", "resign", "--out", str(inputs)]
    assert _inputs_command(monkeypatch, release_pins, (new,), live, argv) == 0
    printed = _outputs(capfd)
    assert printed["changed"] == "false"
    assert _sign(inputs, printed["inventory_sha256"], out, "resign") == 0
    assert capfd.readouterr().out == "changed=false\n"
    assert calls == [] and not out.exists()


@pytest.mark.parametrize(
    ("mode", "version", "live_over", "code"),
    [
        ("publish", "1.0.1", {"latest": "1.0.1"}, "publish_version_refused"),
        ("publish", "1.0.1", {"yanked": ("1.0.1",)}, "publish_version_refused"),
        ("resign", "1.0.1", {"artifacts": OTHER}, "channel_document_mismatch"),
        ("rollback", "1.0.0", {"yanked": ("1.0.0",)}, "rollback_refused"),
        ("rollback", "1.0.0", {"min_supported": "1.0.1"}, "rollback_refused"),
    ],
    ids=["not-newer", "yanked-publish", "mismatch", "yanked-target", "below-floor"],
)
def test_a_refused_mode_loads_no_key(
    release_pins, channel, tmp_path, capfd, mode: str, version: str, live_over: dict, code: str
) -> None:
    """`sign-doc` refuses by itself: the folder here was not made by `sign-doc-inputs`."""
    old, new, calls = channel
    target = {"1.0.0": old, "1.0.1": new}[version]
    live_over = dict(live_over)
    yanked = live_over.pop("yanked", ())
    live_latest = "1.0.0" if mode == "publish" else "1.0.1"
    data = fix.live_bytes(
        fix.sealed_of(new), yanked=yanked, age_days=20, **({"latest": live_latest} | live_over)
    )
    inventory, _ = fix.inventory_of(target, tmp_path / "verified.json")
    inputs, out = tmp_path / "inputs", tmp_path / "channel"
    digest = fix.raw_doc_inputs(
        inputs,
        mode=mode,
        version=version,
        signer=signing.fingerprint(release_pins.pem(release_pins.k1)),
        live=fix.live_of(data, release_pins.k1),
        sealed=fix.sealed_of(target),
        inventory=inventory,
    )
    assert _sign(inputs, digest, out, mode, None if mode == "resign" else version) == 1
    assert capfd.readouterr().err == f"release_pipeline: {code}\n"
    assert calls == [] and not out.exists()


@pytest.mark.parametrize(
    ("over", "code"),
    [
        ({"mode": "rollback"}, "release_evidence_invalid"),
        ({"version": "1.0.0"}, "release_evidence_invalid"),
        ({"version": None}, "release_evidence_invalid"),
        ({"digest": "0" * 64}, "release_inventory_mismatch"),
        ({"sealed": b"other"}, "release_inventory_mismatch"),
        ({"signer": "0" * 64}, "rollback_key_rotated"),
        ({"extra": True}, "release_evidence_invalid"),
        ({"out": True}, "release_evidence_invalid"),
    ],
    ids=["mode", "version", "no-version", "digest", "sealed", "signer", "extra-file", "old-out"],
)
def test_sign_doc_refuses_substituted_inputs(
    release_pins, channel, tmp_path, monkeypatch, capfd, over: dict, code: str
) -> None:
    old, new, calls = channel
    live = fix.live_bytes(fix.sealed_of(old))
    inputs, out = tmp_path / "inputs", tmp_path / "channel"
    argv = _publish_argv(tmp_path, release_pins, new, inputs)
    assert _inputs_command(monkeypatch, release_pins, (new,), live, argv) == 0
    digest = _outputs(capfd)["inventory_sha256"]
    if "sealed" in over:
        (inputs / "version.json").write_bytes(fix.sealed_of(old))
    if "signer" in over:
        head = json.loads((inputs / "doc-inputs.json").read_bytes()) | {"signer": over["signer"]}
        (inputs / "doc-inputs.json").write_bytes(signing.canonical_bytes(head))
    if "extra" in over:
        (inputs / "candidate.json").write_bytes(b"{}")
    if "out" in over:
        out.mkdir()
    mode = over.get("mode", "publish")
    version = over.get("version", "1.0.1")
    assert _sign(inputs, over.get("digest", digest), out, mode, version) == 1
    assert capfd.readouterr().err == f"release_pipeline: {code}\n"
    assert calls == [] and not (out.exists() and list(out.iterdir()))


@pytest.mark.parametrize(
    ("cell", "code"),
    [
        ("another-release", "release_inventory_mismatch"),
        ("signer", "rollback_key_rotated"),
        ("sealed", "release_inventory_mismatch"),
        ("digest", "release_inventory_mismatch"),
        ("no-live", "channel_unreadable"),
        ("not-newer", "publish_version_refused"),
        ("no-inventory", "release_evidence_invalid"),
        ("resign-with-version", "release_evidence_invalid"),
        ("rollback-without-version", "release_evidence_invalid"),
        ("bad-version", "version_chain_mismatch"),
    ],
)
def test_sign_doc_inputs_refuses_and_writes_nothing(
    release_pins, channel, tmp_path, monkeypatch, capfd, cell: str, code: str
) -> None:
    old, new, calls = channel
    inputs = tmp_path / "inputs"
    live: bytes | None = fix.live_bytes(fix.sealed_of(old))
    argv = _publish_argv(tmp_path, release_pins, new, inputs)
    where = {flag: argv.index(flag) + 1 for flag in argv[::2]}
    if cell == "another-release":
        argv[where["--version"]] = "1.0.2"
    elif cell == "signer":
        argv[where["--signer"]] = "0" * 64
    elif cell == "sealed":
        argv[where["--sealed"]] = str(old.path("version.json"))
    elif cell == "digest":
        argv[where["--inventory-sha256"]] = "0" * 64
    elif cell == "no-live":
        live = None
    elif cell == "not-newer":
        live = fix.live_bytes(fix.sealed_of(new))
    elif cell == "no-inventory":
        del argv[where["--inventory"] - 1 : where["--inventory"] + 1]
    elif cell == "resign-with-version":
        argv = ["--mode", "resign", "--version", "1.0.1", "--out", str(inputs)]
    elif cell == "rollback-without-version":
        argv = ["--mode", "rollback", "--out", str(inputs)]
    else:
        argv = ["--mode", "rollback", "--version", "1.0.0/..", "--out", str(inputs)]
    assert _inputs_command(monkeypatch, release_pins, (old, new), live, argv) == 1
    assert capfd.readouterr().err == f"release_pipeline: {code}\n"
    assert calls == [] and not inputs.exists()
