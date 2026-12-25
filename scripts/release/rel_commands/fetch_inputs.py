"""`fetch-inputs`: download the pinned release inputs of one target.

Output under `--out`: `archive/<file>` (the interpreter archive), `python/` (its tree),
`closure/`, `native/`, `model/` and `engine/`. It reads no private key. Every download is checked
by the function that makes it, against a committed digest, signature or commit.
"""

from __future__ import annotations

import argparse
import tomllib
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import _rel_inputs
import _rel_key
from packaging_tools import release_net
from packaging_tools.verified_install import StepFailed
from scripts.dev import fetch_ci_binary


def add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--target", required=True, choices=sorted(_rel_inputs.TARGET_TAGS))
    parser.add_argument("--out", required=True, type=Path)


def _interpreter_entry(policy: dict[str, Any], target: str) -> dict[str, str]:
    """The one `[[binary_tool]]` entry of ``target``'s interpreter. Its name and its URL must both
    be the target's, so a mixed-up registry is refused before anything is downloaded."""
    found = [t for t in policy["binary_tool"] if t["name"] == f"python-{target}"]
    if len(found) != 1 or _rel_inputs.TARGET_TAGS[target].triple not in found[0]["url"]:
        raise StepFailed("interpreter_target_mismatch")
    return found[0]


def run(args: argparse.Namespace) -> int:
    target, root = args.target, _rel_inputs.ROOT
    inputs = _rel_inputs.read_inputs()
    public_pem = _rel_key.committed_pin()
    policy = tomllib.loads((root / "ci" / "install-policy.toml").read_text(encoding="utf-8"))
    entry = _interpreter_entry(policy, target)
    out = _rel_inputs._fresh_dir(args.out)
    archive = out / "archive" / urlsplit(entry["url"]).path.rsplit("/", 1)[-1]
    tree = fetch_ci_binary.fetch_tree(entry, out, keep=archive)
    # The extracted interpreter must be the target's before it runs `pip download`.
    _rel_inputs._check_interpreter(tree / "bin" / "python3", target, inputs)
    _rel_inputs.download_closure(
        target=target,
        lock=root / policy["locks"][f"release_{target.replace('-', '_')}"],
        dest=out / "closure",
        inputs=inputs,
        python_src=tree,
    )
    source = release_net.ReleaseAssets()
    _rel_inputs.fetch_native_wheel(
        source, target=target, inputs=inputs, dest=out / "native", public_pem=public_pem
    )
    _rel_inputs.fetch_ner_model(source, inputs=inputs, dest=out / "model")
    _rel_inputs.fetch_engine_source(dev_lock=root / "requirements-dev.lock", dest=out / "engine")
    return 0
