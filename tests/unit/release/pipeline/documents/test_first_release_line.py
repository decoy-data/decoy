"""The first release line with the committed `release_inputs.toml`: 0.1.0, then 0.1.1.

The other release tests use example versions and a copy of the inputs. These read the real file,
because a wrong `first_release` or floor there stops the first tag run, not a test.
"""

from __future__ import annotations

import datetime as dt
import json
import tomllib
from pathlib import Path

import pytest
from packaging.version import Version
from packaging_tools import channel_document, make_version_document
from packaging_tools.release_expectations import PriorChannel, document_policy
from tests.unit.release.pipeline._channel_fixture import NOW, refusal
from tests.unit.release.pipeline.documents import _doc_fixture as fix

from decoy._version import __version__
from decoy.distribution import version_document as vd

INPUTS = Path(make_version_document.__file__).with_name("release_inputs.toml")
FIRST = "0.1.0"
NEXT = "0.1.1"


@pytest.fixture
def committed(monkeypatch) -> dict:
    """The committed inputs, in place of the copy that `conftest.py` sets."""
    monkeypatch.setattr(channel_document, "RELEASE_INPUTS", INPUTS)
    return tomllib.loads(INPUTS.read_text(encoding="utf-8"))


def _sealed(version: str, *, prior: PriorChannel, age_hours: int) -> bytes:
    """The document a tag run signs for ``version``, with the committed floor."""
    policy = document_policy(NOW - dt.timedelta(hours=age_hours), prior)
    base = "https://a.test/cli"
    document = make_version_document.release_metadata(version, policy, artifact_base=base)
    return vd.canonical_document_bytes(document)


def test_the_first_release_is_not_ahead_of_the_code(committed) -> None:
    """A tag must equal the version of the code, so a later `first_release` can never be met."""
    first = committed["first_release"]
    assert channel_document.is_first_release(first)
    assert Version(first).release <= Version(__version__).release


def test_the_committed_floor_admits_the_rehearsal_of_the_first_release(committed) -> None:
    """The runbook rehearses with `rc1`, which is lower than the release. A floor at the release
    itself would refuse that tag run. A later release line may raise the floor above it."""
    first, floor = committed["first_release"], Version(committed["min_supported"])
    if floor.release <= Version(first).release:
        _sealed(f"{first}rc1", prior=PriorChannel.first_release(), age_hours=1)


def test_publish_upgrade_and_rollback_from_0_1_0_to_0_1_1(committed, release_pins) -> None:
    sealed_first = _sealed(FIRST, prior=PriorChannel.first_release(), age_hours=3)
    first = fix.rel_version.publish_document(None, sealed_first, now=NOW - dt.timedelta(hours=2))
    live = fix.live_of(first, release_pins.k1)
    assert not vd.below_floor(FIRST, json.loads(first))
    assert not vd.newer_available(FIRST, json.loads(first))

    sealed_next = _sealed(NEXT, prior=live.prior, age_hours=1)
    second = fix.rel_version.publish_document(live, sealed_next, now=NOW)
    offered = json.loads(second)
    assert offered["latest"] == NEXT
    assert vd.newer_available(FIRST, offered) and not vd.below_floor(FIRST, offered)

    back = fix.rel_version.next_document(
        "rollback",
        live=fix.live_of(second, release_pins.k1),
        sealed=sealed_first,
        current=sealed_next,
        now=NOW,
    )
    left = json.loads(back)
    assert (left["latest"], left["yanked"]) == (FIRST, [NEXT])
    assert left["serial"] > offered["serial"] > json.loads(first)["serial"]
    assert not vd.newer_available(FIRST, left)


def test_only_the_first_release_may_start_a_channel(tmp_path, release_pins, monkeypatch) -> None:
    """With the inputs of 0.1.0, a tag run of 0.1.1 needs the live document."""
    text = INPUTS.read_text(encoding="utf-8")
    assert text.count('\nfirst_release = "') == 1
    head, tail = text.split('\nfirst_release = "')
    inputs = tmp_path / "release_inputs.toml"
    inputs.write_text(f'{head}\nfirst_release = "{FIRST}"\n{tail.split(chr(10), 1)[1]}')
    monkeypatch.setattr(channel_document, "RELEASE_INPUTS", inputs)
    for version in (FIRST, f"{FIRST}rc1"):
        assert channel_document.is_first_release(version)
    for version in (NEXT, "0.2.0", "1.0.0"):
        assert not channel_document.is_first_release(version)
    fix.make_checkout(tmp_path, monkeypatch, tags=(f"v{NEXT}",))
    release = fix.make_release(tmp_path / "next", release_pins, version=NEXT)
    with pytest.raises(ValueError) as caught:
        fix.write_artifacts(release, tmp_path / "art")
    refusal(caught.value, "channel_unreadable")
