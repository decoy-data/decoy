"""`build-stage`: build one target's unsigned stage from the fetched inputs.

Input is the `--out` folder of `fetch-inputs`. Output is flat under `--out`: `stage-<target>.tar`,
the CLI wheel, `manifest.json` and `sbom.cdx.json`. The tag is `GITHUB_REF_NAME`. It reads no
private key.
"""

from __future__ import annotations

import argparse
import os
import shutil
import tempfile
from pathlib import Path

import _rel_chain
import _rel_inputs
from packaging.utils import parse_wheel_filename
from packaging_tools import build_bundle, candidate
from packaging_tools.verified_install import StepFailed

from decoy.distribution import manifest as manifest_mod


def add_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--target", required=True, choices=sorted(_rel_inputs.TARGET_TAGS))
    parser.add_argument("--inputs", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)


def _files(folder: Path, pattern: str) -> list[Path]:
    """The files of one fetched input. An input that is absent or empty is refused."""
    found = sorted(folder.glob(pattern))
    if not found:
        raise StepFailed("candidate_set_incomplete")
    return found


def run(args: argparse.Namespace) -> int:
    tag = os.environ.get("GITHUB_REF_NAME", "")
    version = _rel_chain.check_version(tag)
    target, source = args.target, args.inputs.resolve()
    inputs = _rel_inputs.read_inputs()
    archive = _files(source / "archive", "*")[0]
    _files(source / "engine", "*")
    fetched = [*_files(source / "closure", "*.whl"), *_files(source / "native", "*.whl")]
    # An absent model is left to `stage`, which names it.
    fetched += sorted((source / "model").glob("*.whl"))
    out = _rel_inputs._fresh_dir(args.out)
    with tempfile.TemporaryDirectory(prefix="decoy-build-") as tmp:
        work = Path(tmp).resolve()
        built = _rel_inputs.build_wheels(
            sources=[_rel_inputs.ROOT, source / "engine"], dest=work / "wheels"
        )
        staged = _rel_inputs.stage(
            version=version,
            target=target,
            python_archive=archive,
            wheels=[*built, *fetched],
            out_dir=work / "stage",
            inputs=inputs,
        )
        installed = _rel_chain.installed_version(staged / "python" / "bin" / "python3")
        _rel_chain.check_version(
            tag, tree=_rel_inputs.ROOT, wheels=built, stages=[staged], installed=[installed]
        )
        for wheel in built:
            if parse_wheel_filename(wheel.name)[0] == candidate.CLI_ROOT:
                shutil.copyfile(wheel, out / wheel.name)
        _rel_inputs.pack_stage(staged, out / f"stage-{target}.tar")
        shutil.copyfile(staged / manifest_mod.MANIFEST_NAME, out / "manifest.json")
        shutil.copyfile(staged / build_bundle.SBOM_NAME, out / "sbom.cdx.json")
    return 0
