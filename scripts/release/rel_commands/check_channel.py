"""`check-channel`: is the live update document readable, signed and far enough from its expiry?

    check-channel --fail-below 17d      refuse when less than 17 days are left
    check-channel --fail-below 10d1s    refuse when 10 days or less are left
    check-channel --min-serial N        refuse while the site still serves an older serial

The daily watch and the alarm outside GitHub run it, and an operator runs it after a re-sign. A
document that cannot be read or verified, by either of its two signatures, is refused. A site with no document yet passes only while
the repository has no published release. It reads no key. `GH_TOKEN` is optional: it is used for
the release listing alone, where GitHub limits anonymous reads.
"""

from __future__ import annotations

import argparse
import datetime as dt
import os
import re

import _rel_inputs
import _rel_version
from packaging_tools import channel_document, release_net
from packaging_tools.verified_install import StepFailed

from decoy.distribution import release_identity

_DURATION = re.compile(r"([0-9]{1,3})d(?:([0-9]{1,5})s)?")


def duration(text: str) -> dt.timedelta:
    """`17d`, or `10d1s` for a limit that includes the full tenth day."""
    found = _DURATION.fullmatch(text)
    if found is None:
        raise argparse.ArgumentTypeError("not a duration")
    return dt.timedelta(days=int(found[1]), seconds=int(found[2] or 0))


def add_arguments(parser: argparse.ArgumentParser) -> None:
    wanted = parser.add_mutually_exclusive_group(required=True)
    wanted.add_argument("--fail-below", type=duration)
    wanted.add_argument("--min-serial", type=int)


def _has_published_release() -> bool:
    listed = release_net.get_pages(
        f"/repos/{release_identity.CLI_REPO}/releases", token=os.environ.get("GH_TOKEN") or None
    )
    if not all(isinstance(r, dict) and type(r.get("draft")) is bool for r in listed):
        channel_document.refuse_unreadable()
    return any(not release["draft"] for release in listed)


def run(args: argparse.Namespace) -> int:
    live = channel_document.read_live(release_net.get, previous_pin=_rel_inputs.tag_pin)
    if live is None:
        if args.min_serial is not None or _has_published_release():
            channel_document.refuse_unreadable()
        print("no update document yet, and no published release")
        return 0
    channel_document.check_live_sshsig(release_net.get, live)
    left = _rel_version.time_left(live)
    print(f"serial {live.prior.serial}, {left.days} full days left")
    if args.min_serial is not None and live.prior.serial < args.min_serial:
        raise StepFailed("channel_serial_behind")
    if _rel_version.expired(live) or (args.fail_below and left < args.fail_below):
        raise StepFailed("channel_renewal_due")
    return 0
