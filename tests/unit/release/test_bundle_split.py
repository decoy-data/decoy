"""AT-P5: `build_bundle` splits into `assemble_stage` and `finish_bundle`, and a stage packed to a
tar and opened again is refused when it was altered or can write outside its destination."""

from __future__ import annotations

import io
import json
import tarfile
from pathlib import Path

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from packaging_tools import build_bundle
from packaging_tools._verified_install import StepFailed
from packaging_tools.stage_licences import check_runtime_record
from tests.unit.release._stage_fixture import (
    MODEL_PIN,
    fake_install,
    load_rel_inputs,
    make_interpreter_archive,
    pin_archive,
)

VERSION = "1.0.0"
TARGET = "linux-x86_64"
TOP = f"decoy-{VERSION}-{TARGET}"
# Member order of the archive the one-step `build_bundle` wrote before the split, recorded by
# running that code on this fixture, plus the two legal files the bundle now carries at its root.
NAMES_SIGNED: list[str] = [
    f"{TOP}/BUNDLE_INFO.json",
    f"{TOP}/LICENCE_REVIEW.json",
    f"{TOP}/LICENSE.md",
    f"{TOP}/NOTICE",
    f"{TOP}/decoy",
    f"{TOP}/manifest.json",
    f"{TOP}/manifest.json.sig",
    f"{TOP}/python",
    f"{TOP}/python/bin",
    f"{TOP}/python/bin/python",
    f"{TOP}/python/bin/python3",
    f"{TOP}/python/lib",
    f"{TOP}/python/lib/data.txt",
    f"{TOP}/python/lib/python3.12",
    f"{TOP}/python/lib/python3.12/site-packages",
    f"{TOP}/python/lib/python3.12/site-packages/decoy",
    f"{TOP}/python/lib/python3.12/site-packages/decoy/__init__.py",
    f"{TOP}/python/lib/python3.12/site-packages/decoy_cli-1.0.0.dist-info",
    f"{TOP}/python/lib/python3.12/site-packages/decoy_cli-1.0.0.dist-info/LICENSE",
    f"{TOP}/python/lib/python3.12/site-packages/decoy_cli-1.0.0.dist-info/METADATA",
]
# The interpreter's reviewed licence texts, copied into every stage.
RUNTIME_NOTICES: list[str] = [
    f"{TOP}/THIRD_PARTY_LICENSES",
    f"{TOP}/THIRD_PARTY_LICENSES/components",
    *(
        f"{TOP}/THIRD_PARTY_LICENSES/components/{text.parent.name}{tail}"
        for text in check_runtime_record("linux-x86_64")
        for tail in ("", f"/{text.name}")
    ),
]
NAMES_UNSIGNED: list[str] = [
    f"{TOP}/BUNDLE_INFO.json",
    f"{TOP}/LICENCE_REVIEW.json",
    f"{TOP}/LICENSE.md",
    f"{TOP}/NOTICE",
    f"{TOP}/decoy",
    f"{TOP}/manifest.json",
    f"{TOP}/python",
    f"{TOP}/python/bin",
    f"{TOP}/python/bin/python",
    f"{TOP}/python/bin/python3",
    f"{TOP}/python/lib",
    f"{TOP}/python/lib/data.txt",
    f"{TOP}/python/lib/python3.12",
    f"{TOP}/python/lib/python3.12/site-packages",
    f"{TOP}/python/lib/python3.12/site-packages/decoy",
    f"{TOP}/python/lib/python3.12/site-packages/decoy/__init__.py",
    f"{TOP}/python/lib/python3.12/site-packages/decoy_cli-1.0.0.dist-info",
    f"{TOP}/python/lib/python3.12/site-packages/decoy_cli-1.0.0.dist-info/LICENSE",
    f"{TOP}/python/lib/python3.12/site-packages/decoy_cli-1.0.0.dist-info/METADATA",
]


@pytest.fixture
def rel():
    return load_rel_inputs()


@pytest.fixture
def parts(tmp_path, monkeypatch):
    """Fake interpreter, empty wheels dir, and an install step that writes one file."""
    monkeypatch.setattr(build_bundle, "_run", fake_install)
    wheels = tmp_path / "wheels"
    wheels.mkdir()
    archive = make_interpreter_archive(tmp_path, tmp_path / "ctl")
    pin_archive(monkeypatch, archive)
    return {"python_archive": archive, "wheels_dir": wheels}


def _assemble(parts, out: Path) -> Path:
    return build_bundle.assemble_stage(
        version=VERSION, target=TARGET, out_dir=out, ner_model=MODEL_PIN, **parts
    )


def _one_step(parts, out: Path) -> dict[str, Path]:
    return build_bundle.build_bundle(
        version=VERSION, target=TARGET, out_dir=out, ner_model=MODEL_PIN, **parts
    )


def _sealed(stage: Path) -> Path:
    """The stage with the SBOM `_rel_inputs.stage` adds; only such a stage can be signed."""
    build_bundle.add_sbom(stage, b"{}")
    return stage


def _repack(src: Path, dest: Path, *, extra=(), edit=None, modes=None, drop=()) -> Path:
    """Copy the members of a packed stage to a new tar, optionally changing or adding some."""
    with tarfile.open(src) as old, tarfile.open(dest, "w") as new:
        for member in old.getmembers():
            if member.name in drop:
                continue
            data = old.extractfile(member).read() if member.isfile() else None
            if modes and member.name in modes:
                member.mode = modes[member.name]
            if edit is not None and member.name == edit[0]:
                data = edit[1]
                member.size = len(data)
            new.addfile(member, io.BytesIO(data) if data is not None else None)
        for info, data in extra:
            new.addfile(info, io.BytesIO(data) if data is not None else None)
    return dest


def _file(name: str, data: bytes = b"x") -> tuple[tarfile.TarInfo, bytes]:
    info = tarfile.TarInfo(name)
    info.size = len(data)
    return info, data


def test_split_matches_one_step_archive(parts, tmp_path):
    stage = _assemble(parts, tmp_path / "a")
    split = build_bundle.finish_bundle(stage, out_dir=tmp_path / "a")
    one = _one_step(parts, tmp_path / "b")
    assert split["tarball"].read_bytes() == one["tarball"].read_bytes()
    assert split["sha256"].read_text().split()[0] == one["sha256"].read_text().split()[0]
    assert "sig" not in split and "sig" not in one


def test_a_packed_sealed_stage_finishes_signed(parts, rel, tmp_path):
    key = Ed25519PrivateKey.generate()
    stage = _sealed(_assemble(parts, tmp_path / "a"))
    tar = rel.pack_stage(stage, tmp_path / "stage.tar")
    reopened = rel.open_stage(tar, tmp_path / "opened")
    done = build_bundle.finish_bundle(reopened, out_dir=tmp_path / "out", private_key=key)
    assert "sig" in done
    with tarfile.open(done["tarball"]) as archive:
        assert f"{TOP}/sbom.cdx.json" in archive.getnames()


def test_signing_a_raw_assemble_stage_output_is_refused(parts, tmp_path):
    stage = _assemble(parts, tmp_path / "a")
    with pytest.raises(StepFailed) as err:
        build_bundle.finish_bundle(
            stage, out_dir=tmp_path / "o", private_key=Ed25519PrivateKey.generate()
        )
    assert err.value.code == "candidate_sbom_invalid"
    assert not list((tmp_path / "o").glob("*.sig"))


def test_the_command_line_has_no_sign_flag(parts, tmp_path, capsys):
    argv = ["--version", VERSION, "--target", TARGET, "--python-archive", "x", "--wheels", "y"]
    with pytest.raises(SystemExit) as err:
        build_bundle.main([*argv, "--out", str(tmp_path), "--sign"])
    assert err.value.code == 2
    assert "unrecognized arguments: --sign" in capsys.readouterr().err


def test_changed_stage_file_is_refused(parts, rel, tmp_path):
    tar = rel.pack_stage(_assemble(parts, tmp_path / "a"), tmp_path / "stage.tar")
    bad = _repack(tar, tmp_path / "bad.tar", edit=("python/lib/data.txt", b"changed\n"))
    with pytest.raises(StepFailed) as err:
        rel.open_stage(bad, tmp_path / "dest")
    assert err.value.code == "stage_manifest_mismatch"


def test_reformatted_manifest_is_refused(parts, rel, tmp_path):
    # Same entries, different bytes: only the recompute notices, because every file still verifies.
    tar = rel.pack_stage(_assemble(parts, tmp_path / "a"), tmp_path / "stage.tar")
    with tarfile.open(tar) as packed:
        doc = json.loads(packed.extractfile("manifest.json").read())
    edit = ("manifest.json", json.dumps(doc, indent=1).encode())
    bad = _repack(tar, tmp_path / "bad.tar", edit=edit)
    with pytest.raises(StepFailed) as err:
        rel.open_stage(bad, tmp_path / "dest")
    assert err.value.code == "stage_manifest_mismatch"


@pytest.mark.parametrize("name", ["python/lib/x.pyc", "python/lib/__pycache__/y.cpython-312.pyc"])
def test_extra_bytecode_member_is_refused(parts, rel, tmp_path, name):
    tar = rel.pack_stage(_assemble(parts, tmp_path / "a"), tmp_path / "stage.tar")
    bad = _repack(tar, tmp_path / "bad.tar", extra=[_file(name)])
    with pytest.raises(StepFailed) as err:
        rel.open_stage(bad, tmp_path / "dest")
    assert err.value.code == "stage_manifest_mismatch"


def _link(name: str, target: str, *, hard: bool) -> tuple[tarfile.TarInfo, None]:
    info = tarfile.TarInfo(name)
    info.type = tarfile.LNKTYPE if hard else tarfile.SYMTYPE
    info.linkname = target
    return info, None


@pytest.mark.parametrize(
    ("cell", "member", "dest_stays_empty"),
    [
        ("dotdot", _file("../x"), True),
        ("absolute", _file("/abs"), True),
        ("symlink", _link("evil", "../../etc", hard=False), False),
        ("hardlink", _link("hl", "../x", hard=True), False),
    ],
)
def test_unsafe_member_is_refused(parts, rel, tmp_path, cell, member, dest_stays_empty):
    tar = rel.pack_stage(_assemble(parts, tmp_path / "a"), tmp_path / "stage.tar")
    bad = _repack(tar, tmp_path / "bad.tar", extra=[member])
    dest = tmp_path / "work" / "dest"
    dest.mkdir(parents=True)
    with pytest.raises(StepFailed) as err:
        rel.open_stage(bad, dest)
    assert err.value.code == "stage_member_unsafe"
    assert sorted(p.name for p in (tmp_path / "work").iterdir()) == ["dest"]
    assert not (tmp_path / "x").exists()
    assert not Path("/abs").exists()
    assert not (tmp_path / "etc").exists()
    if dest_stays_empty:
        assert list(dest.iterdir()) == []


def _edit_manifest(stage: Path, key: str, value: str) -> None:
    manifest = stage / "manifest.json"
    doc = json.loads(manifest.read_bytes())
    doc[key] = value
    manifest.write_bytes(build_bundle.canonical_bytes(doc))


@pytest.mark.parametrize(("key", "value"), [("version", "0.2.0"), ("target", "linux-aarch64")])
def test_finish_refuses_a_manifest_that_disagrees_with_bundle_info(parts, tmp_path, key, value):
    # The archive is named and signed from the manifest, so a changed field must not reach the name.
    stage = _assemble(parts, tmp_path / "a")
    _edit_manifest(stage, key, value)
    with pytest.raises(StepFailed) as err:
        build_bundle.finish_bundle(stage, out_dir=tmp_path / "out")
    assert err.value.code == "release_identity_mismatch"
    assert not (tmp_path / "out").exists() or list((tmp_path / "out").iterdir()) == []


@pytest.mark.parametrize(("key", "value"), [("version", "0.2.0"), ("target", "linux-aarch64")])
def test_reopened_stage_with_another_identity_is_refused(parts, rel, tmp_path, key, value):
    # A canonical manifest recomputed under the changed field is self-consistent, so only the
    # comparison with BUNDLE_INFO.json can see it.
    stage = _assemble(parts, tmp_path / "a")
    _edit_manifest(stage, key, value)
    tar = rel.pack_stage(stage, tmp_path / "stage.tar")
    with pytest.raises(StepFailed) as err:
        rel.open_stage(tar, tmp_path / "dest")
    assert err.value.code == "release_identity_mismatch"


@pytest.mark.parametrize(
    ("signed", "names"),
    [(True, [*NAMES_SIGNED, f"{TOP}/sbom.cdx.json"]), (False, NAMES_UNSIGNED)],
)
def test_archive_member_order_is_the_recorded_one(parts, tmp_path, signed, names):
    key = Ed25519PrivateKey.generate() if signed else None
    stage = _assemble(parts, tmp_path / "a")
    if signed:
        _sealed(stage)
    done = build_bundle.finish_bundle(stage, out_dir=tmp_path / "a", private_key=key)
    with tarfile.open(done["tarball"]) as tar:
        assert tar.getnames() == sorted([*names, *RUNTIME_NOTICES])


def test_packed_stage_keeps_the_exec_bit_in_the_archive(parts, rel, tmp_path):
    tar = rel.pack_stage(_assemble(parts, tmp_path / "a"), tmp_path / "stage.tar")
    done = build_bundle.finish_bundle(rel.open_stage(tar, tmp_path / "d"), out_dir=tmp_path / "o")
    with tarfile.open(done["tarball"]) as archive:
        modes = {m.name: m.mode for m in archive.getmembers()}
    assert modes[f"{TOP}/decoy"] == 0o755
    assert modes[f"{TOP}/python/bin/python3"] == 0o755


@pytest.mark.parametrize("name", ["decoy", "python/bin/python3"])
def test_lost_exec_bit_is_refused(parts, rel, tmp_path, name):
    # Size and digest are unchanged, so only a mode check can see this damage.
    tar = rel.pack_stage(_assemble(parts, tmp_path / "a"), tmp_path / "stage.tar")
    bad = _repack(tar, tmp_path / "bad.tar", modes={name: 0o644})
    with pytest.raises(StepFailed) as err:
        rel.open_stage(bad, tmp_path / "dest")
    assert err.value.code == "stage_manifest_mismatch"


def test_signed_then_unsigned_finish_carries_no_signature(parts, tmp_path):
    stage = _sealed(_assemble(parts, tmp_path / "a"))
    out = tmp_path / "out"
    signed = build_bundle.finish_bundle(
        stage, out_dir=out, private_key=Ed25519PrivateKey.generate()
    )
    with tarfile.open(signed["tarball"]) as archive:
        assert f"{TOP}/manifest.json.sig" in archive.getnames()
    assert not (stage / "manifest.json.sig").exists()
    unsigned = build_bundle.finish_bundle(stage, out_dir=out)
    with tarfile.open(unsigned["tarball"]) as archive:
        assert f"{TOP}/manifest.json.sig" not in archive.getnames()
    assert "sig" not in unsigned
    assert not (out / f"{TOP}.tar.gz.sig").exists()
    assert not (stage / "manifest.json.sig").exists()


def test_used_destination_is_refused_and_left_alone(parts, rel, tmp_path):
    tar = rel.pack_stage(_assemble(parts, tmp_path / "a"), tmp_path / "stage.tar")
    dest = tmp_path / "dest"
    dest.mkdir()
    (dest / "decoy").write_bytes(b"yesterday's launcher\n")
    with pytest.raises(StepFailed) as err:
        rel.open_stage(tar, dest)
    assert err.value.code == "dest_not_fresh"
    assert (dest / "decoy").read_bytes() == b"yesterday's launcher\n"


def test_seeded_destination_cannot_stand_in_for_a_missing_member(parts, rel, tmp_path):
    tar = rel.pack_stage(_assemble(parts, tmp_path / "a"), tmp_path / "stage.tar")
    short = _repack(tar, tmp_path / "short.tar", drop=("python/lib/data.txt",))
    dest = tmp_path / "dest"
    (dest / "python" / "lib").mkdir(parents=True)
    (dest / "python" / "lib" / "data.txt").write_text("interpreter data\n", encoding="utf-8")
    with pytest.raises(StepFailed) as err:
        rel.open_stage(short, dest)
    assert err.value.code == "dest_not_fresh"
