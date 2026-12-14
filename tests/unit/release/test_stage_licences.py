"""Every package in the stage has a licence text, in its dist-info or staged, before signing."""

from __future__ import annotations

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


# --- bundled copyleft libraries ---------------------------------------------------------------


def _libs(stage: Path, target: str = "linux-x86_64", *files: str) -> None:
    folder = stage / SITE / "scipy.libs"
    folder.mkdir(parents=True)
    for name in files:
        (folder / name).write_bytes(b"\0")
    (stage / "BUNDLE_INFO.json").write_text(f'{{"target": "{target}"}}', encoding="utf-8")


def _rows(tmp_path: Path, *, approved: bool, targets: str = '["linux-x86_64"]') -> Path:
    status = (
        'disposition = "approved_with_notice"\napproval = "owner 2026-12-20"'
        if approved
        else 'disposition = "pending_owner_approval"'
    )
    path = tmp_path / "licences.toml"
    path.write_text(
        '[[bundled_library]]\npackage = "scipy"\nversion = "1.18.1"\nlibrary = "libgfortran"\n'
        f'spdx = "GPL-3.0-or-later WITH GCC-exception-3.1"\ntargets = {targets}\n{status}\n',
        encoding="utf-8",
    )
    return path


def test_the_library_name_drops_the_hash_and_version_suffix(tmp_path):
    stage = tmp_path / "stage"
    _libs(stage, "linux-x86_64", "libgfortran-040039e1-0352e75f.so.5.0.0", "libscipy_openblas-1.so")
    assert sl.bundled_libraries(stage) == {"libgfortran"}


def test_a_recorded_and_approved_library_passes(tmp_path):
    stage = tmp_path / "stage"
    _libs(stage, "linux-x86_64", "libgfortran-83c28eba.so.5.0.0")
    sl.check_bundled_libraries(stage, allowlist=_rows(tmp_path, approved=True))


@pytest.mark.parametrize(
    ("approved", "targets", "target"),
    [
        (False, '["linux-x86_64"]', "linux-x86_64"),
        (True, '["linux-aarch64"]', "linux-x86_64"),
    ],
    ids=["pending-owner-approval", "no-row-for-this-target"],
)
def test_an_unapproved_or_unrecorded_library_is_refused(tmp_path, approved, targets, target):
    stage = tmp_path / "stage"
    _libs(stage, target, "libgfortran-83c28eba.so.5.0.0")
    with pytest.raises(StepFailed) as err:
        sl.check_bundled_libraries(
            stage, allowlist=_rows(tmp_path, approved=approved, targets=targets)
        )
    assert err.value.code == "bundle_legal_file_missing"


def test_a_library_with_no_row_at_all_is_refused(tmp_path):
    stage = tmp_path / "stage"
    _libs(stage, "linux-x86_64", "libquadmath-2284e583.so.0.0.0")
    with pytest.raises(StepFailed):
        sl.check_bundled_libraries(stage, allowlist=_rows(tmp_path, approved=True))


def test_a_stage_without_bundled_libraries_passes(tmp_path):
    stage = tmp_path / "stage"
    _libs(stage, "linux-x86_64", "libscipy_openblas-1.so")
    sl.check_bundled_libraries(stage, allowlist=_rows(tmp_path, approved=False))
