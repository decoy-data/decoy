"""`sign-set`: sign the three stages into one release set. The one command of the tag run that
reads the signing key.

It makes no network call. Its inputs are local files: the downloaded stages and wheels, and the
sign inputs, whose prior document is authenticated again before the key is loaded. The sign
inputs must be those of this run (`GITHUB_RUN_ID`) and of its tag (`GITHUB_REF_NAME`), and every
link of the version chain must equal the tag.
"""

from __future__ import annotations

import argparse
import os
from pathlib import Path

import _rel_chain
import _rel_signset
from packaging_tools import release_evidence
from packaging_tools.verified_install import StepFailed


def add_arguments(parser: argparse.ArgumentParser) -> None:
    for name in ("--stages", "--wheels", "--inputs", "--out"):
        parser.add_argument(name, required=True, type=Path)


def run(args: argparse.Namespace) -> int:
    tag = os.environ.get("GITHUB_REF_NAME", "")
    version = _rel_chain.check_version(tag)
    inputs = release_evidence.load_sign_inputs(args.inputs)
    if (inputs.version, str(inputs.run_id)) != (version, os.environ.get("GITHUB_RUN_ID", "")):
        raise StepFailed("release_ref_refused")
    identity = _rel_signset.resolve_identity()
    # `download-artifact` puts each artifact in a folder of its own.
    _rel_signset.sign_set(
        tag=tag,
        stage_tars=sorted(args.stages.rglob("*.tar")),
        wheels=sorted(args.wheels.rglob("*.whl")),
        out_dir=args.out,
        ids=identity,
        run_created=inputs.created_at,
        prior=inputs.prior(),
    )
    return 0
