"""`check-published`: does the public release serve the approved bytes?

It loads the inventory by the digest a person approved, requires that it is the one of the
requested version, and reads every file from its public URL. It reads no key and sends no token.
"""

from __future__ import annotations

import argparse
import time
from pathlib import Path

import _rel_publish
from packaging_tools import release_inventory, release_net


def add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--version", required=True)
    parser.add_argument("--inventory", required=True, type=Path)
    parser.add_argument("--inventory-sha256", required=True)


def run(args: argparse.Namespace) -> int:
    inventory = release_inventory.load_inventory(args.inventory, sha256=args.inventory_sha256)
    _rel_publish.check_public(
        inventory, version=args.version, get=release_net.get, sleep=time.sleep
    )
    return 0
