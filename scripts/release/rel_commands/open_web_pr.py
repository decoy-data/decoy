"""`open-web-pr`: put the signed channel files on a decoy-web branch and open its pull request.

`--checkout` is a fresh clone of decoy-web main. Everything it stages is checked again here: the
folder of `sign-doc-inputs` and the four channel files of `sign-doc` by their digests,
and, for a publish, the installer files of `--release-set` against the inventory. The live
document is read once more, and one that changed since `sign-doc-inputs` is refused. `WEB_TOKEN`
is the App token of decoy-web. A person merges the pull request.
"""

from __future__ import annotations

import argparse
import os
from pathlib import Path

import _rel_inputs
import _rel_run
import _rel_version
import _rel_web
from packaging_tools import candidate, channel_document, release_net

from decoy.distribution import version_document as vd


def add_arguments(parser: argparse.ArgumentParser) -> None:
    _rel_version.add_signed_arguments(parser)
    parser.add_argument("--release-set", required=True, type=Path, help="read by a publish only")
    parser.add_argument("--checkout", required=True, type=Path)


def run(args: argparse.Namespace) -> int:
    inputs, channel = _rel_version.load_signed(args)
    serial = vd.parse_document(channel.files[candidate.VERSION_DOCUMENT])["serial"]
    staged = _rel_web.stage_site_files(
        args.checkout,
        mode=inputs.mode,
        channel=channel,
        installer=args.release_set if inputs.mode == _rel_version.PUBLISH else None,
        inventory=inputs.inventory,
    )
    _rel_version.require_unmoved(
        inputs.live,
        channel_document.read_live(release_net.get, previous_pin=_rel_inputs.tag_pin),
    )
    token = os.environ.get("WEB_TOKEN", "")
    branch = _rel_run.site_branch(inputs.mode)
    message = f"chore(cli): {inputs.mode} {inputs.version}, channel serial {serial}"
    _rel_web.commit_and_push(args.checkout, branch, message, token, staged=staged)
    print(_rel_web.open_pull_request(branch, version=inputs.version, serial=serial, token=token))
    return 0
