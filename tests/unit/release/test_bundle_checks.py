"""AT-E0, AT-E4 and AT-E5 of the S0a3 plan: the bundle rule of `verify_release_set` is the build's own
stage checks plus the installer's extractor, bound to the stage manifests the caller expects.

Every cell remakes one bundle with the inner manifest signature, the outer sidecars and the
candidate layers valid, so the named fault is the only one left. Keys are throwaway.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path

import pytest
from packaging_tools import build_bundle
from packaging_tools import candidate as cand
from packaging_tools._verified_install import StepFailed
from tests.unit.distribution._helpers import needs_ssh_keygen
from tests.unit.release._set_fixture import SetFixture, make_set, new_member

from decoy.distribution import installer
from decoy.distribution.signing import canonical_bytes

pytestmark = needs_ssh_keygen

TARGET = "linux-x86_64"
VERSION = "1.0.0"


@pytest.fixture
def fx(tmp_path, release_pins) -> SetFixture:
    return make_set(tmp_path, release_pins)


def verify(fx: SetFixture) -> frozenset[str]:
    return cand.verify_release_set(fx.dist, expected=fx.expected, artifact_base=fx.base)


def refuses(fx: SetFixture, code: str) -> None:
    with pytest.raises(ValueError) as caught:
        verify(fx)
    assert str(caught.value) == code


def info(version: str = VERSION, target: str = TARGET) -> bytes:
    return build_bundle.bundle_info_bytes(version, target)


def drop_info(stage: Path) -> None:
    (stage / "BUNDLE_INFO.json").unlink()


def info_without_target(stage: Path) -> None:
    body = {"schema_version": "cli-bundle-info/v1", "version": VERSION}
    (stage / "BUNDLE_INFO.json").write_bytes(canonical_bytes(body))


def write_info(data: bytes) -> Callable[[Path], None]:
    return lambda stage: (stage / "BUNDLE_INFO.json").write_bytes(data)


def chmod(rel: str, mode: int) -> Callable[[Path], None]:
    return lambda stage: (stage / rel).chmod(mode)


def other_payload(stage: Path) -> None:
    (stage / "payload.txt").write_bytes(b"swapped\n")


# (id, mutation, the identity file is wrong, the tree is clean)
CELLS = [
    ("no-info", drop_info, True, False),
    ("info-without-target", info_without_target, True, False),
    ("info-other-version", write_info(info("0.9.0")), True, False),
    ("info-other-target", write_info(info(VERSION, "macos-arm64")), True, False),
    (
        "info-pretty-printed",
        write_info(json.dumps(json.loads(info()), indent=2).encode()),
        False,
        False,
    ),
    ("launcher-0644", chmod("decoy", 0o644), False, False),
    ("interpreter-0644", chmod("python/bin/python3", 0o644), False, False),
    ("payload-replaced", other_payload, False, True),
]


def bad_bundle(fx: SetFixture, monkeypatch, mutate: Callable[[Path], None]) -> None:
    """Make ``TARGET`` from a stage ``mutate`` edited. `finish_bundle` runs the identity check
    itself, so it is switched off for this one call: the cell needs the archive it would refuse."""
    with monkeypatch.context() as patch:
        patch.setattr(build_bundle, "check_stage_identity", lambda stage: None)
        fx.make_bundle(TARGET, mutate=mutate)
    fx.refresh("primaries")


def extract(fx: SetFixture, tmp_path: Path) -> Path:
    data = fx.path(fx.bundle(TARGET)).read_bytes()
    return installer.extract_bundle(data, tmp_path / "x")


@pytest.mark.parametrize(
    ("mutate", "bad_identity", "clean"), [c[1:] for c in CELLS], ids=[c[0] for c in CELLS]
)
def test_a_bundle_the_stage_checks_refuse(fx, monkeypatch, tmp_path, mutate, bad_identity, clean):
    bad_bundle(fx, monkeypatch, mutate)
    root = extract(fx, tmp_path)
    assert build_bundle.stage_tree_clean(root, version=VERSION, target=TARGET) is clean
    if bad_identity:
        with pytest.raises(StepFailed) as caught:
            build_bundle.check_stage_identity(root)
        assert caught.value.code == "release_identity_mismatch"
    else:
        build_bundle.check_stage_identity(root)
    refuses(fx, "candidate_bundle_identity")


def test_a_replaced_payload_is_caught_by_the_expected_stage_manifest_alone(fx, monkeypatch):
    bad_bundle(fx, monkeypatch, other_payload)
    assert fx.manifests[TARGET] != fx.expected.stage_manifests[TARGET]
    refuses(fx, "candidate_bundle_identity")


def test_the_valid_set_runs_both_stage_checks_once_per_bundle(fx, monkeypatch):
    clean: list[bool] = []
    identity: list[str] = []
    real_clean, real_identity = build_bundle.stage_tree_clean, build_bundle.check_stage_identity

    def spy_clean(root, **kwargs):
        clean.append(real_clean(root, **kwargs))
        return clean[-1]

    def spy_identity(stage):
        real_identity(stage)
        identity.append(stage.name)

    monkeypatch.setattr(build_bundle, "stage_tree_clean", spy_clean)
    monkeypatch.setattr(build_bundle, "check_stage_identity", spy_identity)
    assert len(verify(fx)) == 36
    assert clean == [True, True, True]
    assert len(identity) == 3


def test_stage_tree_clean_without_arguments_uses_the_manifests_own_names(fx, tmp_path):
    root = extract(fx, tmp_path)
    assert build_bundle.stage_tree_clean(root) is True
    assert build_bundle.stage_tree_clean(root, version="9.9.9", target=TARGET) is False
    (root / "payload.txt").write_bytes(b"changed\n")
    assert build_bundle.stage_tree_clean(root) is False


def test_a_call_without_expected_is_a_type_error(fx):
    with pytest.raises(TypeError):
        cand.verify_release_set(fx.dist, artifact_base=fx.base)  # type: ignore[call-arg]


def test_a_wrong_pin_is_reported_before_a_wrong_stage_manifest(fx):
    fx.make_bundle(TARGET, main_pin=fx.pins.main_file.read_bytes() + b"# edited\n")
    fx.refresh("primaries")
    assert fx.manifests[TARGET] != fx.expected.stage_manifests[TARGET]
    refuses(fx, "candidate_bundle_key")


def test_a_stage_manifest_for_another_target_is_not_accepted(fx):
    swapped = {
        **fx.expected.stage_manifests,
        TARGET: fx.expected.stage_manifests["macos-arm64"],
    }
    expected = type(fx.expected)(
        fx.expected.version, fx.expected.identity, fx.expected.policy, swapped, fx.expected.sboms
    )
    with pytest.raises(ValueError, match=r"^candidate_bundle_identity$"):
        cand.verify_release_set(fx.dist, expected=expected, artifact_base=fx.base)


# Acceptance cells for AT-E5, the verifier side.
def test_a_signed_bundle_with_a_repeated_payload_member(fx):
    def edit(top, members):
        payload = next(m for m in members if m[0].name == f"{top}/payload.txt")
        return [*members, new_member(payload[0].name, b"second copy\n")]

    top = fx.top(TARGET)
    fx.edit_bundle(TARGET, lambda members: edit(top, members))
    refuses(fx, "candidate_bundle_identity")


# ---------------------------------------------------------------------------- AT-R4: the SBOM binding
OTHER = "macos-arm64"


def _bumped(fx: SetFixture, target: str) -> bytes:
    """A valid SBOM for ``target`` that lists another dependency version than its bundle does."""
    document = json.loads(fx.sbom_bytes[target])
    document["components"][0]["version"] = "2.0"
    return json.dumps(document).encode()


def test_two_targets_with_their_sboms_swapped_are_refused(fx):
    first, second = fx.sbom_of(TARGET), fx.sbom_of(OTHER)
    one, two = fx.path(first).read_bytes(), fx.path(second).read_bytes()
    assert one != two
    fx.path(first).write_bytes(two)
    fx.path(second).write_bytes(one)
    fx.refresh("sidecars")
    refuses(fx, "candidate_sbom_invalid")


def _expecting_sbom(fx: SetFixture, target: str, data: bytes):
    """The caller's expectations with only the SBOM bytes of ``target`` changed."""
    expected = fx.expected
    return type(expected)(
        expected.version,
        expected.identity,
        expected.policy,
        expected.stage_manifests,
        {**expected.sboms, target: data},
    )


def test_an_sbom_that_differs_from_the_expected_bytes_is_refused(fx):
    # The set, its sidecars, signatures and bundle manifest are untouched and agree with each
    # other. Only the caller's expected bytes differ, so only that comparison can refuse.
    aligned = _expecting_sbom(fx, TARGET, _bumped(fx, TARGET))
    with pytest.raises(ValueError, match=r"^candidate_sbom_invalid$"):
        cand.verify_release_set(fx.dist, expected=aligned, artifact_base=fx.base)


def test_an_sbom_that_differs_from_the_bundle_manifest_entry_is_refused(fx):
    # The caller's expectation, the file, its sidecars and signatures all agree on the new bytes.
    # The bundle and its expected manifest are untouched, so only the digest binding can refuse.
    other = _bumped(fx, TARGET)
    fx.replace(fx.sbom_of(TARGET), other)
    aligned = _expecting_sbom(fx, TARGET, other)
    with pytest.raises(ValueError, match=r"^candidate_sbom_invalid$"):
        cand.verify_release_set(fx.dist, expected=aligned, artifact_base=fx.base)


def test_the_old_single_sbom_name_is_not_in_the_set(fx):
    fx.path(f"decoy-{VERSION}-sbom.cdx.json").write_bytes(fx.sbom_bytes[TARGET])
    fx.refresh("sidecars")
    refuses(fx, "candidate_set_mismatch")


def test_a_missing_target_sbom_is_refused(fx):
    fx.path(fx.sbom_of(OTHER)).unlink()
    refuses(fx, "candidate_set_mismatch")


@pytest.mark.parametrize(
    "document",
    [
        {
            "bomFormat": "CycloneDX",
            "metadata": {"component": {"name": "other", "version": VERSION}},
        },
        {"bomFormat": "CycloneDX", "metadata": {"component": {"version": VERSION}}},
        {"bomFormat": "CycloneDX", "metadata": {"component": {"name": 7, "version": VERSION}}},
    ],
    ids=["other-name", "no-name", "name-not-text"],
)
def test_check_sbom_bytes_names_the_cli_root(document):
    with pytest.raises(ValueError, match=r"^candidate_sbom_invalid$"):
        cand.check_sbom_bytes(json.dumps(document).encode(), VERSION)
