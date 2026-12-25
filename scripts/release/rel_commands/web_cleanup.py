"""`web-cleanup`: remove the decoy-web branch of this run after `open-web-pr` failed.

Only the branch of this run and attempt is touched, and a branch whose pull request was merged
stays. `WEB_TOKEN` is the App token of decoy-web.
"""

from __future__ import annotations

import argparse
import os

import _rel_run
import _rel_version
import _rel_web


def add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--mode", required=True, choices=_rel_version.MODES)


def run(args: argparse.Namespace) -> int:
    _rel_web.remove_branch(_rel_run.site_branch(args.mode), os.environ.get("WEB_TOKEN", ""))
    return 0
