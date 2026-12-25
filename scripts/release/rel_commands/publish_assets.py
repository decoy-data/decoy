"""`publish-assets`: put the approved release set on GitHub, publish it and read it back.

The set in `--directory` must be the files of the inventory that `prepare` handed over. The
prepared folder and the signed channel files are checked first, so nothing is uploaded for a run
that cannot finish.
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
    _rel_version.add_signed_arguments(parser)


def run(args: argparse.Namespace) -> int:
    inputs, _ = _rel_version.load_signed(args)
    _rel_publish.publish_set(
        _rel_github.GitHubHost(token=os.environ.get("GH_TOKEN", "")),
        directory=args.directory,
        inventory=inputs.inventory,
        version=args.version,
        get=release_net.get,
        sleep=time.sleep,
    )
    return 0
