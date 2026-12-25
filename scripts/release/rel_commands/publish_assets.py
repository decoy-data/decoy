"""`publish-assets`: put the approved release set on GitHub, publish it and read it back.

The set in `--directory` must be the files of the inventory that `prepare` handed over, and the
whole folder of that job is checked first, so nothing is uploaded for a run that cannot finish.
`GH_TOKEN` needs write access to the contents of the CLI repository.
"""

from __future__ import annotations

import argparse
import os
import time
from pathlib import Path

import _rel_github
import _rel_publish
import _rel_version
from packaging_tools import release_net


def add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--version", required=True)
    parser.add_argument("--directory", required=True, type=Path)
    parser.add_argument("--inputs", required=True, type=Path)
    parser.add_argument("--inventory-sha256", required=True)
    parser.add_argument("--inputs-sha256", required=True)


def run(args: argparse.Namespace) -> int:
    inputs = _rel_version.load_doc_inputs(
        args.inputs, inventory_sha256=args.inventory_sha256, inputs_sha256=args.inputs_sha256
    )
    _rel_publish.publish_set(
        _rel_github.GitHubHost(token=os.environ.get("GH_TOKEN", "")),
        directory=args.directory,
        inventory=inputs.inventory,
        version=args.version,
        get=release_net.get,
        sleep=time.sleep,
    )
    return 0
