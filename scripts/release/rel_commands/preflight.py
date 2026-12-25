"""`preflight`: may this tag run build a release?

It reads the `GITHUB_*` run facts and the checkout, and refuses at the first fact that is wrong.
It reads no private key and makes no network call. Each comparison is exact equality.
"""

from __future__ import annotations

import argparse
import os

import _rel_chain
import _rel_inputs
import _rel_key
from packaging_tools.verified_install import StepFailed

from decoy.distribution import release_identity


def add_arguments(parser: argparse.ArgumentParser) -> None:
    """No options: the run facts come from the variables GitHub sets."""


def run(args: argparse.Namespace) -> int:
    repository, event, ref, tag, sha = (
        os.environ.get(f"GITHUB_{name}", "")
        for name in ("REPOSITORY", "EVENT_NAME", "REF", "REF_NAME", "SHA")
    )
    if repository != release_identity.CLI_REPO or event != "push" or ref != f"refs/tags/{tag}":
        raise StepFailed("release_ref_refused")
    tagged = _rel_chain.tagged_commit(tag)
    head = _rel_inputs.git_text(["rev-parse", "--verify", "HEAD"])
    if not tagged == head == sha:
        raise StepFailed("release_ref_refused")
    _rel_chain.require_on_main(head)
    _rel_chain.check_version(tag, tree=_rel_inputs.ROOT)  # links 1 to 3
    _rel_key.committed_pin()  # a placeholder pin is refused; no private key is read
    return 0
