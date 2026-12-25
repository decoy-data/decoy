"""AT-CW1: `check-channel` is green only for a document that was read, verified and has time left."""

from __future__ import annotations

import datetime as dt
import json

import pytest
from packaging_tools import release_net
from packaging_tools.verified_install import StepFailed
from tests.unit.release._rel_loader import load_rel
from tests.unit.release.pipeline._channel_fixture import (
    URL,
    FakeGet,
    document,
    signature,
    write_channel,
)

from decoy.distribution import release_identity
from decoy.distribution import version_document as vd

DUE, ALARM = "17d", "10d1s"
DAY = 24 * 60 * 60
RELEASES = f"/repos/{release_identity.CLI_REPO}/releases"


class Watch:
    def __init__(self, monkeypatch, pins, root) -> None:
        self.monkeypatch, self.pins, self.root = monkeypatch, pins, root
        self.releases: list[dict] = []
        self.tokens: list[str | None] = []
        monkeypatch.setattr(release_net, "get_pages", self.pages)
        monkeypatch.delenv("GH_TOKEN", raising=False)

    def pages(self, path: str, *, token: str | None = None) -> list[dict]:
        assert path == RELEASES
        self.tokens.append(token)
        return self.releases

    def serve(self, table: dict[str, object]) -> None:
        self.monkeypatch.setattr(release_net, "get", FakeGet(table))

    def signed(self, data: bytes, key) -> dict[str, object]:
        folder = write_channel(self.root / "served", data, key)
        return {
            URL + s: (folder / f"version.json{s}").read_bytes() for s in ("", ".sig", ".sshsig")
        }

    def live(self, *, seconds_left: float = 25 * DAY, serial: int = 100, key=None) -> None:
        """A live document with exactly ``seconds_left`` on the clock the command reads."""
        data = document(serial=serial)
        self.serve(self.signed(data, key or self.pins.k1))
        expires = dt.datetime.strptime(json.loads(data)["expires"], vd.TIME_FORMAT)
        now = expires.replace(tzinfo=dt.timezone.utc) - dt.timedelta(seconds=seconds_left)
        self.monkeypatch.setattr(load_rel("_rel_version"), "utc_now", lambda: now)

    def run(self, *argv: str) -> int:
        return load_rel("release_pipeline").main(["check-channel", *argv])


@pytest.fixture
def watch(monkeypatch, release_pins, tmp_path) -> Watch:
    load_rel("_rel_chain")
    return Watch(monkeypatch, release_pins, tmp_path)


@pytest.mark.parametrize(
    ("left", "due", "alarm"),
    [
        (17 * DAY, 0, 0),
        (17 * DAY - 1, 1, 0),
        (11 * DAY, 1, 0),
        (10 * DAY + 1, 1, 0),
        (10 * DAY, 1, 1),
        (9 * DAY, 1, 1),
        (-1, 1, 1),
    ],
    ids=["17d", "17d-1s", "11d", "10d+1s", "10d", "9d", "expired"],
)
def test_the_two_limits(watch, capsys, left: int, due: int, alarm: int) -> None:
    watch.live(seconds_left=left)
    assert watch.run("--fail-below", DUE) == due
    assert watch.run("--fail-below", ALARM) == alarm
    err = capsys.readouterr().err.splitlines()
    assert err == ["release_pipeline: channel_renewal_due"] * (due + alarm)


def test_the_due_limit_is_the_resign_window(watch) -> None:
    """The watch says "due" exactly when a dispatched re-sign has something to do."""
    assert load_rel("rel_commands.check_channel").duration(DUE) == (
        load_rel("_rel_version").RESIGN_WINDOW
    )


@pytest.mark.parametrize("cell", ["bad-signature", "no-signature", "500", "timeout"])
def test_a_document_that_cannot_be_read_or_verified_is_red(watch, capsys, cell: str) -> None:
    data = document()
    good = signature(data, watch.pins.k1)
    failed = StepFailed("release_fetch_failed")
    watch.serve(
        {
            "bad-signature": {URL: data, URL + ".sig": signature(data, watch.pins.k2)},
            "no-signature": {URL: data},
            "500": {URL: failed},
            "timeout": {URL: data, URL + ".sig": TimeoutError()},
        }[cell]
        | ({} if cell != "500" else {URL + ".sig": good})
    )
    assert watch.run("--fail-below", DUE) == 1
    assert capsys.readouterr().err == "release_pipeline: channel_unreadable\n"


@pytest.mark.parametrize("cell", ["missing", "other-key", "damaged"])
def test_a_wrong_ssh_signature_is_red(watch, capsys, cell: str) -> None:
    """`install.sh` needs it on a stock Mac."""
    watch.live()
    data = document()
    table = watch.signed(data, watch.pins.k1)
    if cell == "missing":
        del table[URL + ".sshsig"]
    elif cell == "other-key":
        table[URL + ".sshsig"] = watch.signed(data, watch.pins.k2)[URL + ".sshsig"]
    else:
        table[URL + ".sshsig"] = b"not a signature"
    watch.serve(table)
    assert watch.run("--fail-below", DUE) == 1
    assert capsys.readouterr().err == "release_pipeline: channel_unreadable\n"


def test_an_expired_document_with_the_wanted_serial_is_red(watch, capsys) -> None:
    watch.live(serial=100, seconds_left=0)
    assert watch.run("--min-serial", "100") == 1
    assert capsys.readouterr().err == "release_pipeline: channel_renewal_due\n"


def _release(tag: str, *, draft: bool = False) -> dict:
    return {"tag_name": tag, "draft": draft, "prerelease": False}


@pytest.mark.parametrize(
    ("releases", "status"),
    [
        ([], 0),
        ([_release("v1.0.0", draft=True)], 0),
        ([_release("v1.0.0")], 1),
        ([_release("v1.0.1"), _release("v1.0.0")], 1),
    ],
    ids=["no-release", "draft", "published", "two-published"],
)
def test_a_404_is_green_only_before_the_first_published_release(
    watch, capsys, releases: list[dict], status: int
) -> None:
    watch.serve({})
    watch.releases = releases
    assert watch.run("--fail-below", DUE) == status
    err = capsys.readouterr().err
    assert err == ("release_pipeline: channel_unreadable\n" if status else "")


def test_a_listing_that_cannot_be_read_is_red(watch, monkeypatch) -> None:
    watch.serve({})

    def failed(path: str, *, token: str | None = None) -> list[dict]:
        raise StepFailed("release_fetch_failed")

    monkeypatch.setattr(release_net, "get_pages", failed)
    assert watch.run("--fail-below", DUE) == 1


@pytest.mark.parametrize("body", [None, "x", {"tag_name": "v1.0.0"}, {"draft": "false"}])
def test_a_listing_row_of_another_shape_is_red(watch, body: object) -> None:
    watch.serve({})
    watch.releases = [body]  # type: ignore[list-item]
    assert watch.run("--fail-below", DUE) == 1


def test_the_old_serial_after_a_dispatch_is_red(watch, capsys) -> None:
    watch.live(serial=100)
    assert watch.run("--min-serial", "101") == 1
    assert capsys.readouterr().err == "release_pipeline: channel_serial_behind\n"
    assert watch.run("--min-serial", "100") == 0
    assert "serial 100" in capsys.readouterr().out


def test_a_404_cannot_have_the_wanted_serial(watch) -> None:
    watch.serve({})
    assert watch.run("--min-serial", "1") == 1


@pytest.mark.parametrize("value", ["17", "d", "17d ", "-1d", "17d1", "1s", "17d\n", ""])
def test_a_limit_of_another_form_is_a_usage_error(watch, value: str) -> None:
    watch.live()
    assert watch.run("--fail-below", value) == 2


def test_no_limit_is_a_usage_error(watch) -> None:
    watch.live()
    assert watch.run() == 2


def test_the_token_is_used_when_there_is_one(watch, monkeypatch) -> None:
    """The listing is read without a token on the alarm machine, and with one in the workflow."""
    watch.serve({})
    assert watch.run("--fail-below", DUE) == 0
    monkeypatch.setenv("GH_TOKEN", "sentinel")
    assert watch.run("--fail-below", DUE) == 0
    assert watch.tokens == [None, "sentinel"]
