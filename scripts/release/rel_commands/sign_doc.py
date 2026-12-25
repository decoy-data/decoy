"""`sign-doc`: the offline signer of the channel document.

It reads only the folder `sign-doc-inputs` wrote, anchored by the folder and inventory digests of
that job, and checks everything again before it loads the key. A `resign` that is not due writes nothing
and loads no key. It prints `changed=` and, for signed files, `channel_sha256=`, their digest as a
set for the publish job.
"""

from __future__ import annotations

import argparse
import os
from pathlib import Path

import _rel_key
import _rel_version
from packaging_tools import release_evidence


def add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--inputs", required=True, type=Path)
    parser.add_argument("--inventory-sha256", required=True)
    parser.add_argument("--inputs-sha256", required=True)
    parser.add_argument("--mode", required=True, choices=_rel_version.MODES)
    parser.add_argument("--version")
    parser.add_argument("--out", required=True, type=Path)


def run(args: argparse.Namespace) -> int:
    inputs = _rel_version.load_doc_inputs(
        args.inputs,
        inventory_sha256=args.inventory_sha256,
        inputs_sha256=args.inputs_sha256,
    )
    # The operator's mode and version, not the folder's, decide what is signed. A re-sign has no
    # version of its own.
    wanted = args.version
    if args.mode == _rel_version.RESIGN and wanted is None:
        wanted = inputs.version
    if (inputs.mode, inputs.version) != (args.mode, wanted):
        raise release_evidence.refused()
    data = _rel_version.next_document(
        inputs.mode, live=inputs.live, sealed=inputs.sealed, current=inputs.current
    )
    if (
        inputs.mode == _rel_version.RESIGN
        and inputs.live
        and not _rel_version.resign_due(inputs.live)
    ):
        print("changed=false")
        return 0
    if os.path.lexists(args.out):
        raise release_evidence.refused()
    digest = _rel_version.sign_channel(data, inputs.sealed, args.out, _rel_key.release_key())
    print("changed=true")
    print(f"channel_sha256={digest}")
    return 0
