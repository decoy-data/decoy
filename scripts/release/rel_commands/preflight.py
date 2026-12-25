"""`preflight`: may this tag run build a release?

It reads the `GITHUB_*` run facts and the checkout, and refuses at the first fact that is wrong.
It holds no key and makes no network call. Each comparison is exact equality.
"""

from __future__ import annotations

import argparse
import os

import _rel_chain
import _rel_inputs
from packaging_tools.verified_install import StepFailed

from decoy.distribution import release_identity
from decoy.distribution import release_key as pin

_MAIN_REF = "refs/remotes/origin/main"


def add_arguments(parser: argparse.ArgumentParser) -> None:
    """No options: the run facts come from the variables GitHub sets."""


def run(args: argparse.Namespace) -> int:
    repository, event, ref, tag, sha = (
        os.environ.get(f"GITHUB_{name}", "")
        for name in ("REPOSITORY", "EVENT_NAME", "REF", "REF_NAME", "SHA")
    )
    if repository != release_identity.CLI_REPO or event != "push" or ref != f"refs/tags/{tag}":
        raise StepFailed("release_ref_refused")
    _rel_chain.check_version(tag)  # link 1: the grammar, before the name reaches git
    tagged = _rel_inputs.git_text(["rev-parse", "--verify", f"refs/tags/{tag}^{{commit}}"])
    head = _rel_inputs.git_text(["rev-parse", "--verify", "HEAD"])
    if not tagged == head == sha:
        raise StepFailed("release_ref_refused")
    # First parents only: a commit that came in through a merge was never the head of main.
    if head not in _rel_inputs.git_text(["rev-list", "--first-parent", _MAIN_REF]).splitlines():
        raise StepFailed("release_off_main")
    _rel_chain.check_version(tag, tree=_rel_inputs.ROOT)  # links 2 and 3
    try:
        pin.committed_main_pem()
    except pin.NoPinnedKeyError:
        raise StepFailed("preflight_placeholder_key") from None
    return 0
