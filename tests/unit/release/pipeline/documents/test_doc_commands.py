"""AT-V1, at the command level: `sign-doc-inputs` and `sign-doc` in each mode, and what they
refuse before a key is loaded."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from packaging_tools import channel_document, release_evidence, release_net
from packaging_tools.release_expectations import PriorChannel
from tests.unit.release._sign_fixture import private_pem
from tests.unit.release.pipeline._channel_fixture import NOW, signature
from tests.unit.release.pipeline.documents import _doc_fixture as fix

from decoy.distribution import signing

OTHER = {"linux-x86_64": {"url": "https://a.test/c", "sha256": "1" * 64, "sig": "s"}}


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
    assert set(printed) == {"changed", "version", "inventory_sha256", "inputs_sha256"}
    # The later jobs of a re-sign have no version input, so they take it from here.
    assert printed["version"] == latest
    assert calls == []
    version = {"publish": "1.0.1", "resign": None, "rollback": "1.0.0"}[mode]
    assert _sign(inputs, printed, out, mode, version) == 0
    said = _outputs(capfd)
    assert said == {"changed": "true", "channel_sha256": fix.folder_digest(out)}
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


@pytest.mark.parametrize("cell", ["stale", "missing", "healthy"])
def test_the_commands_keep_the_sealed_yanks(
    release_pins, channel, tmp_path, monkeypatch, capfd, cell: str
) -> None:
    old, _new, calls = channel
    version = "1.0.0" if cell == "missing" else "1.0.2"
    patch = fix.make_release(
        tmp_path / "patch",
        release_pins,
        version=version,
        prior=PriorChannel(70, ("0.9.0",), ""),
    )
    yanked = ("0.9.0",) if cell == "healthy" else ()
    live = None if cell == "missing" else fix.live_bytes(fix.sealed_of(old), yanked=yanked)
    inputs, out = tmp_path / "inputs", tmp_path / "channel"
    argv = _publish_argv(tmp_path, release_pins, patch, inputs)
    status = _inputs_command(monkeypatch, release_pins, (patch,), live, argv)
    if cell == "healthy":
        assert status == 0
        assert _sign(inputs, _outputs(capfd), out, "publish", version) == 0
        served = channel_document.check_channel_files(out, sealed=fix.sealed_of(patch))
        assert json.loads(served.files["version.json"])["yanked"] == ["0.9.0"]
        assert calls == [1]
        return
    assert status == 1
    assert capfd.readouterr().err == "release_pipeline: channel_document_mismatch\n"
    assert not inputs.exists()
    # The signer refuses the same inputs by itself.
    inventory, _ = fix.inventory_of(patch, tmp_path / "again.json")
    digests = fix.raw_doc_inputs(
        inputs,
        mode="publish",
        version=version,
        signer=signing.fingerprint(release_pins.pem(release_pins.k1)),
        live=None if live is None else fix.live_of(live, release_pins.k1),
        sealed=fix.sealed_of(patch),
        inventory=inventory,
    )
    assert _sign(inputs, digests, out, "publish", version) == 1
    assert capfd.readouterr().err == "release_pipeline: channel_document_mismatch\n"
    assert calls == [] and not out.exists()
