"""`check-published`: does the public release serve the approved bytes?

It loads the inventory by the digest a person approved, requires that it is the one of the
requested version, and reads every file from its public URL. It reads no key and sends no token.
The workflow gives the whole folder of `sign-doc-inputs` with its digest, so a damaged folder
stops here. A person can give the inventory file alone.
"""

from __future__ import annotations

import argparse
import time
from pathlib import Path

import _rel_publish
import _rel_version
from packaging_tools import release_inventory, release_net


def add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--version", required=True)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--inventory", type=Path)
    source.add_argument("--inputs", type=Path)
    parser.add_argument("--inventory-sha256", required=True)
    parser.add_argument("--inputs-sha256", default="", help="needed with --inputs")


def run(args: argparse.Namespace) -> int:
    if args.inputs is not None:
        inventory = _rel_version.load_doc_inputs(
            args.inputs, inventory_sha256=args.inventory_sha256, inputs_sha256=args.inputs_sha256
        ).inventory
    else:
        inventory = release_inventory.load_inventory(args.inventory, sha256=args.inventory_sha256)
    _rel_publish.check_public(
        inventory, version=args.version, get=release_net.get, sleep=time.sleep
    )
    return 0
