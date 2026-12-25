"""AT-V1: the publish, re-sign and rollback documents, and the commands that sign them."""

from __future__ import annotations

import datetime as dt
import hashlib
import json

import pytest
from packaging_tools import release_inventory
from packaging_tools.verified_install import StepFailed
from tests.unit.release.pipeline._channel_fixture import NOW, document, refusal
from tests.unit.release.pipeline.documents import _doc_fixture as fix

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
    live = _live(
        release_pins, "1.0.1", artifacts=OTHER, yanked=("0.9.0", "0.9.5"), message="keep me"
    )
    sealed = _sealed("1.0.2", min_supported="0.5.0", message="stale", yanked=("0.9.0",))
    doc = json.loads(fix.rel_version.publish_document(live, sealed, now=NOW))
    assert (doc["latest"], doc["min_supported"], doc["artifacts"]) == ("1.0.2", "0.5.0", ARTIFACTS)
    assert (doc["yanked"], doc["message"]) == (["0.9.0", "0.9.5"], "keep me")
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
    ("left", "gone"),
    [(dt.timedelta(seconds=1), False), (dt.timedelta(0), True)],
    ids=["one-second-left", "the-instant"],
)
def test_the_notice_uses_the_one_expiry_rule(release_pins, left: dt.timedelta, gone: bool) -> None:
    live = _live(release_pins, "1.0.0")
    expires = NOW + dt.timedelta(days=30)
    assert fix.rel_version.expired(live, now=expires - left) is gone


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


@pytest.mark.parametrize("cell", ["stale", "missing"])
def test_publish_never_drops_a_yank_the_tag_run_saw(release_pins, cell: str) -> None:
    """The sealed document carries the yanks of the live one at tag time. A later read that lacks
    one of them, or finds nothing, is out of date."""
    version = "1.0.2" if cell == "stale" else "1.0.0"
    sealed = _sealed(version, yanked=("0.9.0",))
    live = _live(release_pins, "1.0.1") if cell == "stale" else None
    _refuses("publish", live, sealed, "channel_document_mismatch")
    healthy = _live(release_pins, "0.9.9", yanked=("0.9.0",))
    assert json.loads(_next("publish", healthy, sealed))["yanked"] == ["0.9.0"]
