"""`admit`: may this dispatched run start, and with these inputs?

It is the first job of a `publish`, `resign` or `rollback`. The run must be a dispatch on main of
the CLI repository. Each mode takes exactly its own inputs: `publish` the version, the id of the
tag run and the approved `SHA256SUMS` digest, `rollback` the version, `resign` nothing. An empty
option is an input that was not filled in. For `publish` the tag must be on the first-parent line
of main, and `tag_commit=` is printed for the job that checks out the tagged tree. It reads no key
and makes no network call.
"""

from __future__ import annotations

import argparse
import os
import re

import _rel_chain
import _rel_version
from packaging_tools.verified_install import StepFailed

from decoy.distribution import release_identity

# The inputs of each mode, by option name, and the form of the two that are not a version.
_INPUTS = {
    _rel_version.PUBLISH: {"version", "run_id", "sums_sha256"},
    _rel_version.RESIGN: set(),
    _rel_version.ROLLBACK: {"version"},
}
_FORMS = {"run_id": re.compile(r"[1-9][0-9]*"), "sums_sha256": re.compile(r"[0-9a-f]{64}")}


def add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--mode", required=True, choices=_rel_version.MODES)
    for name in ("--version", "--run-id", "--sums-sha256"):
        parser.add_argument(name, default="")


def _check_inputs(args: argparse.Namespace) -> None:
    given = {name for name in ("version", *_FORMS) if getattr(args, name)}
    if given != _INPUTS[args.mode] or any(
        name in given and not form.fullmatch(getattr(args, name)) for name, form in _FORMS.items()
    ):
        raise StepFailed("dispatch_input_refused")


def run(args: argparse.Namespace) -> int:
    origin = [os.environ.get(f"GITHUB_{name}") for name in ("REPOSITORY", "EVENT_NAME", "REF")]
    if origin != [release_identity.CLI_REPO, "workflow_dispatch", "refs/heads/main"]:
        raise StepFailed("release_ref_refused")
    _check_inputs(args)
    if args.version:
        _rel_chain.version_from_tag(f"v{args.version}")
    if args.mode == _rel_version.PUBLISH:
        commit = _rel_chain.tagged_commit(f"v{args.version}")
        _rel_chain.require_on_main(commit)
        print(f"tag_commit={commit}")
    return 0
