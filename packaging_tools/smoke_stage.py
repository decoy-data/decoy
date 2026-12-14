"""Build one signed bundle for the smoke through the one signing path.

`_rel_inputs.stage` assembles the stage (interpreter and model checks, offline install, SBOM, native
self-check) and `build_bundle.finish_bundle` signs and packs it. The smoke runs this module from its
disposable copy of the checkout, so `scripts/release/_rel_inputs.py`, `sbom.sh` and the release
inputs all come from that copy. Every input `stage` needs but cannot name well is checked first, so
a missing one stops the run with a message that names it. Nothing is skipped.
"""

from __future__ import annotations

import argparse
import importlib.util
import shutil
import subprocess
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

from packaging_tools import build_bundle, sign_release
from packaging_tools._verified_install import StepFailed

ROOT = Path(__file__).resolve().parents[1]


def load_rel_inputs(root: Path = ROOT) -> ModuleType:
    """`scripts/release/_rel_inputs.py` of ``root``, loaded by path (a script directory has no
    package name)."""
    spec = importlib.util.spec_from_file_location(
        "_rel_inputs", root / "scripts" / "release" / "_rel_inputs.py"
    )
    if spec is None or spec.loader is None:
        raise SystemExit("smoke: cannot load scripts/release/_rel_inputs.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules["_rel_inputs"] = module
    spec.loader.exec_module(module)
    return module


def missing_stage_input(inputs: Any, python_src: Path, wheels: Path) -> str | None:
    """The first input `_rel_inputs.stage` needs that is absent, named for the operator, or None."""
    if shutil.which("bash") is None or shutil.which("uv") is None:
        return "bash and uv on PATH (scripts/release/sbom.sh runs both from the repo root)"
    ran = subprocess.run(
        [str(python_src / "bin" / "python3"), "--version"],
        capture_output=True,
        text=True,
        check=False,
    )
    if ran.stdout.strip() != f"Python {inputs.python}":
        return f"--python must be CPython {inputs.python} exactly (release_inputs.toml `python`)"
    if not (wheels / inputs.ner_model.asset).is_file():
        return f"the pinned NER model wheel {inputs.ner_model.asset} in --wheels"
    return None


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="smoke_stage")
    ap.add_argument("--version", required=True)
    ap.add_argument("--target", required=True)
    ap.add_argument("--python", required=True, help="the pinned standalone CPython dir")
    ap.add_argument("--wheels", required=True, help="wheels dir with the full closure and model")
    ap.add_argument("--out", required=True)
    args = ap.parse_args(argv)
    python_src, wheels, out = Path(args.python), Path(args.wheels), Path(args.out)

    rel = load_rel_inputs()
    inputs = rel.read_inputs()
    missing = missing_stage_input(inputs, python_src, wheels)
    if missing is not None:
        sys.stderr.write(f"smoke: cannot build the bundle, missing {missing}\n")
        return 2
    try:
        stage = rel.stage(
            version=args.version,
            target=args.target,
            python_src=python_src,
            wheels=sorted(wheels.glob("*.whl")),
            out_dir=out / "stage",
            inputs=inputs,
        )
        key = sign_release.load_private_key()
        build_bundle.finish_bundle(stage, out_dir=out, private_key=key)
    except StepFailed as refused:
        sys.stderr.write(f"smoke: the bundle build was refused ({refused.code})\n")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
