"""AT-M6: the published smoke keeps working after the sealed document expires, on a later one."""

from __future__ import annotations

import datetime as dt
import hashlib

import pytest
from packaging_tools import candidate as cand
from tests.unit.release.smoke_published._published_fixture import (
    NOW,
    needs_installer,
    prepare,
    publish,
    run_smoke,
)

from decoy.distribution import version_document as vd

pytestmark = needs_installer


@pytest.fixture
def old(tmp_path, release_pins, monkeypatch):
    """A release whose sealed document expired ten days ago."""
    created = NOW - dt.timedelta(days=40)
    return prepare(publish(tmp_path, release_pins, monkeypatch, created=created), monkeypatch)


def test_an_expired_sealed_document_with_a_fresh_later_one_passes(old, capsys) -> None:
    document = old.later_document(old.tmp / "later")
    rc, summary, err = run_smoke(old.argv("--version-doc", str(document)), capsys)
    assert rc == 0, err
    assert summary["steps"] == dict.fromkeys(cand.PUBLISHED_STEPS, "pass")
    assert summary["channel_sha256"] == hashlib.sha256(document.read_bytes()).hexdigest()


def test_an_expired_sealed_document_alone_is_refused(old, capsys) -> None:
    rc, summary, err = run_smoke(old.argv(), capsys)
    assert (rc, summary["steps"]["channel_document"]) == (1, "fail")
    assert "channel_document_mismatch" in err and old.installs == []


def test_an_expired_later_document_is_refused(old, capsys) -> None:
    gone = (NOW - dt.timedelta(days=1)).strftime(vd.TIME_FORMAT)
    document = old.later_document(old.tmp / "later", expires=gone)
    rc, summary, err = run_smoke(old.argv("--version-doc", str(document)), capsys)
    assert (rc, summary["steps"]["channel_document"]) == (1, "fail")
    assert "channel_document_mismatch" in err


def test_the_local_mode_refuses_an_expired_sealed_document(old, capsys) -> None:
    rc, summary, err = run_smoke(old.candidate_argv(), capsys)
    assert (rc, summary["steps"]["version_document"]) == (1, "fail")
    assert "smoke_version_document_invalid" in err
