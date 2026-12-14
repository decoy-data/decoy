"""Shared fixtures for the release input tests: a fake interpreter tree, a fake pip install and the
loader for `scripts/release/_rel_inputs.py` (a script directory, so it has no package name)."""

from __future__ import annotations

import hashlib
import importlib.util
import subprocess
import sys
import types
from pathlib import Path
from typing import Any

from packaging.requirements import Requirement

ROOT = Path(__file__).resolve().parents[3]
INSTALLED = Path("lib/python3.12/site-packages/decoy/__init__.py")
MODEL_NAME, MODEL_VERSION = "en_core_web_sm", "3.8.0"
MODEL_ASSET = f"{MODEL_NAME}-{MODEL_VERSION}-py3-none-any.whl"
MODEL_PIN = f"{MODEL_NAME}=={MODEL_VERSION}"
MODEL_BYTES = b"model wheel bytes"


def ner_model(rel: types.ModuleType) -> object:
    """A `NerModel` whose hash is the one of ``MODEL_BYTES``, for stages built on fake wheels."""
    return rel.NerModel(
        MODEL_NAME,
        MODEL_VERSION,
        f"{MODEL_NAME}-{MODEL_VERSION}",
        MODEL_ASSET,
        hashlib.sha256(MODEL_BYTES).hexdigest(),
        ">=3.8.0,<3.9.0",
    )


def model_wheel(directory: Path) -> Path:
    """The fake model wheel the stage requires among its inputs."""
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / MODEL_ASSET
    path.write_bytes(MODEL_BYTES)
    return path


def load_rel_inputs() -> types.ModuleType:
    """Import `_rel_inputs` by path, the way `test_record_smoke.py` imports its script."""
    if "_rel_inputs" in sys.modules:
        return sys.modules["_rel_inputs"]
    spec = importlib.util.spec_from_file_location(
        "_rel_inputs", ROOT / "scripts" / "release" / "_rel_inputs.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["_rel_inputs"] = module
    spec.loader.exec_module(module)
    return module


def make_interpreter(
    root: Path, ctl: Path, version: str = "Python 3.12.16", platform: str = "linux-x86_64"
) -> Path:
    """A fake standalone interpreter: a shell stub for `bin/python3`, one data file and one
    internal symlink. The stub answers `--version` from `ctl/version`. For any other call it
    writes its arguments and `DECOY_SEED_SECRET` to `ctl` and exits with the code in `ctl/exit`."""
    ctl.mkdir(parents=True, exist_ok=True)
    (ctl / "version").write_text(version + "\n", encoding="utf-8")
    (ctl / "exit").write_text("0\n", encoding="utf-8")
    (ctl / "platform").write_text(platform + "\n", encoding="utf-8")
    (root / "bin").mkdir(parents=True)
    (root / "lib").mkdir()
    stub = root / "bin" / "python3"
    stub.write_text(
        "#!/bin/sh\n"
        f'CTL="{ctl}"\n'
        'if [ "$1" = "--version" ]; then cat "$CTL/version"; exit 0; fi\n'
        'if [ "$1" = "-I" ] && [ "$2" = "-c" ]; then cat "$CTL/platform"; exit 0; fi\n'
        'printf \'%s\\n\' "$@" > "$CTL/argv"\n'
        'printenv DECOY_SEED_SECRET > "$CTL/secret"\n'
        'exit "$(cat "$CTL/exit")"\n',
        encoding="utf-8",
    )
    stub.chmod(0o755)
    (root / "bin" / "python").symlink_to("python3")
    (root / "lib" / "data.txt").write_text("interpreter data\n", encoding="utf-8")
    return root


def write_installed(python_bin: str | Path) -> None:
    """What a real `pip install` leaves in the interpreter tree, reduced to one file."""
    target = Path(python_bin).parent.parent / INSTALLED
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text("installed\n", encoding="utf-8")


def write_dist_info(site: Path, name: str, version: str) -> None:
    """The `dist-info` record `pip install` leaves in ``site`` for one distribution (METADATA and a licence file)."""
    record = site / f"{name.replace('-', '_')}-{version}.dist-info"
    record.mkdir(parents=True, exist_ok=True)
    (record / "METADATA").write_text(
        f"Metadata-Version: 2.1\nName: {name}\nVersion: {version}\n", encoding="utf-8"
    )
    (record / "LICENSE").write_text("licence text\n", encoding="utf-8")


def install_spy(
    calls: list[dict[str, Any]], extra_dists: tuple[tuple[str, str], ...] = ()
) -> types.SimpleNamespace:
    """A stand-in for the `subprocess` module of `build_bundle`: records each call and writes
    the fake installed file, the `dist-info` of the root (the version of its `decoy-cli[...]==` pin)
    and of each name and version in ``extra_dists``."""

    def run(cmd: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
        links = Path(cmd[cmd.index("--find-links") + 1])
        calls.append(
            {"argv": list(cmd), "links": sorted(p.name for p in links.iterdir()), **kwargs}
        )
        write_installed(cmd[0])
        root = next(
            req
            for req in (Requirement(arg) for arg in cmd[cmd.index("--find-links") + 2 :])
            if req.name == "decoy-cli"
        )
        (spec,) = root.specifier
        site = Path(cmd[0]).parent.parent / "lib/python3.12/site-packages"
        write_dist_info(site, "decoy-cli", spec.version)
        for name, version in extra_dists:
            write_dist_info(site, name, version)
        return subprocess.CompletedProcess(cmd, 0, "", "")

    return types.SimpleNamespace(run=run, PIPE=subprocess.PIPE)
