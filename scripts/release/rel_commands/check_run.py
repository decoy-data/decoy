"""`check-run`: verify the artifacts of one tag run against the approved digest.

It prints `inventory_sha256=` and `signer_fingerprint=` for the job outputs. The token is read
from `GH_TOKEN` and only reads the run; an empty one is refused by the network reader.
"""

from __future__ import annotations

import argparse
import functools
import os
import re
from pathlib import Path

import _rel_run
import _rel_version
from packaging_tools import release_net
from packaging_tools.verified_install import StepFailed

_RUN_ID = re.compile(r"[1-9][0-9]*")


def add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--version", required=True)
    parser.add_argument("--sums-sha256", required=True)
    parser.add_argument("--artifacts", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)


def run(args: argparse.Namespace) -> int:
    if not _RUN_ID.fullmatch(args.run_id):
        raise StepFailed("run_identity_mismatch")
    digest = _rel_run.check_run(
        int(args.run_id),
        args.version,
        args.sums_sha256,
        artifacts=args.artifacts,
        out=args.out,
        get_json=functools.partial(release_net.get_json, token=os.environ.get("GH_TOKEN", "")),
    )
    print(f"inventory_sha256={digest}")
    print(f"signer_fingerprint={_rel_version.current_signer()}")
    return 0
