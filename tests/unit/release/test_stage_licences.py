"""Every package in the stage has a licence text, in its dist-info or staged, before signing."""

from __future__ import annotations

import hashlib
import json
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
LICENCE = "-1.dist-info/LICENSE"
REVIEW = {"by": "a reviewer", "date": "2026-12-20", "upstream": ["https://example.test/recipe"]}
GPL = {"name": "libgfortran", "spdx": "GPL-3.0-or-later WITH GCC-exception-3.1"}
PENDING = GPL  # a copyleft part with no decision: the build refuses until the owner decides
OWNER = {**GPL, "decision": "D1"}
PERMISSIVE = {"name": "OpenBLAS", "spdx": "BSD-3-Clause"}
OWNER_ROW = {
    "id": "D1",
    "by": "owner",
    "date": "2026-12-14",
    "approves": [
        {"package": p, "version": v, "component": GPL["name"], "spdx": GPL["spdx"]}
        for p, v in (("scipy", "1.18.1"), ("numpy", "2.5.5"))
    ],
}


def _sbom(*components: tuple[str, str | None]) -> dict:
    return {
        "bomFormat": "CycloneDX",
        "components": [
            {"name": n, **({"licenses": [{"license": {"id": lic}}]} if lic else {})}
            for n, lic in components
        ],
    }


def _wheel(wheels: Path, name: str, *files: str, sbom: dict | None = None) -> Path:
    """A wheel whose RECORD lists ``files`` beside its dist-info licence, and optionally an SBOM."""
    path = wheels / name
    wheels.mkdir(exist_ok=True)
    stem = name.split("-")[0]
    record = "".join(f"{f},sha256=x,1\n" for f in files)
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr(f"{stem}-1.dist-info/RECORD", record)
        archive.writestr(f"{stem}{LICENCE}", "licence text")
        if sbom is not None:
            archive.writestr(f"{stem}-1.dist-info/sboms/sbom.json", json.dumps(sbom))
        for f in files:
            archive.writestr(f, b"\0")
    return path


def _value(v: object) -> str:
    if isinstance(v, list):
        return "[" + ", ".join(_value(x) for x in v) + "]"
    if isinstance(v, dict):
        return "{ " + ", ".join(f"{k} = {_value(x)}" for k, x in v.items()) + " }"
    return json.dumps(v)


def _toml(
    rows: list[tuple[Path, list[dict]]],
    tmp_path: Path,
    *,
    sha: str | None = None,
    review: dict | None = REVIEW,
    decisions: list[dict] | None = None,
) -> Path:
    lines = []
    for row in [OWNER_ROW] if decisions is None else decisions:
        lines += ["[[decision]]", *(f"{k} = {_value(v)}" for k, v in row.items())]
    for wheel, components in rows:
        digest = sha or hashlib.sha256(wheel.read_bytes()).hexdigest()
        lines += ["[[wheel]]", f'filename = "{wheel.name}"', f'sha256 = "{digest}"']
        if review is not None:
            lines.append(f"review = {_value(review)}")
        lines.append("components = [")
        for c in components:
            text = c.get("text", f"wheel:{wheel.name.split('-')[0]}{LICENCE}")
            lines.append(f"  {_value({**c, 'text': text, 'covers': c.get('covers', [])})},")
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


def test_a_reviewed_wheel_whose_evidence_is_all_claimed_passes(tmp_path):
    wheels = tmp_path / "wheels"
    scipy = _wheel(wheels, SCIPY, GFORTRAN, OPENBLAS)
    components = [
        {**OWNER, "covers": [f"file:{GFORTRAN}"]},
        {**PERMISSIVE, "covers": [f"file:{OPENBLAS}"]},
        {**PERMISSIVE, "name": "LAPACK"},
    ]
    _check(wheels, _toml([(scipy, components)], tmp_path))


def test_an_unclaimed_libs_file_is_refused(tmp_path):
    wheels = tmp_path / "wheels"
    crc = _wheel(
        wheels, "google_crc32c-1.9.1-cp312-cp312-manylinux_2_28_x86_64.whl", "x.libs/c.so.1"
    )
    _refused(wheels, _toml([(crc, [])], tmp_path))
    claimed = {**PERMISSIVE, "name": "libcrc32c", "covers": ["file:x.libs/c.so.1"]}
    _check(wheels, _toml([(crc, [claimed])], tmp_path))


def test_an_unclaimed_static_archive_outside_a_libs_folder_is_refused(tmp_path):
    wheels = tmp_path / "wheels"
    h3 = _wheel(wheels, "h3-4.5.1-cp312-cp312-manylinux_2_28_x86_64.whl", "lib64/libh3.a")
    _refused(wheels, _toml([(h3, [])], tmp_path))
    claimed = {**PERMISSIVE, "name": "h3", "covers": ["file:lib64/libh3.a"]}
    _check(wheels, _toml([(h3, [claimed])], tmp_path))


def test_a_tagged_extension_module_with_no_review_is_refused(tmp_path):
    wheels = tmp_path / "wheels"
    nacl = _wheel(
        wheels, "pynacl-1.6.2-cp38-abi3-manylinux_2_28_x86_64.whl", "nacl/_sodium.abi3.so"
    )
    _refused(wheels, _toml([(nacl, [])], tmp_path, review=None))
    _check(wheels, _toml([(nacl, [])], tmp_path))  # a tagged module is not evidence by itself


def test_a_claimed_library_with_no_review_is_refused(tmp_path):
    wheels = tmp_path / "wheels"
    arrow = _wheel(
        wheels, "pyarrow-26.0.1-cp312-cp312-manylinux_2_28_x86_64.whl", "pyarrow/libarrow.so.2600"
    )
    claimed = {**PERMISSIVE, "name": "arrow", "covers": ["file:pyarrow/libarrow.so.2600"]}
    _refused(wheels, _toml([(arrow, [claimed])], tmp_path, review=None))
    _check(wheels, _toml([(arrow, [claimed])], tmp_path))


@pytest.mark.parametrize("review", [{}, {**REVIEW, "upstream": []}, {**REVIEW, "by": ""}])
def test_an_incomplete_review_is_refused(tmp_path, review):
    wheels = tmp_path / "wheels"
    numpy = _wheel(wheels, NUMPY)
    _refused(wheels, _toml([(numpy, [])], tmp_path, review=review))


def test_an_sbom_component_with_no_claim_is_refused(tmp_path):
    wheels = tmp_path / "wheels"
    sbom = _sbom(("openssl", None), ("zlib", "Zlib"))
    cryptography = _wheel(
        wheels, "cryptography-50.0.2-cp311-abi3-manylinux_2_28_x86_64.whl", sbom=sbom
    )
    _refused(wheels, _toml([(cryptography, [])], tmp_path))
    claimed = {**PERMISSIVE, "name": "openssl", "covers": ["sbom:openssl"]}
    _check(wheels, _toml([(cryptography, [claimed])], tmp_path))


def test_a_claim_for_evidence_the_wheel_no_longer_shows_is_refused(tmp_path):
    wheels = tmp_path / "wheels"
    numpy = _wheel(wheels, NUMPY)
    stale = {**PERMISSIVE, "covers": ["file:numpy.libs/gone.so"]}
    _refused(wheels, _toml([(numpy, [stale])], tmp_path))


def test_one_item_claimed_twice_is_refused(tmp_path):
    wheels = tmp_path / "wheels"
    scipy = _wheel(wheels, SCIPY, OPENBLAS)
    both = [
        {**PERMISSIVE, "covers": [f"file:{OPENBLAS}"]},
        {**PERMISSIVE, "name": "b", "covers": [f"file:{OPENBLAS}"]},
    ]
    _refused(wheels, _toml([(scipy, both)], tmp_path))


def test_changed_bytes_on_a_reviewed_row_are_refused(tmp_path):
    wheels = tmp_path / "wheels"
    scipy = _wheel(wheels, SCIPY, GFORTRAN)
    allowlist = _toml([(scipy, [{**OWNER, "covers": [f"file:{GFORTRAN}"]}])], tmp_path)
    _check(wheels, allowlist)
    scipy.unlink()
    _wheel(wheels, SCIPY, GFORTRAN, "scipy/extra.dylib")  # same name, different bytes
    _refused(wheels, allowlist)


def test_a_wheel_with_the_wrong_sha256_is_refused(tmp_path):
    wheels = tmp_path / "wheels"
    scipy = _wheel(wheels, SCIPY)
    _refused(wheels, _toml([(scipy, [])], tmp_path, sha="0" * 64))


def test_an_approved_scipy_row_does_not_cover_a_missing_numpy_row(tmp_path):
    wheels = tmp_path / "wheels"
    scipy = _wheel(wheels, SCIPY, GFORTRAN)
    _wheel(wheels, NUMPY, "numpy.libs/libscipy_openblas64_-4b78795a.so")
    _refused(wheels, _toml([(scipy, [{**OWNER, "covers": [f"file:{GFORTRAN}"]}])], tmp_path))


@pytest.mark.parametrize(
    "component",
    [
        PENDING,
        {**PERMISSIVE, "decision": "D1"},
        {**OWNER, "name": "libother"},
        {**OWNER, "spdx": "GPL-2.0-only"},
        {**OWNER, "decision": "D2"},
    ],
    ids=[
        "no-decision",
        "permissive-with-decision",
        "unlisted-component",
        "other-spdx",
        "no-such-id",
    ],
)
def test_a_component_the_owner_has_not_approved_is_refused(tmp_path, component):
    wheels = tmp_path / "wheels"
    scipy = _wheel(wheels, SCIPY, GFORTRAN)
    _refused(wheels, _toml([(scipy, [{**component, "covers": [f"file:{GFORTRAN}"]}])], tmp_path))


def test_a_decision_for_another_version_does_not_cover_a_repinned_wheel(tmp_path):
    wheels = tmp_path / "wheels"
    moved = _wheel(wheels, SCIPY.replace("1.18.1", "1.18.2"), GFORTRAN)
    _refused(wheels, _toml([(moved, [{**OWNER, "covers": [f"file:{GFORTRAN}"]}])], tmp_path))


@pytest.mark.parametrize(
    "edit",
    [
        {"by": "reviewer"},
        {"id": ""},
        {"approves": []},
        {"approves": [{"package": "scipy", "version": "1.18.1"}]},
        {"approves": [{"package": "scipy", "version": "", "component": "x", "spdx": "y"}]},
    ],
)
def test_a_malformed_decision_row_refuses_every_wheel(tmp_path, edit):
    wheels = tmp_path / "wheels"
    numpy = _wheel(wheels, NUMPY)
    _refused(wheels, _toml([(numpy, [])], tmp_path, decisions=[{**OWNER_ROW, **edit}]))


def test_a_decision_id_used_twice_refuses(tmp_path):
    wheels = tmp_path / "wheels"
    numpy = _wheel(wheels, NUMPY)
    _refused(wheels, _toml([(numpy, [])], tmp_path, decisions=[OWNER_ROW, OWNER_ROW]))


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
        "covers": ["file:x.libs/c.so.1"],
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


def test_pure_wheels_and_the_native_companion_need_no_row(tmp_path):
    wheels = tmp_path / "wheels"
    _wheel(wheels, "six-1.17.0-py2.py3-none-any.whl")
    _wheel(wheels, "decoy_engine_native-0.1.0-cp312-abi3-manylinux_2_28_x86_64.whl")
    _check(wheels, _toml([], tmp_path))


def test_the_worksheet_lists_evidence_and_loaded_as_the_allowlist_refuses(tmp_path):
    wheels = tmp_path / "wheels"
    _wheel(wheels, SCIPY, GFORTRAN)
    _wheel(
        wheels,
        "cryptography-50.0.2-cp311-abi3-manylinux_2_28_x86_64.whl",
        sbom=_sbom(("openssl", None)),
    )
    text = sl.worksheet(wheels)
    assert f"# evidence: file:{GFORTRAN}" in text and "# evidence: sbom:openssl" in text
    assert not {"review", "approval", "components"} & set(text.replace("=", " ").split())
    sheet = tmp_path / "sheet.toml"
    sheet.write_text(text, encoding="utf-8")
    _refused(wheels, sheet)


# --- pure wheels ----------------------------------------------------------------------------------

BOTOCORE = "botocore-1.44.23-py3-none-any.whl"
MPL_NOTICE = b"Bundle of CA Root Certificates\nMozilla Public License, v. 2.0\n"
LGPL_META = (
    b"Metadata-Version: 2.1\nName: autocommand\nVersion: 2.2.2\nLicense: LGPLv3\n"
    b"Classifier: License :: OSI Approved :: GNU Lesser General Public License v3 (LGPLv3)\n"
)
MIT_META = b"Metadata-Version: 2.1\nName: tomli\nVersion: 2.4.0\nLicense-Expression: MIT\n"
MPL = {"name": "botocore/cacert.pem", "spdx": "MPL-2.0", "decision": "D4"}
D4 = {
    "id": "D4",
    "by": "owner",
    "date": "2026-12-15",
    "approves": [
        {
            "package": "botocore",
            "version": "1.44.23",
            "component": "botocore/cacert.pem",
            "spdx": "MPL-2.0",
        }
    ],
}


def _pure(wheels: Path, name: str, members: dict[str, bytes]) -> Path:
    wheels.mkdir(exist_ok=True)
    path = wheels / name
    stem = "-".join(name.split("-")[:2])
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr(f"{stem}.dist-info/METADATA", b"Metadata-Version: 2.1\n")
        archive.writestr(
            f"{stem}.dist-info/licenses/LICENSE", b"the MPL-2.0 licence of this package"
        )
        for member, data in members.items():
            archive.writestr(member, data)
    return path


def _evidence(path: Path) -> set[str]:
    with zipfile.ZipFile(path) as archive:
        return sl.wheel_evidence(archive, pure=True)


def test_a_pure_wheel_with_only_permissive_vendored_code_shows_no_evidence(tmp_path):
    wheel = _pure(
        tmp_path / "w",
        "tool-1.0-py3-none-any.whl",
        {"tool/_vendor/tomli-2.4.0.dist-info/METADATA": MIT_META},
    )
    assert _evidence(wheel) == set()
    _check(tmp_path / "w", _toml([], tmp_path))  # no row is needed


def test_a_pure_wheels_own_licence_text_is_the_package_rows_business(tmp_path):
    wheel = _pure(tmp_path / "w", "tool-1.0-py3-none-any.whl", {})
    assert _evidence(wheel) == set()


def test_a_pure_wheel_shows_a_copyleft_notice_and_a_vendored_copyleft_distribution(tmp_path):
    wheel = _pure(
        tmp_path / "w",
        "tool-1.0-py3-none-any.whl",
        {
            "tool-1.0.dist-info/NOTICE": MPL_NOTICE,
            "tool/cfg/LICENSE.txt": b"GNU Lesser General Public License",
            "tool/_vendor/autocommand-2.2.2.dist-info/METADATA": LGPL_META,
            "tool/_vendor/autocommand-2.2.2.dist-info/LICENSE": b"GNU Lesser General Public License",
        },
    )
    assert _evidence(wheel) == {
        "notice:tool-1.0.dist-info/NOTICE",
        "notice:tool/cfg/LICENSE.txt",
        "vendored:autocommand-2.2.2",
    }


def test_a_pure_wheel_with_evidence_is_refused_without_a_row_and_passes_with_a_decided_one(
    tmp_path,
):
    wheels = tmp_path / "w"
    wheel = _pure(wheels, BOTOCORE, {"botocore-1.44.23.dist-info/NOTICE": MPL_NOTICE})
    covers = ["notice:botocore-1.44.23.dist-info/NOTICE"]
    component = {**MPL, "covers": covers, "text": "wheel:botocore-1.44.23.dist-info/NOTICE"}
    _refused(wheels, _toml([], tmp_path))
    _check(wheels, _toml([(wheel, [component])], tmp_path, decisions=[D4]))
    _refused(wheels, _toml([(wheel, [{**component, "covers": []}])], tmp_path, decisions=[D4]))


def test_a_pure_wheel_row_that_cites_a_decision_the_owner_has_not_made_is_refused(tmp_path):
    wheels = tmp_path / "w"
    wheel = _pure(wheels, BOTOCORE, {"botocore-1.44.23.dist-info/NOTICE": MPL_NOTICE})
    component = {
        **MPL,
        "covers": ["notice:botocore-1.44.23.dist-info/NOTICE"],
        "text": "wheel:botocore-1.44.23.dist-info/NOTICE",
    }
    _refused(wheels, _toml([(wheel, [component])], tmp_path, decisions=[]))
    other = {**D4, "approves": [{**D4["approves"][0], "version": "1.44.24"}]}
    _refused(wheels, _toml([(wheel, [component])], tmp_path, decisions=[other]))


def test_the_committed_pure_wheel_rows_pass_only_with_their_decision():
    """botocore and setuptools cite BUNDLE-COPYLEFT-4. Its `[[decision]]` row lists each exact
    tuple, so their components pass; without the row the gate refuses each one."""
    data = sl.tomllib.loads(sl.LICENCES_TOML.read_text(encoding="utf-8"))
    approved = sl.read_decisions(data)
    pure = [r for r in data["wheel"] if r["filename"].endswith("-py3-none-any.whl")]
    assert {r["filename"].split("-")[0] for r in pure} == {"botocore", "setuptools"}
    for row in pure:
        name, version, _ = sl.wheel_identity(Path(row["filename"]))
        for c in row["components"]:
            assert c["decision"] == "BUNDLE-COPYLEFT-4", c
            assert sl.component_cleared(name, version, c, approved), c
            without = {k: v for k, v in approved.items() if k != "BUNDLE-COPYLEFT-4"}
            assert not sl.component_cleared(name, version, c, without), c


# --- the stage keeps each wheel's own notices ----------------------------------------------------


def _notice_fixture(tmp_path: Path) -> tuple[Path, Path]:
    wheels = tmp_path / "wheels"
    _wheel(wheels, "six-1.17.0-py2.py3-none-any.whl", sbom=_sbom(("x", "MIT")))
    stage = tmp_path / "stage"
    site = stage / SITE
    with zipfile.ZipFile(wheels / "six-1.17.0-py2.py3-none-any.whl") as archive:
        archive.extractall(site)
    return stage, wheels


def test_a_stage_that_keeps_every_wheel_notice_passes(tmp_path):
    stage, wheels = _notice_fixture(tmp_path)
    sl.check_stage_carries_wheel_notices(stage, wheels)


@pytest.mark.parametrize("victim", ["six-1.dist-info/LICENSE", "six-1.dist-info/sboms/sbom.json"])
def test_a_stage_missing_or_changing_a_wheel_notice_is_refused(tmp_path, victim):
    stage, wheels = _notice_fixture(tmp_path)
    (stage / SITE / victim).unlink()
    with pytest.raises(StepFailed):
        sl.check_stage_carries_wheel_notices(stage, wheels)
    (stage / SITE / victim).write_bytes(b"changed")
    with pytest.raises(StepFailed):
        sl.check_stage_carries_wheel_notices(stage, wheels)


# --- the committed inventory -------------------------------------------------------------------


def _committed() -> list[dict]:
    return sl.tomllib.loads(sl.LICENCES_TOML.read_text(encoding="utf-8"))["wheel"]


def test_the_committed_inventory_lists_each_wheel_once_with_a_complete_review(tmp_path):
    rows = _committed()
    names = [r["filename"] for r in rows]
    assert len(names) == len(set(names)) == 95
    assert all(len(r["sha256"]) == 64 for r in rows)
    for row in rows:
        review = row["review"]
        assert review["by"].strip() and review["date"].strip(), row["filename"]
        assert review["upstream"] and all(u.strip() for u in review["upstream"]), row["filename"]
        assert sl._review_ok(review), row["filename"]
    # The generator prints evidence only. A reviewer writes `review`, never the worksheet.
    wheels = tmp_path / "wheels"
    _wheel(wheels, SCIPY, GFORTRAN)
    assert "review" not in sl.worksheet(wheels).replace("=", " ").split()


def test_every_committed_component_names_its_licence_text_and_what_it_covers():
    for row in _committed():
        for c in row["components"]:
            assert not {"disposition", "approval"} & set(c), c
            kind, _, name = c["text"].partition(":")
            assert kind in ("wheel", "staged") and name, c
            assert "file" not in c and isinstance(c["covers"], list), c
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
    copyleft = [c for rows in by.values() for c in rows if "GPL" in c["spdx"]]
    assert copyleft and all(c.get("decision", "").startswith("BUNDLE-") for c in copyleft)
