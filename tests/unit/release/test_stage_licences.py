"""Every package in the stage has a licence text, in its dist-info or staged, before signing."""

from __future__ import annotations

import hashlib
import zipfile
from pathlib import Path

import pytest
from packaging_tools import build_bundle
from packaging_tools import stage_licences as sl
from packaging_tools._verified_install import StepFailed

SITE = "python/lib/python3.12/site-packages"


def _dist(stage: Path, folder: str, licence: str | None) -> None:
    record = stage / SITE / folder
    record.mkdir(parents=True)
    if licence is not None:
        (record / "licenses").mkdir()
        (record / "licenses" / "LICENSE").write_text(licence, encoding="utf-8")


def _source(tmp_path: Path, key: str = "dp-accounting-0.6.0", text: str = "Apache text") -> Path:
    source = tmp_path / "staged"
    (source / key).mkdir(parents=True)
    (source / key / "LICENSE").write_text(text, encoding="utf-8")
    return source


def test_a_package_with_its_own_licence_needs_nothing_staged(tmp_path):
    stage = tmp_path / "stage"
    _dist(stage, "six-1.17.0.dist-info", "MIT")
    sl.stage_missing_licences(stage, source=tmp_path / "none")
    assert not (stage / sl.STAGE_LICENCE_DIR).exists()


def test_a_package_without_one_gets_the_reviewed_text_at_the_stage_root(tmp_path):
    stage = tmp_path / "stage"
    _dist(stage, "dp_accounting-0.6.0.dist-info", None)
    sl.stage_missing_licences(stage, source=_source(tmp_path))
    staged = stage / sl.STAGE_LICENCE_DIR / "dp-accounting-0.6.0" / "LICENSE"
    assert staged.read_text(encoding="utf-8") == "Apache text"


@pytest.mark.parametrize("empty", [False, True], ids=["no-staged-text", "empty-staged-text"])
def test_a_package_with_no_licence_anywhere_is_refused(tmp_path, empty):
    stage = tmp_path / "stage"
    _dist(stage, "dp_accounting-0.6.0.dist-info", None)
    source = _source(tmp_path, text="") if empty else tmp_path / "none"
    with pytest.raises(StepFailed) as err:
        sl.stage_missing_licences(stage, source=source)
    assert err.value.code == "bundle_legal_file_missing"


def test_a_staged_text_for_another_version_does_not_count(tmp_path):
    stage = tmp_path / "stage"
    _dist(stage, "dp_accounting-0.7.0.dist-info", None)
    with pytest.raises(StepFailed):
        sl.stage_missing_licences(stage, source=_source(tmp_path))


def test_the_committed_dp_accounting_text_is_apache_2(tmp_path):
    text = (sl.STAGED_DIR / "dp-accounting-0.6.0" / "LICENSE").read_text(encoding="utf-8")
    assert "Apache License" in text and "Version 2.0, January 2004" in text


def test_the_notice_names_the_staged_place():
    text = (build_bundle.REPO_ROOT / "NOTICE").read_text(encoding="utf-8")
    assert sl.STAGE_LICENCE_DIR in text


def test_an_empty_installed_licence_falls_back_to_the_reviewed_text(tmp_path):
    stage = tmp_path / "stage"
    _dist(stage, "dp_accounting-0.6.0.dist-info", "")
    sl.stage_missing_licences(stage, source=_source(tmp_path))
    staged = stage / sl.STAGE_LICENCE_DIR / "dp-accounting-0.6.0" / "LICENSE"
    assert staged.read_text(encoding="utf-8") == "Apache text"


def test_an_empty_installed_licence_with_no_reviewed_text_is_refused(tmp_path):
    stage = tmp_path / "stage"
    _dist(stage, "dp_accounting-0.6.0.dist-info", "")
    with pytest.raises(StepFailed) as err:
        sl.stage_missing_licences(stage, source=tmp_path / "none")
    assert err.value.code == "bundle_legal_file_missing"


# --- the wheel inventory ----------------------------------------------------------------------

SCIPY = "scipy-1.18.1-cp312-cp312-manylinux_2_27_x86_64.manylinux_2_28_x86_64.whl"
NUMPY = "numpy-2.5.5-cp312-cp312-manylinux_2_27_x86_64.manylinux_2_28_x86_64.whl"
GFORTRAN = "scipy.libs/libgfortran-83c28eba.so.5.0.0"
OPENBLAS = "scipy.libs/libscipy_openblas-5f890258.so"
PENDING = {
    "name": "libgfortran",
    "spdx": "GPL-3.0-or-later WITH GCC-exception-3.1",
    "disposition": "approved_with_notice",
    "approval": "pending_owner_approval",
}
OWNER = {**PENDING, "approval": "owner 2026-12-20"}
PERMISSIVE = {
    "name": "OpenBLAS",
    "spdx": "BSD-3-Clause",
    "disposition": "approved",
    "approval": "not_required",
}


LICENCE = "-1.dist-info/LICENSE"


def _wheel(wheels: Path, name: str, *files: str) -> Path:
    """A wheel whose RECORD lists ``files`` beside its dist-info licence."""
    path = wheels / name
    wheels.mkdir(exist_ok=True)
    stem = name.split("-")[0]
    record = "".join(f"{f},sha256=x,1\n" for f in files)
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr(f"{stem}-1.dist-info/RECORD", record)
        archive.writestr(f"{stem}{LICENCE}", "licence text")
        for f in files:
            archive.writestr(f, b"\0")
    return path


def _toml(
    rows: list[tuple[Path, list[dict]]],
    tmp_path: Path,
    *,
    sha: str | None = None,
    extra: str = "",
) -> Path:
    lines = []
    for wheel, components in rows:
        digest = sha or hashlib.sha256(wheel.read_bytes()).hexdigest()
        lines += ["[[wheel]]", f'filename = "{wheel.name}"', f'sha256 = "{digest}"']
        lines += [extra, "components = ["]
        for c in components:
            text = c.get("text", f"wheel:{wheel.name.split('-')[0]}{LICENCE}")
            fields = ", ".join(f'{k} = "{v}"' for k, v in {**c, "text": text}.items())
            lines.append(f"  {{ {fields} }},")
        lines.append("]")
    allowlist = tmp_path / "licences.toml"
    allowlist.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return allowlist


def _check(wheels: Path, allowlist: Path, staged: Path | None = None) -> list[Path]:
    return sl.check_wheel_inventory(wheels, allowlist=allowlist, staged=staged or wheels)


def _refused(wheels: Path, allowlist: Path, staged: Path | None = None) -> None:
    with pytest.raises(StepFailed) as err:
        _check(wheels, allowlist, staged)
    assert err.value.code == "bundle_legal_file_missing"


def test_a_listed_wheel_with_approved_components_passes(tmp_path):
    wheels = tmp_path / "wheels"
    scipy = _wheel(wheels, SCIPY, GFORTRAN, OPENBLAS)
    components = [
        {**OWNER, "file": GFORTRAN},
        {**PERMISSIVE, "file": OPENBLAS},
        {**PERMISSIVE, "name": "LAPACK"},
    ]
    _check(wheels, _toml([(scipy, components)], tmp_path))


def test_an_approved_scipy_row_does_not_cover_a_missing_numpy_row(tmp_path):
    wheels = tmp_path / "wheels"
    scipy = _wheel(wheels, SCIPY, GFORTRAN)
    _wheel(wheels, NUMPY, "numpy.libs/libscipy_openblas64_-4b78795a.so")
    _refused(wheels, _toml([(scipy, [{**OWNER, "file": GFORTRAN}])], tmp_path))


def test_a_wheel_with_the_wrong_sha256_is_refused(tmp_path):
    wheels = tmp_path / "wheels"
    scipy = _wheel(wheels, SCIPY, GFORTRAN)
    _refused(wheels, _toml([(scipy, [{**OWNER, "file": GFORTRAN}])], tmp_path, sha="0" * 64))


def test_a_library_file_no_component_names_is_refused(tmp_path):
    wheels = tmp_path / "wheels"
    scipy = _wheel(wheels, SCIPY, GFORTRAN, OPENBLAS)
    _refused(wheels, _toml([(scipy, [{**OWNER, "file": GFORTRAN}])], tmp_path))


def test_a_macos_dylib_folder_is_checked_too(tmp_path):
    wheels = tmp_path / "wheels"
    mac = _wheel(
        wheels, "scipy-1.18.1-cp312-cp312-macosx_12_0_arm64.whl", "scipy/.dylibs/libx.dylib"
    )
    _refused(wheels, _toml([(mac, [])], tmp_path))


@pytest.mark.parametrize(
    "component", [PENDING, {**PERMISSIVE, "approval": "pending_owner_approval"}]
)
def test_a_component_the_owner_has_not_approved_is_refused(tmp_path, component):
    wheels = tmp_path / "wheels"
    scipy = _wheel(wheels, SCIPY, GFORTRAN)
    _refused(wheels, _toml([(scipy, [{**component, "file": GFORTRAN}])], tmp_path))


def test_a_static_component_with_no_file_still_needs_approval(tmp_path):
    wheels = tmp_path / "wheels"
    numpy = _wheel(wheels, NUMPY)
    _refused(wheels, _toml([(numpy, [PENDING])], tmp_path))
    _check(wheels, _toml([(numpy, [OWNER])], tmp_path))


def test_pure_wheels_and_the_native_companion_need_no_row(tmp_path):
    wheels = tmp_path / "wheels"
    _wheel(wheels, "six-1.17.0-py2.py3-none-any.whl")
    _wheel(wheels, "decoy_engine_native-0.1.0-cp312-abi3-manylinux_2_28_x86_64.whl")
    _check(wheels, _toml([], tmp_path))


def test_an_unnamed_static_archive_outside_a_libs_folder_is_refused(tmp_path):
    wheels = tmp_path / "wheels"
    h3 = _wheel(wheels, "h3-4.5.1-cp312-cp312-manylinux_2_28_x86_64.whl", "lib64/libh3.a")
    _refused(wheels, _toml([(h3, [])], tmp_path))
    named = {**PERMISSIVE, "name": "h3", "file": "lib64/libh3.a"}
    _check(wheels, _toml([(h3, [named])], tmp_path))


def test_an_unnamed_shared_object_outside_a_libs_folder_is_refused(tmp_path):
    wheels = tmp_path / "wheels"
    lgbm = _wheel(wheels, "lightgbm-4.6.0-py3-none-manylinux_2_28_x86_64.whl", "lightgbm/lib/x.so")
    _refused(wheels, _toml([(lgbm, [])], tmp_path))
    _check(wheels, _toml([(lgbm, [])], tmp_path, extra='own_binaries = ["lightgbm/lib/x.so"]'))


def test_a_tagged_extension_module_needs_its_package_listed(tmp_path):
    wheels = tmp_path / "wheels"
    ext = "nacl/_sodium.abi3.so"
    nacl = _wheel(wheels, "pynacl-1.6.2-cp38-abi3-manylinux_2_28_x86_64.whl", ext)
    _refused(wheels, _toml([(nacl, [])], tmp_path))
    _refused(wheels, _toml([(nacl, [])], tmp_path, extra='extension_packages = ["other"]'))
    _check(wheels, _toml([(nacl, [])], tmp_path, extra='extension_packages = ["nacl"]'))


@pytest.mark.parametrize("text", ["", "wheel:missing/LICENSE", "staged:absent/LICENSE", "none"])
def test_a_component_without_its_licence_text_is_refused(tmp_path, text):
    wheels = tmp_path / "wheels"
    numpy = _wheel(wheels, NUMPY)
    _refused(wheels, _toml([(numpy, [{**OWNER, "text": text}])], tmp_path))


def test_a_staged_component_text_must_be_non_empty_and_is_copied_into_the_stage(tmp_path):
    wheels = tmp_path / "wheels"
    crc = _wheel(
        wheels, "google_crc32c-1.9.1-cp312-cp312-manylinux_2_28_x86_64.whl", "x.libs/c.so.1"
    )
    staged = tmp_path / "staged"
    (staged / "components" / "libcrc32c-1.1.0").mkdir(parents=True)
    text = staged / "components" / "libcrc32c-1.1.0" / "LICENSE"
    component = {
        **PERMISSIVE,
        "name": "libcrc32c",
        "file": "x.libs/c.so.1",
        "text": "staged:components/libcrc32c-1.1.0/LICENSE",
    }
    allowlist = _toml([(crc, [component])], tmp_path)
    text.write_text("", encoding="utf-8")
    _refused(wheels, allowlist, staged)
    text.write_text("BSD text", encoding="utf-8")
    shipped = _check(wheels, allowlist, staged)
    stage = tmp_path / "stage"
    sl.stage_component_texts(stage, shipped)
    copied = stage / sl.STAGE_LICENCE_DIR / "components" / "libcrc32c-1.1.0" / "LICENSE"
    assert copied.read_text(encoding="utf-8") == "BSD text"


def _committed() -> list[dict]:
    return sl.tomllib.loads(sl.LICENCES_TOML.read_text(encoding="utf-8"))["wheel"]


def test_the_committed_inventory_lists_each_platform_wheel_once():
    rows = _committed()
    names = [r["filename"] for r in rows]
    assert len(names) == len(set(names)) == 90
    assert all(len(r["sha256"]) == 64 for r in rows)


def test_every_committed_component_names_its_licence_text():
    for row in _committed():
        for c in row["components"]:
            kind, _, name = c["text"].partition(":")
            assert kind in ("wheel", "staged") and name, c
            if kind == "staged":
                assert sl._has_text(sl.STAGED_DIR / name), c


def test_the_committed_rows_record_the_bundled_libraries_the_review_found():
    by = {}
    for row in _committed():
        for c in row["components"]:
            by.setdefault(c["name"], []).append(c)
    assert {c["spdx"] for c in by["libcrc32c"]} == {"BSD-3-Clause"} and len(by["libcrc32c"]) == 3
    assert all(c["text"].startswith("staged:") for c in by["libcrc32c"])
    assert {c["spdx"] for c in by["libsodium"]} == {"ISC"} and len(by["libsodium"]) == 3
    assert len(by["h3"]) == 3 and {c["spdx"] for c in by["h3"]} == {"Apache-2.0"}
