"""AT-S1 to AT-S7: a release bundle carries its SBOM, `LICENSE.md` and `NOTICE`.

The SBOM inventory is read from the stage's own `dist-info` records. The stub `sbom.sh` here records
its argv, environment and the pin list it was given; AT-S4 runs the real script (needs `uv`).
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest
from packaging_tools import build_bundle
from packaging_tools import stage_licences as sl
from packaging_tools.verified_install import StepFailed
from tests.unit.release._set_fixture import sbom_document
from tests.unit.release._stage_fixture import (
    MODEL_PIN,
    ROOT,
    install_spy,
    load_rel_inputs,
    make_interpreter_archive,
    model_wheel,
    ner_model,
    pin_archive,
    write_dist_info,
    write_installed,
)

VERSION = "1.0.0"
TARGET = "linux-x86_64"
SITE = Path("python/lib/python3.12/site-packages")
STUB = """#!/usr/bin/env bash
CTL="{ctl}"
n=$(ls "$CTL" | grep -c '\\.argv$')
printf '%s\\n' "$@" > "$CTL/call.$n.argv"
env | sort > "$CTL/call.$n.env"
if [ "$1" = "--validate" ]; then [ -f "$CTL/validate_fail" ] && exit 1; exit 0; fi
cp "$1" "$CTL/pins.seen"
[ -f "$CTL/gen_fail" ] && exit 1
[ -f "$CTL/no_output" ] && exit 0
cp "$CTL/sbom.json" "$2"
"""


@pytest.fixture(autouse=True)
def _no_wheel_notice_check(monkeypatch):
    """These tests fake the wheels (not real zips) and the install, so there is nothing to compare.
    `test_stage_licences.py` covers the check itself."""
    monkeypatch.setattr(sl, "check_stage_carries_wheel_notices", lambda stage, wheels: None)


def _write_dist(stage: Path, name: str, version: str) -> None:
    write_dist_info(stage / SITE, name, version)


def _fixture_stage(tmp_path: Path, dists: list[tuple[str, str]]) -> tuple[Path, Path]:
    """A stage holding the given distributions, and the checkout (a `pyproject.toml`) it is for."""
    stage, root = tmp_path / "stage", tmp_path / "checkout"
    stage.mkdir()
    root.mkdir()
    (root / "pyproject.toml").write_text('[project]\nname = "Decoy_CLI"\nversion = "1.0.0"\n')
    (stage / "BUNDLE_INFO.json").write_bytes(build_bundle.bundle_info_bytes(VERSION, TARGET))
    for name, version in dists:
        _write_dist(stage, name, version)
    return stage, root


def _refused(code: str, fn, *args, **kwargs) -> None:
    with pytest.raises(StepFailed) as err:
        fn(*args, **kwargs)
    assert err.value.code == code, err.value.code
    assert err.value.__cause__ is None and err.value.__context__ is None
    assert str(err.value) == code


# ---------------------------------------------------------------- AT-S1, AT-S6: stage_pins


def test_stage_pins_lists_the_installed_set_sorted_and_normalized(tmp_path):
    stage, root = _fixture_stage(
        tmp_path,
        [
            ("Decoy_Engine", "0.28.14"),
            ("Zope.Interface", "7.0RC1"),
            ("NumPy", "2.2.6"),
            ("decoy-cli", "1.0.0"),
            ("pip", "25.0"),
        ],
    )
    assert build_bundle.stage_pins(stage, root=root) == (
        "decoy-engine==0.28.14\nnumpy==2.2.6\npip==25.0\nzope-interface==7.0rc1\n"
    )


def test_stage_pins_ignores_the_host_python_minor(tmp_path):
    stage, root = _fixture_stage(tmp_path, [("decoy-cli", "1.0.0"), ("six", "1.17.0")])
    moved = stage / "python/lib/python3.9/site-packages"
    moved.parent.mkdir(parents=True)
    (stage / SITE).rename(moved)
    shutil.rmtree(stage / "python/lib/python3.12")
    assert build_bundle.stage_pins(stage, root=root) == "six==1.17.0\n"


def _metadata(stage: Path, text: str) -> None:
    (stage / SITE / "six-1.17.0.dist-info" / "METADATA").write_text(text)


def _dup_normalized(stage: Path) -> None:
    _write_dist(stage, "Foo_Bar", "1.0")
    _write_dist(stage, "foo-bar", "2.0")


def _root_version(stage: Path) -> None:
    shutil.rmtree(stage / SITE / "decoy_cli-1.0.0.dist-info")
    _write_dist(stage, "decoy-cli", "1.0.1")


_BREAKS = {
    "dup-normalized": _dup_normalized,
    "dup-root": lambda stage: _write_dist(stage, "Decoy.CLI", "1.0.0"),
    "no-root": lambda stage: shutil.rmtree(stage / SITE / "decoy_cli-1.0.0.dist-info"),
    "root-version": _root_version,
    "no-name": lambda stage: _metadata(stage, "Version: 1.17.0\n"),
    "no-version": lambda stage: _metadata(stage, "Name: six\n"),
    "bad-version": lambda stage: _metadata(stage, "Name: six\nVersion: not-a-version\n"),
    "no-metadata-file": lambda stage: (stage / SITE / "six-1.17.0.dist-info" / "METADATA").unlink(),
    "bad-name": lambda stage: _metadata(stage, "Name: --\nVersion: 1.0\n"),
    "kelvin-name": lambda stage: _metadata(stage, "Name: duc\u212adb\nVersion: 1.0\n"),
    "two-sites": lambda stage: (stage / "python/lib/python3.11/site-packages").mkdir(parents=True),
    "no-site": lambda stage: shutil.rmtree(stage / "python"),
    "no-bundle-info": lambda stage: (stage / "BUNDLE_INFO.json").unlink(),
}


def _break(stage: Path, how: str) -> None:
    _BREAKS[how](stage)


@pytest.mark.parametrize(
    "how",
    [
        "dup-normalized",
        "dup-root",
        "no-root",
        "root-version",
        "no-name",
        "no-version",
        "bad-version",
        "no-metadata-file",
        "bad-name",
        "kelvin-name",
        "two-sites",
        "no-site",
        "no-bundle-info",
    ],
)
def test_stage_pins_refuses_an_unusable_inventory(tmp_path, how):
    stage, root = _fixture_stage(tmp_path, [("decoy-cli", "1.0.0"), ("six", "1.17.0")])
    _break(stage, how)
    _refused("candidate_sbom_invalid", build_bundle.stage_pins, stage, root=root)


def test_stage_pins_refuses_a_checkout_without_a_project_name(tmp_path):
    stage, root = _fixture_stage(tmp_path, [("decoy-cli", "1.0.0")])
    (root / "pyproject.toml").write_text("[tool.x]\n")
    _refused("candidate_sbom_invalid", build_bundle.stage_pins, stage, root=root)


# ---------------------------------------------------------------- AT-S2, AT-S3, AT-S5, AT-S7


class Built:
    """The release path (`_rel_inputs.stage`) over a stub interpreter and a stub `sbom.sh`."""

    def __init__(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        self.rel = load_rel_inputs()
        self.tmp_path = tmp_path
        self.root = tmp_path / "checkout"
        self.ctl = tmp_path / "sbom-ctl"
        (self.root / "scripts" / "release").mkdir(parents=True)
        self.ctl.mkdir()
        (self.root / "pyproject.toml").write_text(
            f'[project]\nname = "decoy-cli"\nversion = "{VERSION}"\n'
        )
        (self.root / "scripts" / "release" / "sbom.sh").write_text(STUB.format(ctl=self.ctl))
        (self.ctl / "sbom.json").write_text(json.dumps(sbom_document(VERSION)), encoding="utf-8")
        uv = tmp_path / "bin" / "uv"
        uv.parent.mkdir()
        uv.write_text("#!/bin/sh\nexit 0\n")
        uv.chmod(0o755)
        monkeypatch.setenv("PATH", f"{uv.parent}{os.pathsep}{os.environ['PATH']}")
        monkeypatch.setattr(self.rel, "ROOT", self.root)
        self.installs: list[dict] = []
        monkeypatch.setattr(
            build_bundle,
            "subprocess",
            install_spy(self.installs, extra_dists=(("NumPy", "2.5.5"), ("pip", "25.0"))),
        )
        self.py = make_interpreter_archive(tmp_path, tmp_path / "ctl")
        pin_archive(monkeypatch, self.py)
        self.inputs = self.rel.ReleaseInputs(
            "native-v0.1.0", "0.1.0", "3.12.16", ner_model(self.rel)
        )

    def stage(self, out: str = "out") -> Path:
        return self.rel.stage(
            version=VERSION,
            target=TARGET,
            python_archive=self.py,
            wheels=[model_wheel(self.tmp_path / "models")],
            out_dir=self.tmp_path / out,
            inputs=self.inputs,
        )


@pytest.fixture
def built(tmp_path, monkeypatch):
    return Built(tmp_path, monkeypatch)


def test_the_stage_carries_the_sbom_and_the_legal_files(built, monkeypatch):
    monkeypatch.setenv("DECOY_SEED_SECRET", "seeded-secret")
    stage = built.stage()
    for name in (build_bundle.SBOM_NAME, "LICENSE.md", "NOTICE"):
        assert (stage / name).is_file(), name
    assert (stage / build_bundle.SBOM_NAME).read_bytes() == (built.ctl / "sbom.json").read_bytes()
    listed = {e["path"] for e in json.loads((stage / "manifest.json").read_bytes())["files"]}
    assert {build_bundle.SBOM_NAME, "LICENSE.md", "NOTICE"} <= listed
    assert build_bundle.stage_tree_clean(stage, version=VERSION, target=TARGET)
    seen = (built.ctl / "pins.seen").read_text()
    assert seen == "numpy==2.5.5\n"  # pip is removed after the install
    assert seen == build_bundle.stage_pins(stage, root=built.root)
    calls = sorted(built.ctl.glob("call.*.env"))
    assert len(calls) == 2
    for env_file in calls:
        assert "DECOY_SEED_SECRET" not in env_file.read_text()
    assert not any(stage.rglob("__pycache__"))
    # Neither the pin list nor the tool output is left inside the stage.
    assert {p.name for p in stage.iterdir()} == {
        "BUNDLE_INFO.json",
        "LICENCE_REVIEW.json",
        "LICENSE.md",
        "NOTICE",
        "THIRD_PARTY_LICENSES",
        "decoy",
        "manifest.json",
        "python",
        build_bundle.SBOM_NAME,
    }


@pytest.mark.parametrize(
    ("flag", "code"),
    [
        ("gen_fail", "release_tool_failed"),
        ("no_output", "candidate_sbom_invalid"),
        ("validate_fail", "candidate_sbom_invalid"),
    ],
)
def test_a_failing_sbom_tool_returns_no_stage(built, flag, code):
    (built.ctl / flag).write_text("")
    with pytest.raises(StepFailed) as err:
        built.stage()
    assert err.value.code == code


def test_an_sbom_for_another_version_returns_no_stage(built):
    (built.ctl / "sbom.json").write_text(json.dumps(sbom_document("0.1.0")), encoding="utf-8")
    with pytest.raises(StepFailed) as err:
        built.stage()
    assert err.value.code == "candidate_sbom_invalid"


def test_the_release_path_copies_the_legal_files_byte_for_byte(built):
    stage = built.stage()
    for name in ("LICENSE.md", "NOTICE"):
        assert (stage / name).read_bytes() == (ROOT / name).read_bytes()


def test_two_release_builds_give_identical_archive_bytes(built):
    first, second = built.stage("a"), built.stage("b")
    one = build_bundle.finish_bundle(first, out_dir=built.tmp_path / "a")
    two = build_bundle.finish_bundle(second, out_dir=built.tmp_path / "b")
    assert one["tarball"].read_bytes() == two["tarball"].read_bytes()
    assert not any(first.rglob("__pycache__"))


# ---------------------------------------------------------------- AT-S3: the dev path too


@pytest.fixture
def dev_parts(tmp_path, monkeypatch):
    monkeypatch.setattr(build_bundle, "_run", lambda cmd, env=None: write_installed(cmd[0]))
    wheels = tmp_path / "wheels"
    wheels.mkdir()
    archive = make_interpreter_archive(tmp_path, tmp_path / "ctl")
    pin_archive(monkeypatch, archive)
    return {"python_archive": archive, "wheels_dir": wheels}


def test_the_dev_bundle_has_the_legal_files_and_no_sbom(dev_parts, tmp_path):
    made = build_bundle.build_bundle(
        version=VERSION, target=TARGET, out_dir=tmp_path / "out", ner_model=MODEL_PIN, **dev_parts
    )
    stage = made["stage"]
    for name in ("LICENSE.md", "NOTICE"):
        assert (stage / name).read_bytes() == (ROOT / name).read_bytes()
    assert not (stage / build_bundle.SBOM_NAME).exists()


@pytest.mark.parametrize("missing", ["LICENSE.md", "NOTICE"])
def test_a_missing_legal_file_is_a_coded_refusal(dev_parts, tmp_path, monkeypatch, missing):
    fake_root = tmp_path / "repo"
    fake_root.mkdir()
    for name in ("LICENSE.md", "NOTICE"):
        if name != missing:
            shutil.copy(ROOT / name, fake_root / name)
    monkeypatch.setattr(build_bundle, "REPO_ROOT", fake_root)
    _refused(
        "bundle_legal_file_missing",
        build_bundle.assemble_stage,
        version=VERSION,
        target=TARGET,
        out_dir=tmp_path / "out",
        ner_model=MODEL_PIN,
        **dev_parts,
    )


def test_add_sbom_rewrites_the_manifest_from_the_stage_itself(dev_parts, tmp_path):
    stage = build_bundle.assemble_stage(
        version=VERSION, target=TARGET, out_dir=tmp_path / "out", ner_model=MODEL_PIN, **dev_parts
    )
    build_bundle.add_sbom(stage, b'{"a": 1}')
    assert (stage / build_bundle.SBOM_NAME).read_bytes() == b'{"a": 1}'
    assert build_bundle.stage_tree_clean(stage, version=VERSION, target=TARGET)


# ---------------------------------------------------------------- AT-S4: the real tool


def test_the_real_tool_describes_the_installed_set(tmp_path):
    assert shutil.which("uv"), "uv is required on PATH to run the SBOM tests"
    stage, root = _fixture_stage(
        tmp_path,
        [
            ("decoy-cli", "1.0.0"),
            ("six", "1.17.0"),
            ("Typing_Extensions", "4.12.2"),
            ("pip", "25.0"),
        ],
    )
    pins = tmp_path / "pins.txt"
    pins.write_text(build_bundle.stage_pins(stage, root=root))
    script = ROOT / "scripts" / "release" / "sbom.sh"
    outs = []
    for number in (1, 2):
        out = tmp_path / f"sbom-{number}.json"
        done = subprocess.run(
            ["bash", str(script), str(pins), str(out)], capture_output=True, text=True, check=False
        )
        assert done.returncode == 0, done.stderr
        outs.append(out)
    assert outs[0].read_bytes() == outs[1].read_bytes()
    components = json.loads(outs[0].read_text())["components"]
    got = {(c["name"], c["version"]) for c in components}
    assert got == {("six", "1.17.0"), ("typing-extensions", "4.12.2"), ("pip", "25.0")}
    checked = subprocess.run(
        ["bash", str(script), "--validate", str(outs[0])],
        capture_output=True,
        text=True,
        check=False,
    )
    assert checked.returncode == 0, checked.stderr


def test_builder_arguments_parse_without_a_toml_reader(monkeypatch):
    """`--help` must not need `tomllib` or `tomli`: only the stage inventory reads pyproject."""
    import importlib
    import sys

    import packaging_tools

    # The fresh import also rebinds the package attribute; restore it so later tests that patch
    # `build_bundle` patch the module the release code imports.
    monkeypatch.setattr(packaging_tools, "build_bundle", build_bundle)
    monkeypatch.setitem(sys.modules, "tomllib", None)
    monkeypatch.setitem(sys.modules, "tomli", None)
    monkeypatch.delitem(sys.modules, "packaging_tools.build_bundle", raising=False)
    fresh = importlib.import_module("packaging_tools.build_bundle")
    with pytest.raises(SystemExit) as done:
        fresh.main(["--help"])
    assert done.value.code == 0
