"""`sign-set`: sign the three stages into one release set. The one command of the tag run that
reads the signing key.

It makes no network call. Its inputs are local files: the downloaded stages and wheels, and the
sign inputs, whose prior document is authenticated again before the key is loaded. The version is
the one of the sign inputs, and every link of the version chain must equal it.
"""

from __future__ import annotations

import argparse
from pathlib import Path

import _rel_signset
from packaging_tools import release_evidence


def add_arguments(parser: argparse.ArgumentParser) -> None:
    for name in ("--stages", "--wheels", "--inputs", "--out"):
        parser.add_argument(name, required=True, type=Path)


def run(args: argparse.Namespace) -> int:
    inputs = release_evidence.load_sign_inputs(args.inputs)
    identity = _rel_signset.resolve_identity()
    # `download-artifact` puts each artifact in a folder of its own.
    _rel_signset.sign_set(
        tag=f"v{inputs.version}",
        stage_tars=sorted(args.stages.rglob("*.tar")),
        wheels=sorted(args.wheels.rglob("*.whl")),
        out_dir=args.out,
        ids=identity,
        run_created=inputs.created_at,
        prior=inputs.prior(),
    )
    return 0
