"""The licence gate binds a stage to the review that cleared it, and the key signs only that stage.

`assemble_stage` hashes the archive it extracts, `licence_gate` writes `LICENCE_REVIEW.json`, and
`finish_bundle` (with a key) and `sign_set` refuse a stage whose receipt no longer matches the pin or
the review data of the checkout.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest
from packaging_tools import build_bundle
from packaging_tools import licence_receipt as rc
from packaging_tools import stage_licences as sl
from packaging_tools._verified_install import StepFailed
from tests.unit.release._stage_fixture import (
    FIXTURE_DECISION,
    LIBOTHER,
    LIBWIDGET,
    MODEL_PIN,
    WIDGET_WHEEL,
    fake_install,
    make_interpreter_archive,
    pin_archive,
    widget_licences,
    widget_wheel,
    write_dist_info,
)

from decoy.distribution.signing import canonical_bytes

CODE = "bundle_legal_file_missing"
SITE = "python/lib/python3.12/site-packages"


@pytest.fixture
def parts(tmp_path, monkeypatch):
    calls: list[list[str]] = []
    monkeypatch.setattr(
        build_bundle, "_run", lambda cmd, env=None: (calls.append(cmd), fake_install(cmd))
    )
    archive = make_interpreter_archive(tmp_path, tmp_path / "ctl")
    wheels = tmp_path / "wheels"
    wheels.mkdir()
    return {"archive": archive, "wheels": wheels, "calls": calls, "tmp": tmp_path}


def _assemble(parts) -> Path:
    return build_bundle.assemble_stage(
        version="1.0.0",
        target="linux-x86_64",
        python_archive=parts["archive"],
        wheels_dir=parts["wheels"],
        out_dir=parts["tmp"] / "out",
        ner_model=MODEL_PIN,
    )


def _sealed(parts, monkeypatch) -> Path:
    pin_archive(monkeypatch, parts["archive"])
    stage = _assemble(parts)
    build_bundle.add_sbom(stage, b"{}")
    return stage


def _refused(code: str, fn, *args, **kwargs) -> None:
    with pytest.raises(StepFailed) as err:
        fn(*args, **kwargs)
    assert err.value.code == code


# --- the archive -------------------------------------------------------------------------------


def test_a_one_byte_changed_archive_is_refused_before_it_is_extracted(parts, monkeypatch):
    pin_archive(monkeypatch, parts["archive"])
    data = bytearray(parts["archive"].read_bytes())
    data[-1] ^= 1
    parts["archive"].write_bytes(bytes(data))
    _refused("interpreter_target_mismatch", _assemble, parts)
    assert not (parts["tmp"] / "out" / "decoy-1.0.0-linux-x86_64" / "python").exists()
    assert parts["calls"] == []


def test_an_archive_with_the_right_version_and_another_digest_is_refused(parts):
    # No pin patch: the real pin is the digest of the real python-build-standalone archive.
    _refused("interpreter_target_mismatch", _assemble, parts)
    assert parts["calls"] == []


def test_the_stage_carries_a_receipt_of_the_runtime_pin_and_the_review(parts, monkeypatch):
    stage = _sealed(parts, monkeypatch)
    receipt = json.loads((stage / sl.RECEIPT_NAME).read_bytes())
    assert receipt["runtime_sha256"] == sl.pinned_runtime_sha256("linux-x86_64")
    assert receipt["review_sha256"] == rc.review_sha256()
    assert receipt["payload_sha256"] == rc.payload_sha256(stage)
    assert [w["filename"] for w in receipt["wheels"]] == ["decoy_cli-1.0.0-py3-none-any.whl"]
    listed = {e["path"] for e in json.loads((stage / "manifest.json").read_bytes())["files"]}
    assert sl.RECEIPT_NAME in listed
    rc.check_review_receipt(stage, target="linux-x86_64")


# --- the signing side --------------------------------------------------------------------------


def _key():
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    return Ed25519PrivateKey.generate()


def _sign(stage: Path, tmp_path: Path) -> None:
    build_bundle.finish_bundle(stage, out_dir=tmp_path / "signed", private_key=_key())


def test_a_stage_with_a_matching_receipt_is_signed(parts, monkeypatch):
    _sign(_sealed(parts, monkeypatch), parts["tmp"])


def test_changed_review_data_after_staging_refuses_the_key(parts, monkeypatch, tmp_path):
    stage = _sealed(parts, monkeypatch)
    edited = tmp_path / "licences.toml"
    edited.write_bytes(sl.LICENCES_TOML.read_bytes() + b"# a reviewer edited the data\n")
    monkeypatch.setattr(sl, "LICENCES_TOML", edited)
    _refused(CODE, _sign, stage, parts["tmp"])
    assert not list((parts["tmp"] / "signed").glob("*.sig"))


def test_a_changed_staged_text_after_staging_refuses_the_key(parts, monkeypatch, tmp_path):
    stage = _sealed(parts, monkeypatch)
    copy = tmp_path / "staged_licences"
    shutil.copytree(sl.STAGED_DIR, copy)
    first = next(p for p in sorted(copy.rglob("*")) if p.is_file())
    first.write_bytes(first.read_bytes() + b"x")
    monkeypatch.setattr(sl, "STAGED_DIR", copy)
    _refused(CODE, _sign, stage, parts["tmp"])


def test_a_stage_with_no_receipt_refuses_the_key(parts, monkeypatch):
    stage = _sealed(parts, monkeypatch)
    (stage / sl.RECEIPT_NAME).unlink()
    _refused(CODE, _sign, stage, parts["tmp"])


def _rewrite(stage: Path, **edit: object) -> None:
    path = stage / sl.RECEIPT_NAME
    path.write_bytes(canonical_bytes({**json.loads(path.read_bytes()), **edit}))


@pytest.mark.parametrize(
    "edit",
    [
        {"runtime_sha256": "0" * 64},
        {"review_sha256": "0" * 64},
        {"payload_sha256": "0" * 64},
        {"wheels": "not a list"},
        {"wheels": []},
        {"wheels": [{"filename": "x"}]},
        {"schema": "other"},
    ],
)
def test_a_receipt_that_does_not_match_is_refused(parts, monkeypatch, edit):
    stage = _sealed(parts, monkeypatch)
    _rewrite(stage, **edit)
    _refused(CODE, rc.check_review_receipt, stage, target="linux-x86_64")


def test_a_receipt_for_another_target_is_refused(parts, monkeypatch):
    stage = _sealed(parts, monkeypatch)
    _refused(CODE, rc.check_review_receipt, stage, target="linux-aarch64")


def _resealed(stage: Path) -> None:
    """What a tamperer does after the edit: regenerate the manifest so every manifest check passes."""
    build_bundle.add_sbom(stage, b"{}")
    assert build_bundle.stage_tree_clean(stage)


def test_a_staged_licence_removed_and_the_manifest_regenerated_refuses_the_key(parts, monkeypatch):
    stage = _sealed(parts, monkeypatch)
    text = next(p for p in sorted((stage / sl.STAGE_LICENCE_DIR).rglob("*")) if p.is_file())
    text.unlink()
    _resealed(stage)
    _refused(CODE, _sign, stage, parts["tmp"])
    assert not list((parts["tmp"] / "signed").glob("*.sig"))


def test_a_same_version_file_replaced_and_the_manifest_regenerated_refuses_the_key(
    parts, monkeypatch
):
    stage = _sealed(parts, monkeypatch)
    (stage / SITE / "decoy" / "__init__.py").write_text("replaced\n", encoding="utf-8")
    _resealed(stage)
    _refused(CODE, _sign, stage, parts["tmp"])
    assert not list((parts["tmp"] / "signed").glob("*.sig"))


def _rewritten(stage: Path, parts) -> None:
    """The tamperer's second step: a receipt made for the edited stage, so its digest matches."""
    (stage / sl.RECEIPT_NAME).unlink()
    rc.write_review_receipt(stage, target="linux-x86_64", wheels_dir=parts["wheels"])
    _resealed(stage)


def test_an_edited_staged_licence_with_a_rewritten_receipt_still_refuses_the_key(
    parts, monkeypatch
):
    stage = _sealed(parts, monkeypatch)
    text = next(p for p in sorted((stage / sl.STAGE_LICENCE_DIR).rglob("*")) if p.is_file())
    text.write_bytes(text.read_bytes() + b"edited")
    _rewritten(stage, parts)
    sl.check_payload_clean(stage)
    _refused(CODE, _sign, stage, parts["tmp"])
    assert not list((parts["tmp"] / "signed").glob("*.sig"))


def test_a_removed_installed_licence_with_a_rewritten_receipt_still_refuses_the_key(
    parts, monkeypatch
):
    stage = _sealed(parts, monkeypatch)
    for text in (stage / SITE).glob("*.dist-info/LICENSE"):
        text.unlink()
    _rewritten(stage, parts)
    _refused(CODE, _sign, stage, parts["tmp"])


def test_a_receipt_regenerated_for_another_wheel_set_is_refused(parts, monkeypatch):
    stage = _sealed(parts, monkeypatch)
    receipt = json.loads((stage / sl.RECEIPT_NAME).read_bytes())
    receipt["wheels"] = [
        {"filename": "decoy_cli-9.9.9-py3-none-any.whl", "sha256": "0" * 64},
    ]
    (stage / sl.RECEIPT_NAME).write_bytes(canonical_bytes(receipt))
    _refused(CODE, rc.check_review_receipt, stage, target="linux-x86_64")


def test_a_receipt_is_not_written_for_an_empty_wheel_pool(parts, monkeypatch):
    stage = _sealed(parts, monkeypatch)
    (stage / sl.RECEIPT_NAME).unlink()
    empty = parts["tmp"] / "empty"
    empty.mkdir()
    _refused(CODE, rc.write_review_receipt, stage, target="linux-x86_64", wheels_dir=empty)


@pytest.mark.parametrize("leftover", ["python/lib/python3.12/ensurepip", "python/x/pip-1.whl"])
def test_a_payload_with_a_wheel_or_ensurepip_is_refused(parts, monkeypatch, leftover):
    stage = _sealed(parts, monkeypatch)
    target = stage / leftover
    if leftover.endswith(".whl"):
        target.parent.mkdir(parents=True)
        target.write_bytes(b"PK")
    else:
        target.mkdir(parents=True)
    _refused(CODE, sl.check_payload_clean, stage)
    _refused(CODE, rc.check_review_receipt, stage, target="linux-x86_64")


def test_an_unsigned_finish_needs_no_receipt(parts, monkeypatch):
    stage = _sealed(parts, monkeypatch)
    (stage / sl.RECEIPT_NAME).unlink()
    build_bundle.finish_bundle(stage, out_dir=parts["tmp"] / "unsigned")


# --- package rows ------------------------------------------------------------------------------

DECISION = (
    '[[decision]]\nid = "D"\nby = "owner"\ndate = "2026-12-14"\napproves = [\n'
    '  { package = "certifi", version = "2026.11.20", component = "certifi", spdx = "MPL-2.0" },\n]\n'
)


def _row(name="certifi", version="2026.11.20", spdx="MPL-2.0", decision: str | None = "D") -> str:
    cited = f'decision = "{decision}"\n' if decision else ""
    return f'[[package]]\nname = "{name}"\nversion = "{version}"\nspdx = "{spdx}"\n{cited}'


def _packages(tmp_path: Path, rows: str, *dists: tuple[str, str]) -> tuple[Path, Path]:
    stage = tmp_path / "stage"
    for name, version in dists:
        write_dist_info(stage / SITE, name, version)
    allow = tmp_path / "licences.toml"
    allow.write_text(rows, encoding="utf-8")
    return stage, allow


CERTIFI = ("certifi", "2026.11.20")


def test_a_decided_copyleft_package_passes(tmp_path):
    stage, allow = _packages(tmp_path, DECISION + _row(), CERTIFI)
    sl.check_package_rows(stage, allowlist=allow)


SIX = ("six", "1.17.0")


@pytest.mark.parametrize(
    ("rows", "dists"),
    [
        (_row(decision=None), [CERTIFI]),  # an undecided copyleft package refuses until decided
        (DECISION + _row(decision=None), [CERTIFI]),
        (DECISION + _row(version="2026.12.1"), [("certifi", "2026.12.1")]),  # another version
        (DECISION + _row(spdx="MPL-2.0 AND MIT"), [CERTIFI]),  # another spdx
        (DECISION + _row(name="six", version="1.17.0", spdx="MIT", decision="D"), [SIX]),
        ("", [CERTIFI]),  # no row at all
    ],
    ids=[
        "undecided",
        "undecided-with-decisions",
        "other-version",
        "other-spdx",
        "permissive-decided",
        "no-row",
    ],
)
def test_a_package_the_owner_has_not_approved_is_refused(tmp_path, rows, dists):
    stage, allow = _packages(tmp_path, rows, *dists)
    _refused(CODE, sl.check_package_rows, stage, allowlist=allow)


def test_the_bundles_own_projects_need_no_row(tmp_path):
    stage, allow = _packages(
        tmp_path,
        "",
        ("decoy-cli", "1.0.0"),
        ("decoy-engine", "0.28.14"),
        ("decoy-engine-native", "0.1.0"),
    )
    sl.check_package_rows(stage, allowlist=allow)


# --- reviewed wheel rows at signing --------------------------------------------------------------
# V1 covers accidental mistakes. A deliberate edit of a stage plus a rewritten receipt and manifest is
# a V2 item (an authenticated payload digest bound to the target and the checkout revision).


def _with_widget(
    parts,
    monkeypatch,
    *,
    components: list[str] | None = None,
    decisions: str = FIXTURE_DECISION,
    notice: bool = True,
    tag: str = "py3-none-linux_x86_64",
) -> Path:
    """A sealed stage that also installs a platform wheel ``widget`` with its own reviewed row (when
    ``components`` is given), under a fixture copy of `licences.toml` that holds the decision rows."""
    stage = _sealed(parts, monkeypatch)
    write_dist_info(stage / SITE, "widget", "1.0")
    record = stage / SITE / "widget-1.0.dist-info"
    (record / "WHEEL").write_text(f"Wheel-Version: 1.0\nTag: {tag}\n", encoding="utf-8")
    if notice:
        (record / "NOTICE").write_text("widget notice\n", encoding="utf-8")
    sha = widget_wheel(parts["wheels"])
    fixture = widget_licences(parts["tmp"], sha, components, decisions)
    monkeypatch.setattr(sl, "LICENCES_TOML", fixture)
    _rewritten(stage, parts)
    return stage


def _signers(stage: Path, parts):
    """Both reach `check_review_receipt`: the direct call, and `finish_bundle` with a key."""
    return [
        lambda: rc.check_review_receipt(stage, target="linux-x86_64"),
        lambda: _sign(stage, parts["tmp"]),
    ]


def _all_refuse(stage: Path, parts) -> None:
    for signer in _signers(stage, parts):
        _refused(CODE, signer)
    assert not list((parts["tmp"] / "signed").glob("*.sig"))


@pytest.mark.parametrize(
    "tag",
    [
        "py3-none-linux_x86_64",  # a manylinux filename, an internal linux tag (LightGBM)
        "cp312-cp312-manylinux_2_28_x86_64.manylinux_2_17_x86_64",  # two platforms in one line
    ],
)
def test_a_cleared_platform_wheel_row_is_signed(parts, monkeypatch, tag):
    stage = _with_widget(parts, monkeypatch, components=[LIBWIDGET], tag=tag)
    rc.check_review_receipt(stage, target="linux-x86_64")
    _sign(stage, parts["tmp"])


def test_a_wheel_owned_notice_that_is_missing_refuses_the_key(parts, monkeypatch):
    """The package LICENSE is present, so only the row's own text is missing."""
    stage = _with_widget(parts, monkeypatch, components=[LIBWIDGET], notice=False)
    assert (stage / SITE / "widget-1.0.dist-info" / "LICENSE").is_file()
    _all_refuse(stage, parts)


def test_an_empty_wheel_owned_notice_refuses_the_key(parts, monkeypatch):
    stage = _with_widget(parts, monkeypatch, components=[LIBWIDGET])
    (stage / SITE / "widget-1.0.dist-info" / "NOTICE").write_bytes(b"")
    _rewritten(stage, parts)
    _all_refuse(stage, parts)


def test_a_component_citing_an_absent_decision_refuses_the_key(parts, monkeypatch):
    stage = _with_widget(parts, monkeypatch, components=[LIBWIDGET], decisions="")
    _all_refuse(stage, parts)


def test_a_decision_missing_one_tuple_refuses_the_key(parts, monkeypatch):
    stage = _with_widget(parts, monkeypatch, components=[LIBWIDGET, LIBOTHER])
    _all_refuse(stage, parts)


def test_a_row_without_a_complete_review_refuses_the_key(parts, monkeypatch):
    stage = _with_widget(parts, monkeypatch, components=[LIBWIDGET])
    text = sl.LICENCES_TOML.read_text(encoding="utf-8").replace('by = "fixture", ', "")
    sl.LICENCES_TOML.write_text(text, encoding="utf-8")
    _rewritten(stage, parts)
    _all_refuse(stage, parts)


def test_a_platform_wheel_with_no_row_refuses_the_key(parts, monkeypatch):
    stage = _with_widget(parts, monkeypatch)
    _all_refuse(stage, parts)


def test_a_receipt_wheel_digest_that_differs_from_the_row_refuses_the_key(parts, monkeypatch):
    stage = _with_widget(parts, monkeypatch, components=[LIBWIDGET])
    receipt = json.loads((stage / sl.RECEIPT_NAME).read_bytes())
    (item,) = [w for w in receipt["wheels"] if w["filename"] == WIDGET_WHEEL]
    item["sha256"] = "0" * 64
    (stage / sl.RECEIPT_NAME).write_bytes(canonical_bytes(receipt))
    _refused(CODE, rc.check_review_receipt, stage, target="linux-x86_64")


def test_the_payload_check_runs_inside_the_stage_check(parts, monkeypatch):
    stage = _sealed(parts, monkeypatch)
    (stage / "python/x").mkdir(parents=True)
    (stage / "python/x/pip-1.whl").write_bytes(b"PK")
    _refused(CODE, sl.verify_stage_licences, stage, target="linux-x86_64", wheels=[])


@pytest.mark.parametrize(
    "conflicting_first", [True, False], ids=["conflict-first", "conflict-last"]
)
def test_two_rows_for_one_filename_give_one_outcome_in_either_order(
    parts, monkeypatch, conflicting_first
):
    """Another row for the same filename with another sha256 does not change the row the exact
    pair selects: assembly, the stage check and signing agree whatever the row order."""
    stage = _with_widget(parts, monkeypatch, components=[LIBWIDGET])
    text = sl.LICENCES_TOML.read_text(encoding="utf-8")
    head, marker, block = text.rpartition("\n[[wheel]]\n")
    other = block.replace(block.split('sha256 = "')[1][:64], "1" * 64)
    rows = [marker + other, marker + block]
    rows = rows if conflicting_first else rows[::-1]
    sl.LICENCES_TOML.write_text(head + "".join(rows), encoding="utf-8")
    _rewritten(stage, parts)
    assert sl.check_wheel_inventory(parts["wheels"], allowlist=sl.LICENCES_TOML) == []
    rc.check_review_receipt(stage, target="linux-x86_64")
    _sign(stage, parts["tmp"])


def test_a_known_filename_with_another_digest_is_refused_at_assembly_and_signing(
    parts, monkeypatch
):
    stage = _with_widget(parts, monkeypatch, components=[LIBWIDGET])
    text = sl.LICENCES_TOML.read_text(encoding="utf-8")
    sha = text.rpartition('sha256 = "')[2][:64]
    sl.LICENCES_TOML.write_text(text.replace(sha, "1" * 64), encoding="utf-8")
    _rewritten(stage, parts)
    _refused(CODE, sl.check_wheel_inventory, parts["wheels"], allowlist=sl.LICENCES_TOML)
    _all_refuse(stage, parts)
