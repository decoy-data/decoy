"""`check-published`: does the public release serve the approved bytes?

It loads the inventory by the digest a person approved, requires that it is the one of the
requested version, and reads every file from its public URL. It reads no key and sends no token.
The workflow gives the prepared folder and the signed channel files with their digests, so a
damaged one stops here. A person can give the inventory file alone.
"""

from __future__ import annotations

import argparse
import time

import _rel_publish
import _rel_version
from packaging_tools import release_evidence, release_inventory, release_net


def add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--version", required=True)
    _rel_version.add_signed_arguments(parser, instead_of_inputs="--inventory")


def run(args: argparse.Namespace) -> int:
    if args.inventory is None:
        inventory = _rel_version.load_signed(args)[0].inventory
    elif (args.channel, args.inputs_sha256, args.channel_sha256) != (None, None, None):
        raise release_evidence.refused()  # they would not be checked
    else:
        inventory = release_inventory.load_inventory(args.inventory, sha256=args.inventory_sha256)
    _rel_publish.check_public(
        inventory, version=args.version, get=release_net.get, sleep=time.sleep
    )
    return 0
