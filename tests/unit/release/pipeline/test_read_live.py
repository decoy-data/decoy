"""AT-L1: the one live-channel reader. A 404 on the document is the only answer that is not a
refusal, and no failure can be read as a first release."""

from __future__ import annotations

import pytest
from packaging_tools import candidate, channel_document
from packaging_tools.release_expectations import PriorChannel
from packaging_tools.verified_install import StepFailed
from tests.unit.release._rel_loader import load_rel
from tests.unit.release.pipeline._channel_fixture import (
    URL,
    FakeGet,
    document,
    refusal,
    signature,
    site,
)
from tests.unit.release.test_release_codes import emitted_codes, walked_files


def test_a_good_document_gives_its_policy(release_pins) -> None:
    data = document(serial=41, yanked=("0.9.0",), message="hello")
    get = site(data, release_pins.k1)
    live = channel_document.read_live(get)
    assert live is not None
    assert live.document == data and live.signer_pem is None
    assert live.prior == PriorChannel(41, ("0.9.0",), "hello")
    assert [c[0] for c in get.calls] == [URL, URL + ".sig"]
    assert {c[1] for c in get.calls} == {frozenset({"trydecoy.com"})}
    assert all(0 < c[2] <= 64 * 1024 for c in get.calls)


def test_a_missing_document_is_none(release_pins) -> None:
    get = FakeGet({URL: None})
    assert channel_document.read_live(get) is None
    assert [c[0] for c in get.calls] == [URL]


@pytest.mark.parametrize(
    "cell",
    ["bad-signature", "no-signature", "500", "timeout", "signature-500", "garbage", "wrong-schema"],
)
def test_every_failure_is_channel_unreadable(release_pins, cell: str) -> None:
    data = document()
    good = signature(data, release_pins.k1)
    if cell == "bad-signature":
        table = {URL: data, URL + ".sig": signature(data, release_pins.k2)}
    elif cell == "no-signature":
        table = {URL: data, URL + ".sig": None}
    elif cell == "500":
        table = {URL: RuntimeError("SENTINEL")}
    elif cell == "timeout":
        table = {URL: TimeoutError("SENTINEL")}
    elif cell == "signature-500":
        table = {URL: data, URL + ".sig": RuntimeError("SENTINEL")}
    elif cell == "garbage":
        table = {URL: b"SENTINEL{", URL + ".sig": signature(b"SENTINEL{", release_pins.k1)}
    else:
        other = b'{"schema_version":"cli-version-document/v2"}'
        table = {URL: other, URL + ".sig": signature(other, release_pins.k1)}
    assert good
    with pytest.raises(ValueError) as caught:
        channel_document.read_live(FakeGet(table))
    refusal(caught.value, "channel_unreadable")


@pytest.mark.parametrize(
    ("version", "expected"),
    [
        ("1.0.0", True),
        ("1.0.0rc1", True),
        ("1.0.1", False),
        ("1.1.0", False),
        ("v1.0.0", False),
        ("1.0.0\n", False),
        ("1.0", False),
        ("1.0.0+local", False),
        ("1!1.0.0", False),
        ("1.0.0.post1", False),
        ("", False),
    ],
)
def test_only_the_first_release_may_have_no_prior(version: str, expected: bool) -> None:
    assert channel_document.is_first_release(version) is expected


@pytest.mark.parametrize(
    "version",
    [
        "1.0.0",
        "10.2.3rc4",
        "1.0.0rc01",
        "01.0.0",
        "1.0.0a1",
        "1.0.0.dev1",
        "1.0",
        "1.0.0 ",
        "\u0661.0.0",
    ],
)
def test_the_tag_and_the_channel_share_one_version_rule(version: str) -> None:
    chain = load_rel("_rel_chain")
    try:
        chain.version_from_tag("v" + version)
        tag_takes_it = True
    except StepFailed:
        tag_takes_it = False
    assert tag_takes_it is candidate.is_release_version(version)
    assert tag_takes_it is (version in ("1.0.0", "10.2.3rc4"))


@pytest.mark.parametrize(
    ("code", "owner"),
    [
        ("channel_unreadable", "channel_document.py"),
        ("channel_document_mismatch", "channel_document.py"),
        ("release_evidence_invalid", "release_evidence.py"),
        ("release_inventory_mismatch", "release_inventory.py"),
    ],
)
def test_each_code_is_raised_by_one_module(code: str, owner: str) -> None:
    emitting = {
        path.name
        for path in walked_files()
        if code in emitted_codes(path.read_text(encoding="utf-8"), value_error=True)
    }
    assert emitting == {owner}
