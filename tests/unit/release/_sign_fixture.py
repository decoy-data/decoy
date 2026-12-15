"""A temp checkout, three packed stages and one wheel for the `sign_set` tests.

`build_run` makes a git tree that holds the files `sign_set` reads from `_rel_inputs.ROOT`, a stub
`sbom.sh` that records each call, a stub `uv` on `PATH`, and the release key in the environment of
the test. The key is a throwaway made by the `release_pins` fixture. No real key file is read.
"""

from __future__ import annotations

import datetime as dt
import json
import os
import subprocess
import zipfile
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

import pytest
from cryptography.hazmat.primitives import serialization
from packaging_tools import build_bundle
from packaging_tools.release_expectations import (
    PriorChannel,
    ReleaseExpectations,
    SetIdentity,
    document_policy,
)
from packaging_tools.verified_install import StepFailed
from tests.conftest import ReleasePins
from tests.unit.release._rel_loader import load_rel
from tests.unit.release._set_fixture import PIN_DIR, TARGETS, sbom_document, target_dependency
from tests.unit.release._stage_fixture import write_dist_info, write_receipt

from decoy.distribution import manifest as manifest_mod
from decoy.distribution import release_identity
from decoy.distribution.signing import canonical_bytes

rel_inputs = load_rel("_rel_inputs")
rel_key = load_rel("_rel_key")
load_rel("_rel_chain")  # `_rel_signset` imports its siblings by name
load_rel("sbom_checks")
signset = load_rel("_rel_signset")

ENGINE_TAG = "v0.28.14"
ENGINE_COMMIT = "b" * 40
SITE = "python/lib/python3.12/site-packages"
LEGAL = {"LICENSE.md": b"licence text\n", "NOTICE": b"notice text\n"}
SBOM_STUB = """#!/usr/bin/env bash
CTL="{ctl}"
n=$(ls "$CTL" | grep -c '\\.argv$')
printf '%s\\n' "$@" > "$CTL/call.$n.argv"
env | sort > "$CTL/call.$n.env"
pwd > "$CTL/call.$n.cwd"
if [ "$1" = "--validate" ]; then
  [ -f "$CTL/validate_fail" ] && exit 1
  # Stands in for the schema check: the real one is run in test_sign_set_sbom_schema.py.
  grep -q '"specVersion": "1.6"' "$2" || exit 1
  exit 0
fi
[ -f "$CTL/gen_fail" ] && exit 1
[ -f "$CTL/no_output" ] && exit 0
cp "$CTL/sbom.json" "$2"
"""


def git(root: Path, *args: str) -> str:
    done = subprocess.run(
        ["git", "-C", str(root), "-c", "user.name=t", "-c", "user.email=t@example.test", *args],
        check=True,
        capture_output=True,
        text=True,
    )
    return done.stdout.strip()


def private_pem(key) -> str:
    return key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    ).decode("ascii")


@dataclass
class Run:
    root: Path
    ctl: Path
    work: Path
    pins: ReleasePins
    version: str
    tag: str
    ids: SetIdentity
    out: Path
    wheels: list[Path]
    run_created: dt.datetime
    prior: PriorChannel
    tars: list[Path] = field(default_factory=list)
    manifests: dict[str, bytes] = field(default_factory=dict)
    sboms: dict[str, bytes] = field(default_factory=dict)
    key_calls: list[int] = field(default_factory=list)

    def kwargs(self) -> dict:
        return {
            "tag": self.tag,
            "stage_tars": list(self.tars),
            "wheels": list(self.wheels),
            "out_dir": self.out,
            "ids": self.ids,
            "run_created": self.run_created,
            "prior": self.prior,
        }

    def sign(self, **over):
        return signset.sign_set(**{**self.kwargs(), **over})

    def refused(self, code: str, **over) -> None:
        with pytest.raises(StepFailed) as err:
            self.sign(**over)
        assert err.value.code == code, err.value.code

    def expected(self) -> ReleaseExpectations:
        """Built from the fixture inputs, never from the set under check."""
        policy = document_policy(self.run_created, self.prior)
        return ReleaseExpectations(
            self.version, self.ids, policy, dict(self.manifests), dict(self.sboms)
        )

    def sbom_calls(self) -> list[tuple[list[str], dict[str, str]]]:
        """Each call the stub `sbom.sh` saw: its argv and the environment it ran in."""
        found = []
        for argv in sorted(self.ctl.glob("call.*.argv"), key=lambda p: int(p.name.split(".")[1])):
            env = dict(
                line.split("=", 1) for line in argv.with_suffix(".env").read_text().splitlines()
            )
            found.append((argv.read_text().splitlines(), env))
        return found

    def make_stage(
        self,
        target: str,
        *,
        mutate: Callable[[Path], None] | None = None,
        main_pin: bytes | None = None,
        backup_pin: bytes | None = None,
        pool_wheels: tuple[Path, ...] = (),
    ) -> Path:
        """One packed stage: the pin files (the committed ones unless a cell passes others), the
        legal files of the checkout, one dependency, and an SBOM that lists exactly that
        dependency. ``mutate`` runs before the manifest, so a cell's change is manifest-consistent."""
        stage = self.work / f"src-{target}-{len(self.tars)}"
        pin_dir = stage / PIN_DIR
        pin_dir.mkdir(parents=True)
        (stage / "payload.txt").write_bytes(b"payload\n")
        info = build_bundle.bundle_info_bytes(self.version, target)
        (stage / "BUNDLE_INFO.json").write_bytes(info)
        for runnable in (stage / "decoy", stage / "python" / "bin" / "python3"):
            runnable.parent.mkdir(parents=True, exist_ok=True)
            runnable.write_bytes(b"#!/bin/sh\n")
            runnable.chmod(0o755)
        main = main_pin or self.pins.main_file.read_bytes()
        backup = backup_pin or self.pins.backup_file.read_bytes()
        (pin_dir / "release_key.pub.pem").write_bytes(main)
        (pin_dir / "release_backup_key.pub.pem").write_bytes(backup)
        for name, text in LEGAL.items():
            (stage / name).write_bytes(text)
        dependency = target_dependency(target)
        write_dist_info(stage / SITE, "decoy-cli", self.version)
        write_dist_info(stage / SITE, *dependency)
        document = sbom_document(self.version, (dependency,))
        sbom = json.dumps(document).encode("utf-8")
        (stage / build_bundle.SBOM_NAME).write_bytes(sbom)
        self.sboms[target] = sbom
        if mutate is not None:
            mutate(stage)
        write_receipt(stage, target, pool_wheels)
        manifest = manifest_mod.compute_manifest(stage, version=self.version, target=target)
        (stage / manifest_mod.MANIFEST_NAME).write_bytes(canonical_bytes(manifest))
        self.manifests[target] = canonical_bytes(manifest)
        tar = rel_inputs.pack_stage(stage, self.work / f"stage-{target}-{len(self.tars)}.tar")
        self.tars.append(tar)
        return tar


def _wheel(path: Path, version: str) -> Path:
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr(
            f"decoy_cli-{version}.dist-info/METADATA",
            f"Metadata-Version: 2.1\nName: decoy_cli\nVersion: {version}\n",
        )
    return path


def build_run(
    tmp_path: Path, pins: ReleasePins, monkeypatch: pytest.MonkeyPatch, *, version: str = "1.0.0"
) -> Run:
    """A checkout with one commit, a stub `sbom.sh`, the key in the environment, and three stages."""
    root, ctl, work = tmp_path / "checkout", tmp_path / "ctl", tmp_path / "work"
    for d in (root / "src" / "decoy", root / "scripts" / "release", ctl, work, tmp_path / "bin"):
        d.mkdir(parents=True)
    project = f'[project]\nname = "decoy-cli"\nversion = "{version}"\n'
    (root / "pyproject.toml").write_text(project + 'dependencies = ["decoy-engine==0.28.14"]\n')
    (root / "src" / "decoy" / "_version.py").write_text(f'__version__ = "{version}"\n')
    (root / "requirements-dev.lock").write_text(
        f"decoy-engine @ git+https://github.com/{release_identity.ENGINE_REPO}@{ENGINE_COMMIT}\n"
    )
    (root / "requirements-certified.txt").write_text("alpha==1.0\n")
    for name, text in LEGAL.items():
        (root / name).write_bytes(text)
    (root / "scripts" / "release" / "sbom.sh").write_text(SBOM_STUB.format(ctl=ctl))
    # `sign_set` generates no SBOM; it runs the validator only. Every call shows in `sbom_calls`.
    (ctl / "sbom.json").write_text(json.dumps(sbom_document(version)), encoding="utf-8")
    git(root, "init", "-q", "-b", "main")
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "release inputs")
    uv = tmp_path / "bin" / "uv"
    uv.write_text("#!/bin/sh\nexit 0\n")
    uv.chmod(0o755)
    monkeypatch.setenv("PATH", f"{uv.parent}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("DECOY_RELEASE_KEY_PEM", private_pem(pins.k1))
    monkeypatch.delenv("DECOY_RELEASE_KEY_FILE", raising=False)
    monkeypatch.setattr(rel_inputs, "ROOT", root)
    run = Run(
        root=root,
        ctl=ctl,
        work=work,
        pins=pins,
        version=version,
        tag=f"v{version}",
        ids=SetIdentity(git(root, "rev-parse", "HEAD"), ENGINE_TAG, ENGINE_COMMIT),
        out=tmp_path / "out",
        wheels=[_wheel(work / f"decoy_cli-{version}-py3-none-any.whl", version)],
        run_created=dt.datetime.now(dt.timezone.utc),
        prior=PriorChannel.first_release(),
    )
    real_key = rel_key.release_key

    def counted():
        run.key_calls.append(1)
        return real_key()

    monkeypatch.setattr(rel_key, "release_key", counted)
    for target in TARGETS:
        run.make_stage(target)
    return run
