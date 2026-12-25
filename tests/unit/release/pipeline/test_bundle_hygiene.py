"""`finish_bundle` refuses a bundle that holds a hit of `ci/hygiene.toml`, and leaves nothing
behind that could be published."""

from __future__ import annotations

from pathlib import Path

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from packaging_tools import build_bundle
from packaging_tools.verified_install import StepFailed
from tests.unit.release._stage_fixture import (
    MODEL_PIN,
    fake_install,
    make_interpreter_archive,
    pin_archive,
)

VERSION = "1.0.0"
TARGET = "linux-x86_64"
TOP = f"decoy-{VERSION}-{TARGET}"
# Spelled in parts: the written name would itself be a hit of the hygiene rule.
DENIED = "python/lib/python3.12/site-packages/decoy/AGEN" + "TS.md"
MARKER = "Co" + "dex"
OURS = "python/lib/python3.12/site-packages/decoy/notes.py"
THEIRS = "python/lib/python3.12/site-packages/numpy/notes.py"


def _stage(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, *, denied: bool, marked: str = ""
) -> Path:
    """A sealed stage. With ``denied`` or ``marked`` the install step also leaves a file, so the
    manifest and the licence receipt cover it and only the hygiene rule can refuse the stage."""

    def install(cmd: list[str], env: dict[str, str] | None = None) -> None:
        fake_install(cmd, env)
        if denied:
            (Path(cmd[0]).parents[2] / DENIED).write_text("x\n", encoding="utf-8")
        if marked:
            path = Path(cmd[0]).parents[2] / marked
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(f"# {MARKER}\n", encoding="utf-8")

    monkeypatch.setattr(build_bundle, "_run", install)
    wheels = tmp_path / "wheels"
    wheels.mkdir()
    archive = make_interpreter_archive(tmp_path, tmp_path / "ctl")
    pin_archive(monkeypatch, archive)
    stage = build_bundle.assemble_stage(
        version=VERSION,
        target=TARGET,
        python_archive=archive,
        wheels_dir=wheels,
        out_dir=tmp_path / "stage",
        ner_model=MODEL_PIN,
    )
    build_bundle.add_sbom(stage, b"{}")
    return stage


@pytest.mark.parametrize("signed", [True, False], ids=["signed", "unsigned"])
def test_a_denied_file_in_the_bundle_is_refused(tmp_path, monkeypatch, capsys, signed) -> None:
    stage = _stage(tmp_path, monkeypatch, denied=True)
    key = Ed25519PrivateKey.generate() if signed else None
    out = tmp_path / "out"
    out.mkdir()
    # A checksum left by an earlier run must not stay beside a refused build.
    (out / f"{TOP}.tar.gz.sha256").write_text("stale\n", encoding="utf-8")

    with pytest.raises(StepFailed) as err:
        build_bundle.finish_bundle(stage, out_dir=out, private_key=key)

    assert err.value.code == "bundle_internal_file"
    assert f"{DENIED}:0: class A deny-path" in capsys.readouterr().err
    assert list(out.iterdir()) == []


def test_a_clean_bundle_is_packed_and_signed(tmp_path, monkeypatch) -> None:
    stage = _stage(tmp_path, monkeypatch, denied=False)
    done = build_bundle.finish_bundle(
        stage, out_dir=tmp_path / "out", private_key=Ed25519PrivateKey.generate()
    )
    assert done["tarball"].is_file() and done["sig"].is_file()


@pytest.mark.parametrize("ours", [OURS, "python/bin/decoy"], ids=["package", "script"])
def test_a_marker_in_our_own_file_is_refused(tmp_path, monkeypatch, capsys, ours) -> None:
    stage = _stage(tmp_path, monkeypatch, denied=False, marked=ours)
    out = tmp_path / "out"

    with pytest.raises(StepFailed) as err:
        build_bundle.finish_bundle(stage, out_dir=out)

    assert err.value.code == "bundle_internal_file"
    assert f"{ours}:1: class B agent-name" in capsys.readouterr().err
    assert list(out.iterdir()) == []


def test_a_marker_in_a_third_party_package_is_not_ours(tmp_path, monkeypatch) -> None:
    stage = _stage(tmp_path, monkeypatch, denied=False, marked=THEIRS)
    done = build_bundle.finish_bundle(stage, out_dir=tmp_path / "out")
    assert done["tarball"].is_file()


# A rule file that is absent, is not TOML, or holds a marker that does not compile.
BROKEN_RULES = {
    "missing": None,
    "not-toml": "[paths\n",
    "bad-pattern": "[paths]\ndeny = []\n[scan]\ndata = []\nexempt = []\n"
    "[[marker]]\nid = 'x'\nclass = 'B'\npattern = '('\n",
}


@pytest.mark.parametrize("rules", BROKEN_RULES.values(), ids=BROKEN_RULES.keys())
def test_an_unread_rule_file_refuses_the_bundle(tmp_path, monkeypatch, rules) -> None:
    stage = _stage(tmp_path, monkeypatch, denied=False)
    checkout = tmp_path / "checkout"
    (checkout / "ci").mkdir(parents=True)
    if rules is not None:
        (checkout / "ci" / "hygiene.toml").write_text(rules, encoding="utf-8")
    monkeypatch.setattr(build_bundle, "REPO_ROOT", checkout)
    out = tmp_path / "out"
    out.mkdir()
    # An archive of an earlier run must not stay under the release name either.
    (out / f"{TOP}.tar.gz").write_bytes(b"stale")

    with pytest.raises(StepFailed) as err:
        build_bundle.finish_bundle(stage, out_dir=out)

    assert err.value.code == "bundle_internal_file"
    assert list(out.iterdir()) == []
