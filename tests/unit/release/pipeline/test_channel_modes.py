"""AT-V1: the publish, re-sign and rollback documents, and the commands that sign them."""

from __future__ import annotations

import datetime as dt
import hashlib
import json
from pathlib import Path

import pytest
from packaging_tools import channel_document, release_evidence, release_inventory, release_net
from packaging_tools.release_expectations import PriorChannel
from packaging_tools.verified_install import StepFailed
from tests.unit.release._sign_fixture import private_pem
from tests.unit.release.pipeline import _doc_fixture as fix
from tests.unit.release.pipeline._channel_fixture import NOW, document, refusal, signature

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
    built = _next(mode, live, _sealed(sealed))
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


def _next(mode: str, live, sealed: bytes, *, now=NOW, current: bytes | None = None) -> bytes:
    """`next_document`, with the sealed document of the live release for a rollback."""
    if mode == "rollback" and current is None:
        current = _sealed("1.0.2" if live is None else json.loads(live.document)["latest"])
    return fix.rel_version.next_document(mode, live=live, sealed=sealed, current=current, now=now)


def _refuses(mode: str, live, sealed: bytes, code: str) -> None:
    with pytest.raises((StepFailed, ValueError)) as caught:
        _next(mode, live, sealed)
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


def _sign(inputs: Path, digests, out: Path, mode: str, version: str | None = None) -> int:
    """``digests`` is what `sign-doc-inputs` printed, or the pair `raw_doc_inputs` returned."""
    if isinstance(digests, dict):
        digests = digests["inventory_sha256"], digests["inputs_sha256"]
    argv = ["sign-doc", "--inputs", str(inputs), "--inventory-sha256", digests[0]]
    argv += ["--inputs-sha256", digests[1]]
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
    assert printed["changed"] == "true"
    assert set(printed) == {"changed", "inventory_sha256", "inputs_sha256"}
    assert calls == []
    version = {"publish": "1.0.1", "resign": None, "rollback": "1.0.0"}[mode]
    assert _sign(inputs, printed, out, mode, version) == 0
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
    assert _sign(inputs, printed, out, "resign") == 0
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
    digests = fix.raw_doc_inputs(
        inputs,
        mode=mode,
        version=version,
        signer=signing.fingerprint(release_pins.pem(release_pins.k1)),
        live=fix.live_of(data, release_pins.k1),
        sealed=fix.sealed_of(target),
        inventory=inventory,
        current=fix.sealed_of(new) if mode == "rollback" else None,
    )
    assert _sign(inputs, digests, out, mode, None if mode == "resign" else version) == 1
    assert capfd.readouterr().err == f"release_pipeline: {code}\n"
    assert calls == [] and not out.exists()


@pytest.mark.parametrize(
    ("cell", "code"),
    [
        ("mode", "release_evidence_invalid"),
        ("version", "release_evidence_invalid"),
        ("no-version", "release_evidence_invalid"),
        ("inventory-digest", "release_inventory_mismatch"),
        ("folder-digest", "release_evidence_invalid"),
        ("sealed", "release_evidence_invalid"),
        ("sealed-resealed", "release_inventory_mismatch"),
        ("signer", "release_evidence_invalid"),
        ("signer-resealed", "rollback_key_rotated"),
        ("extra-file", "release_evidence_invalid"),
        ("old-out", "release_evidence_invalid"),
    ],
)
def test_sign_doc_refuses_substituted_inputs(
    release_pins, channel, tmp_path, monkeypatch, capfd, cell: str, code: str
) -> None:
    """A `-resealed` cell rewrites the folder's own list too, and the job is given the new folder
    digest, so only the check behind it can refuse."""
    old, new, calls = channel
    live = fix.live_bytes(fix.sealed_of(old))
    inputs, out = tmp_path / "inputs", tmp_path / "channel"
    argv = _publish_argv(tmp_path, release_pins, new, inputs)
    assert _inputs_command(monkeypatch, release_pins, (new,), live, argv) == 0
    printed = _outputs(capfd)
    inventory, folder = printed["inventory_sha256"], printed["inputs_sha256"]
    head = json.loads((inputs / "doc-inputs.json").read_bytes())
    if cell.startswith("sealed"):
        (inputs / "version.json").write_bytes(fix.sealed_of(old))
    if cell.startswith("signer"):
        head["signer"] = "0" * 64
        (inputs / "doc-inputs.json").write_bytes(signing.canonical_bytes(head))
    if cell.endswith("resealed"):
        folder = fix.folder_digest(inputs)
    if cell == "extra-file":
        (inputs / "candidate.json").write_bytes(b"{}")
    if cell == "old-out":
        out.mkdir()
    if cell == "inventory-digest":
        inventory = "0" * 64
    if cell == "folder-digest":
        folder = "0" * 64
    mode = "rollback" if cell == "mode" else "publish"
    version = {"version": "1.0.0", "no-version": None}.get(cell, "1.0.1")
    assert _sign(inputs, (inventory, folder), out, mode, version) == 1
    assert capfd.readouterr().err == f"release_pipeline: {code}\n"
    assert calls == [] and not (out.exists() and list(out.iterdir()))


def test_another_genuine_live_document_of_the_same_release_is_refused(
    release_pins, channel, tmp_path, monkeypatch, capfd
) -> None:
    """Two renewals of one release share the inventory. An older one, with fewer yanks, must not
    take the place of the one that was prepared."""
    _old, new, calls = channel
    sealed = json.loads(fix.sealed_of(new))["serial"]
    live = fix.live_bytes(fix.sealed_of(new), serial=sealed + 200, age_days=20, yanked=("0.9.0",))
    older = fix.live_bytes(fix.sealed_of(new), serial=sealed + 100, age_days=25)
    inputs, out = tmp_path / "inputs", tmp_path / "channel"
    argv = ["--mode", "resign", "--out", str(inputs)]
    assert _inputs_command(monkeypatch, release_pins, (new,), live, argv) == 0
    printed = _outputs(capfd)
    (inputs / "prior" / "version.json").write_bytes(older)
    (inputs / "prior" / "version.json.sig").write_bytes(signature(older, release_pins.k1))
    assert fix.folder_digest(inputs) != printed["inputs_sha256"]
    assert _sign(inputs, printed, out, "resign") == 1
    assert capfd.readouterr().err == "release_pipeline: release_evidence_invalid\n"
    assert calls == [] and not out.exists()


def test_a_publish_over_a_live_serial_ahead_of_the_clock_is_signed(
    release_pins, channel, tmp_path, monkeypatch, capfd
) -> None:
    """The tag run and the dispatch both take the live serial plus one, so the new document must
    also pass the sealed serial."""
    old, _new, calls = channel
    ahead = int(NOW.timestamp()) + 100_000
    patch = fix.make_release(
        tmp_path / "patch", release_pins, version="1.0.2", prior=PriorChannel(ahead, (), "")
    )
    assert json.loads(fix.sealed_of(patch))["serial"] == ahead + 1
    live = fix.live_bytes(fix.sealed_of(old), serial=ahead)
    inputs, out = tmp_path / "inputs", tmp_path / "channel"
    argv = _publish_argv(tmp_path, release_pins, patch, inputs)
    assert _inputs_command(monkeypatch, release_pins, (patch,), live, argv) == 0
    printed = _outputs(capfd)
    assert _sign(inputs, printed, out, "publish", "1.0.2") == 0, capfd.readouterr().err
    served = channel_document.check_channel_files(out, sealed=fix.sealed_of(patch))
    assert json.loads(served.files["version.json"])["serial"] == ahead + 2
    assert calls == [1]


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


# ---------------------------------------------------------------- stale and expired live documents


@pytest.mark.parametrize("mode", ["resign", "rollback"])
def test_a_live_document_older_than_its_release_is_refused(release_pins, mode: str) -> None:
    """A copy from a cache can name a release with a serial below that release's sealed one."""
    current = _sealed("1.0.1")  # serial 7
    sealed = current if mode == "resign" else _sealed("1.0.0")
    with pytest.raises(ValueError) as caught:
        _next(mode, _live(release_pins, "1.0.1", serial=6), sealed, current=current)
    refusal(caught.value, "channel_document_mismatch")
    built = _next(mode, _live(release_pins, "1.0.1", serial=7), sealed, current=current)
    assert json.loads(built)["serial"] > 7


@pytest.mark.parametrize("mode", ["publish", "rollback"])
def test_the_serial_passes_the_sealed_document_too(release_pins, mode: str) -> None:
    live = _live(release_pins, "1.0.1", serial=100)
    version = "1.0.2" if mode == "publish" else "1.0.0"
    sealed = document(latest=version, serial=EPOCH + 1000, artifacts=ARTIFACTS)
    assert json.loads(_next(mode, live, sealed))["serial"] == EPOCH + 1001


@pytest.mark.parametrize(
    ("mode", "version"), [("resign", None), ("rollback", "1.0.0")], ids=["resign", "rollback"]
)
def test_the_commands_refuse_a_stale_live_document(
    release_pins, channel, tmp_path, monkeypatch, capfd, mode: str, version: str | None
) -> None:
    old, new, calls = channel
    stale = fix.live_bytes(fix.sealed_of(new), serial=100, age_days=20)
    inputs = tmp_path / "inputs"
    argv = ["--mode", mode, "--out", str(inputs)]
    argv += ["--version", version] if version else []
    assert _inputs_command(monkeypatch, release_pins, (old, new), stale, argv) == 1
    assert capfd.readouterr().err == "release_pipeline: channel_document_mismatch\n"
    assert not inputs.exists()

    target = new if mode == "resign" else old
    inventory, _ = fix.inventory_of(target, tmp_path / "verified.json")
    digests = fix.raw_doc_inputs(
        inputs,
        mode=mode,
        version=target.version,
        signer=signing.fingerprint(release_pins.pem(release_pins.k1)),
        live=fix.live_of(stale, release_pins.k1),
        sealed=fix.sealed_of(target),
        inventory=inventory,
        current=fix.sealed_of(new) if mode == "rollback" else None,
    )
    assert _sign(inputs, digests, tmp_path / "channel", mode, version) == 1
    assert capfd.readouterr().err == "release_pipeline: channel_document_mismatch\n"
    assert calls == [] and not (tmp_path / "channel").exists()


def test_an_expired_live_document_is_renewed_with_a_notice(
    release_pins, channel, tmp_path, monkeypatch, capfd
) -> None:
    _old, new, calls = channel
    live = fix.live_bytes(fix.sealed_of(new), age_days=45)
    inputs, out = tmp_path / "inputs", tmp_path / "channel"
    argv = ["--mode", "resign", "--out", str(inputs)]
    assert _inputs_command(monkeypatch, release_pins, (new,), live, argv) == 0
    seen = capfd.readouterr()
    assert seen.err == "release_pipeline: notice: the live channel document has expired\n"
    printed = dict(line.split("=", 1) for line in seen.out.splitlines())
    assert printed["changed"] == "true"
    assert _sign(inputs, printed, out, "resign") == 0
    channel_document.check_channel_files(out, sealed=fix.sealed_of(new))
    assert calls == [1]


def test_a_live_document_in_date_prints_no_notice(
    release_pins, channel, tmp_path, monkeypatch, capfd
) -> None:
    _old, new, _calls = channel
    live = fix.live_bytes(fix.sealed_of(new), age_days=20)
    argv = ["--mode", "resign", "--out", str(tmp_path / "inputs")]
    assert _inputs_command(monkeypatch, release_pins, (new,), live, argv) == 0
    assert capfd.readouterr().err == ""


@pytest.mark.parametrize(
    "name",
    [
        "doc-inputs.json",
        "version.json",
        "inventory.json",
        "current.json",
        "prior/version.json",
        "prior/version.json.sig",
    ],
)
@pytest.mark.parametrize("change", ["edited", "removed"])
def test_any_changed_file_of_the_folder_is_refused(
    release_pins, channel, tmp_path, monkeypatch, capfd, name: str, change: str
) -> None:
    old, new, calls = channel
    live = fix.live_bytes(fix.sealed_of(new), age_days=20)
    inputs, out = tmp_path / "inputs", tmp_path / "channel"
    argv = ["--mode", "rollback", "--version", "1.0.0", "--out", str(inputs)]
    assert _inputs_command(monkeypatch, release_pins, (old, new), live, argv) == 0
    printed = _outputs(capfd)
    if change == "edited":
        (inputs / name).write_bytes((inputs / name).read_bytes() + b"\n")
    else:
        (inputs / name).unlink()
    assert _sign(inputs, printed, out, "rollback", "1.0.0") == 1
    assert capfd.readouterr().err == "release_pipeline: release_evidence_invalid\n"
    assert calls == [] and not out.exists()


@pytest.mark.parametrize(
    ("left", "gone"),
    [(dt.timedelta(seconds=1), False), (dt.timedelta(0), True)],
    ids=["one-second-left", "the-instant"],
)
def test_the_notice_uses_the_one_expiry_rule(release_pins, left: dt.timedelta, gone: bool) -> None:
    live = _live(release_pins, "1.0.0")
    expires = NOW + dt.timedelta(days=30)
    assert fix.rel_version.expired(live, now=expires - left) is gone


def test_a_folder_name_that_is_not_utf8_is_refused_as_evidence(
    release_pins, channel, tmp_path, monkeypatch, capfd
) -> None:
    """Linux allows such a name. The reader is replaced, as macOS does not."""
    _old, _new, calls = channel
    real = release_evidence.read_tree
    monkeypatch.setattr(release_evidence, "read_tree", lambda d: real(d) | {"\udcff": b""})
    inputs = tmp_path / "inputs"
    inputs.mkdir()
    (inputs / "version.json").write_bytes(b"{}")
    assert _sign(inputs, ("0" * 64, "0" * 64), tmp_path / "channel", "resign") == 1
    assert capfd.readouterr().err == "release_pipeline: release_evidence_invalid\n"
    assert calls == []


@pytest.mark.parametrize("cell", ["inventory-version", "document-latest"])
def test_the_target_must_be_the_asked_release(release_pins, tmp_path, cell: str) -> None:
    """The inventory's version and the sealed document's `latest` are both compared with the
    version asked for."""
    sealed = _sealed("1.0.0" if cell == "inventory-version" else "1.0.1")
    listed = "1.0.1" if cell == "inventory-version" else "1.0.0"
    inventory = release_inventory.Inventory(
        listed, {"version.json": hashlib.sha256(sealed).hexdigest()}
    )
    signer = signing.fingerprint(release_pins.pem(release_pins.k1))
    inputs = fix.rel_version.DocInputs("publish", "1.0.0", signer, None, sealed, inventory)
    with pytest.raises(ValueError) as caught:
        fix.rel_version.write_doc_inputs(tmp_path / "inputs", inputs)
    refusal(caught.value, "release_inventory_mismatch")
    assert not (tmp_path / "inputs").exists()
