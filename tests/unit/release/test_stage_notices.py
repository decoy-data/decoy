"""The stage carries the LGPL text and the upstream source location of python-stdnum before signing."""

from __future__ import annotations

from pathlib import Path

import pytest
from packaging_tools import build_bundle
from packaging_tools._verified_install import StepFailed

SOURCE = "https://github.com/arthurdejong/python-stdnum"
LGPL = "GNU LESSER GENERAL PUBLIC LICENSE\nVersion 2.1, February 1999\n"


def _stage(
    tmp_path: Path, *, licence: str | None = LGPL, notice: str | None = f"see {SOURCE}"
) -> Path:
    stage = tmp_path / "stage"
    record = stage / "python/lib/python3.12/site-packages/python_stdnum-2.2.dist-info"
    (record / "licenses").mkdir(parents=True)
    if licence is not None:
        (record / "licenses" / "COPYING").write_text(licence, encoding="utf-8")
    if notice is not None:
        (stage / "NOTICE").write_text(notice, encoding="utf-8")
    return stage


def test_a_stage_with_the_licence_and_the_source_passes(tmp_path):
    build_bundle.check_stage_notices(_stage(tmp_path))


def test_a_stage_without_stdnum_owes_nothing(tmp_path):
    (tmp_path / "stage").mkdir()
    build_bundle.check_stage_notices(tmp_path / "stage")


@pytest.mark.parametrize(
    "fault",
    [{"licence": None}, {"licence": "some other text"}, {"notice": None}, {"notice": "no link"}],
    ids=["no-licence-file", "wrong-licence-text", "no-notice", "notice-without-source"],
)
def test_a_missing_notice_part_is_refused(tmp_path, fault):
    with pytest.raises(StepFailed) as err:
        build_bundle.check_stage_notices(_stage(tmp_path, **fault))
    assert err.value.code == "bundle_legal_file_missing"


def test_the_committed_notice_names_the_source():
    text = (build_bundle.REPO_ROOT / "NOTICE").read_text(encoding="utf-8")
    assert SOURCE in text
