"""AT-E1, AT-E2, AT-E3, AT-E7 and AT-E8 of the S0a3 plan: every value a rule compares with comes from
`ReleaseExpectations`, never from the file under check.

Each end-to-end cell starts from a valid set and its `expected`, changes one thing, and remakes only
the layers above it, so the named fault is the only one left. `expected` is never rebuilt from the
changed set. Keys are throwaway.
"""

from __future__ import annotations

import dataclasses
import datetime as dt
import json
from pathlib import Path

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from packaging_tools import candidate as cand
from packaging_tools import make_version_document as mvd
from packaging_tools import sign_release
from packaging_tools.release_expectations import (
    DocumentPolicy,
    PriorChannel,
    ReleaseExpectations,
    document_policy,
    prior_from_document,
)
from tests.conftest import public_pem
from tests.unit.distribution._helpers import needs_ssh_keygen
from tests.unit.release._set_fixture import SetFixture, make_set, sbom_document

from decoy.distribution import version_document as vd

pytestmark = needs_ssh_keygen

VERSION = "1.0.0"
NOW = dt.datetime(2026, 12, 11, 12, 0, 0, tzinfo=dt.timezone.utc)
INVALID = r"^candidate_document_invalid$"


@pytest.fixture
def fx(tmp_path, release_pins) -> SetFixture:
    return make_set(tmp_path, release_pins)


def verify(fx: SetFixture, expected=None) -> frozenset[str]:
    return cand.verify_release_set(fx.dist, expected=expected or fx.expected, artifact_base=fx.base)


def refuses(fx: SetFixture, code: str, expected=None) -> None:
    with pytest.raises(ValueError) as caught:
        verify(fx, expected)
    assert str(caught.value) == code


def doc_cell(fx: SetFixture, **edits: object) -> None:
    fx.write_document(fx.document(**edits))
    fx.sidecars("version.json")
    fx.refresh("candidate")


def with_policy(fx: SetFixture, **fields: object):
    return dataclasses.replace(
        fx.expected, policy=dataclasses.replace(fx.expected.policy, **fields)
    )


# ------------------------------------------------------------------------------------- AT-E1
def test_document_fields_are_independent(fx):
    assert len(verify(fx)) == 36
    payload = vd.parse_document(fx.path("version.json").read_bytes())
    start = dt.datetime.strptime(payload["generated"], vd.TIME_FORMAT)
    want = (start + dt.timedelta(days=vd.DEFAULT_VALIDITY_DAYS)).strftime(vd.TIME_FORMAT)
    assert payload["expires"] == want
    edits = [
        {"expires": "2099-1-01T00:00:00Z"},
        {"expires": "2099-01-1T00:00:00Z"},
        {"expires": "2099-01-01T0:00:00Z"},
        {"expires": "2030-01-01T00:00:00Z"},
        {"serial": fx.serial + 1},
        {"generated": "2026-12-02T00:00:00Z"},
        {"yanked": ["0.9.0"]},
        {"message": "from the file"},
    ]
    for edit in edits:
        doc_cell(fx, **edit)
        refuses(fx, "candidate_document_invalid")


def test_document_policy_takes_the_larger_of_the_prior_serial_and_the_clock():
    epoch = int(NOW.timestamp())
    above = document_policy(NOW, PriorChannel(epoch + 50, ("0.9.0",), "kept"))
    assert (above.serial, above.yanked, above.message) == (epoch + 51, ("0.9.0",), "kept")
    below = document_policy(NOW, PriorChannel(5, (), ""))
    assert below.serial == epoch
    assert below.generated == "2026-12-11T12:00:00Z"
    assert document_policy(NOW.replace(microsecond=999_999), PriorChannel(5, (), "")) == below


@pytest.mark.parametrize(
    "clock",
    [dt.datetime(2026, 12, 11, 12), NOW.astimezone(dt.timezone(dt.timedelta(hours=2)))],
    ids=["naive", "not-utc"],
)
def test_document_policy_refuses_a_clock_that_is_not_utc(clock):
    with pytest.raises(ValueError, match=INVALID):
        document_policy(clock, PriorChannel.first_release())


def channel_document(fx: SetFixture, **edits: object) -> bytes:
    return vd.canonical_document_bytes(fx.document(**edits))


def sign(data: bytes, key: Ed25519PrivateKey) -> str:
    return sign_release.sign_bytes(data, key)


def test_prior_from_document_reads_a_verified_document(fx):
    data = channel_document(fx, yanked=["0.9.0"], message="kept")
    prior = prior_from_document(data, sign(data, fx.key), public_pem(fx.key))
    assert prior == PriorChannel(fx.serial, ("0.9.0",), "kept")
    assert PriorChannel.first_release() == PriorChannel(0, (), "")


@pytest.mark.parametrize(
    "cell", ["bad-signature", "serial-true", "serial-zero", "yanked-text", "unreadable"]
)
def test_prior_from_document_never_falls_back_to_the_first_release(fx, cell):
    key = fx.key
    data = channel_document(fx)
    sig = sign(data, key)
    if cell == "bad-signature":
        sig = sign(data, Ed25519PrivateKey.generate())
    elif cell == "unreadable":
        data = b"\xff\xfe"
        sig = sign(data, key)
    else:
        edit = {
            "serial-true": {"serial": True},
            "serial-zero": {"serial": 0},
            "yanked-text": {"yanked": "0.9.0"},
        }[cell]
        data = channel_document(fx, **edit)
        sig = sign(data, key)
    with pytest.raises(ValueError, match=INVALID):
        prior_from_document(data, sig, public_pem(key))


def test_release_metadata_refuses_a_generated_that_is_not_fixed_width(fx):
    policy = DocumentPolicy(7, "2026-1-01T00:00:00Z", (), "")
    with pytest.raises(ValueError, match=INVALID):
        mvd.release_metadata(VERSION, policy, artifact_base=fx.base)


# ------------------------------------------------------------------------------------- AT-E2
@pytest.fixture
def floor_one(monkeypatch, tmp_path):
    inputs = tmp_path / "release_inputs.toml"
    inputs.write_text('min_supported = "1.0.0"\n', encoding="utf-8")
    monkeypatch.setattr(mvd, "_RELEASE_INPUTS", inputs)


def test_floor_and_yank_use_the_installer_predicates(
    tmp_path, release_pins, floor_one, monkeypatch
):
    calls: list[str] = []
    real_floor, real_yank = vd.below_floor, vd.is_yanked
    monkeypatch.setattr(vd, "below_floor", lambda *a: calls.append("floor") or real_floor(*a))
    monkeypatch.setattr(vd, "is_yanked", lambda *a: calls.append("yank") or real_yank(*a))
    ok = make_set(tmp_path, release_pins)
    assert len(verify(ok)) == 36
    policy = ok.expected.policy
    calls.clear()
    mvd.release_metadata(VERSION, policy, artifact_base=ok.base)
    assert sorted(calls) == ["floor", "yank"]

    for version in ("1.0.0rc1", "0.9.9"):
        with pytest.raises(ValueError, match=INVALID):
            mvd.release_metadata(version, policy, artifact_base=ok.base)
        bad = dataclasses.replace(ok.expected, version=version)
        with pytest.raises(ValueError, match=INVALID):
            mvd.release_document_bytes(ok.dist, expected=bad, artifact_base=ok.base)
    yanked = DocumentPolicy(policy.serial, policy.generated, (VERSION,), "")
    with pytest.raises(ValueError, match=INVALID):
        mvd.release_metadata(VERSION, yanked, artifact_base=ok.base)


@pytest.mark.parametrize("version", ["1.0.0rc1", "0.9.9"])
def test_a_signed_set_below_the_floor_is_refused_by_the_verifier(
    tmp_path, release_pins, floor_one, version
):
    below = make_set(tmp_path, release_pins, version=version)
    refuses(below, "candidate_document_invalid")


def test_a_signed_set_that_yanks_its_own_version_is_refused(tmp_path, release_pins):
    yanked = make_set(tmp_path, release_pins, yanked=(VERSION,))
    refuses(yanked, "candidate_document_invalid")


# ------------------------------------------------------------------------------------- AT-E3
def other_value(field: str) -> str:
    return {
        "cli_sha": "c" * 40,
        "engine_tag": "v0.0.1",  # a valid tag that no release pin uses
        "engine_commit": "d" * 40,
        "cli_version": "1.0.1",
    }[field]


@pytest.mark.parametrize("field", ["cli_sha", "engine_tag", "engine_commit", "cli_version"])
def test_identity_is_independent(fx, field):
    assert len(verify(fx)) == 36
    path = fx.path("candidate.json")
    record = json.loads(path.read_text(encoding="utf-8"))
    assert record[field] != other_value(field)
    record[field] = other_value(field)
    path.write_text(json.dumps(record, sort_keys=True, indent=2) + "\n", encoding="utf-8")
    fx.sign_candidate()
    refuses(fx, "release_identity_mismatch")


# ------------------------------------------------------------------------------------- AT-E7
def test_installer_and_sbom_bytes(fx, tmp_path):
    text = fx.path("install.sh").read_text(encoding="utf-8")
    fx.replace("install.sh", text + "# another line\n")
    refuses(fx, "candidate_installer_key")
    fx.replace("install.sh", text)
    assert len(verify(fx)) == 36

    name = fx.sbom_of(fx.targets[0])
    other = {**sbom_document(VERSION), "serial": 2}
    fx.replace(name, json.dumps(other))
    refuses(fx, "candidate_sbom_invalid")

    old = json.dumps(sbom_document("0.9.0")).encode()
    fx.replace(name, old)
    own = dataclasses.replace(fx.expected, sboms={**fx.expected.sboms, fx.targets[0]: old})
    refuses(fx, "candidate_sbom_invalid", expected=own)


@pytest.mark.parametrize(
    "document",
    [
        {"bomFormat": "CycloneDX"},
        {"bomFormat": "CycloneDX", "metadata": {}},
        {"bomFormat": "CycloneDX", "metadata": {"component": {"version": 1}}},
        {"bomFormat": "CycloneDX", "metadata": {"component": {"version": "0.9.0"}}},
        {"bomFormat": "Other", "metadata": {"component": {"version": VERSION}}},
    ],
    ids=["no-metadata", "no-component", "version-not-text", "other-version", "other-format"],
)
def test_check_sbom_bytes_refuses(document):
    with pytest.raises(ValueError, match=r"^candidate_sbom_invalid$"):
        cand.check_sbom_bytes(json.dumps(document).encode(), VERSION)


@pytest.mark.parametrize(
    "declared", ["1.5", "1.7", 1.6, None], ids=["1.5", "1.7", "number", "missing"]
)
def test_check_sbom_bytes_refuses_a_version_other_than_1_6(declared):
    document = sbom_document(VERSION)
    if declared is None:
        del document["specVersion"]
    else:
        document["specVersion"] = declared
    with pytest.raises(ValueError, match=r"^candidate_sbom_invalid$"):
        cand.check_sbom_bytes(json.dumps(document).encode(), VERSION)


def test_the_generator_script_holds_the_version_the_content_rule_requires():
    script = Path(cand.__file__).resolve().parents[1] / "scripts" / "release" / "sbom.sh"
    assert f'SPEC_VERSION="{cand.SBOM_SPEC_VERSION}"' in script.read_text(encoding="utf-8")


def test_check_sbom_bytes_accepts_the_matching_version_and_refuses_bad_json():
    assert cand.check_sbom_bytes(json.dumps(sbom_document(VERSION)).encode(), VERSION) is None
    for data in (b"[]", b"not json", b'{"bomFormat": "CycloneDX", "bomFormat": "CycloneDX"}'):
        with pytest.raises(ValueError, match=r"^candidate_sbom_invalid$"):
            cand.check_sbom_bytes(data, VERSION)


def test_render_installer(fx):
    template = sign_release.INSTALLER_TEMPLATE.read_text(encoding="utf-8")
    text = sign_release.render_installer(template, public_pem(fx.key))
    sign_release.check_keys(text)
    assert sign_release.installer_pin_matches(text, public_pem(fx.key))
    pem_placeholder = "__DECOY_RELEASE_PUBLIC_KEY__"
    for broken in (
        template.replace(pem_placeholder, "x"),
        template + "\n# " + pem_placeholder + "\n",
    ):
        with pytest.raises(ValueError):
            sign_release.render_installer(broken, public_pem(fx.key))


# ------------------------------------------------------------------------------------- AT-E8
def test_the_size_limit_covers_the_final_document(fx, monkeypatch):
    limit = vd.MAX_DOCUMENT_BYTES
    floor = mvd.committed_min_supported()
    policy = fx.expected.policy
    bare = vd.build_document(
        latest=VERSION,
        min_supported=floor,
        artifacts={},
        serial=policy.serial,
        generated=policy.generated,
    )
    planned = mvd.release_metadata(VERSION, policy, artifact_base=fx.base)
    bare_size = len(vd.canonical_document_bytes(bare))
    full_size = len(vd.canonical_document_bytes(planned))
    assert full_size > bare_size

    def sized(message_length: int) -> DocumentPolicy:
        return dataclasses.replace(policy, message="m" * message_length)

    over = sized(limit - bare_size)
    with pytest.raises(ValueError, match=INVALID):
        mvd.release_metadata(VERSION, over, artifact_base=fx.base)
    with pytest.raises(ValueError, match=INVALID):
        mvd.release_document_bytes(
            fx.dist, expected=dataclasses.replace(fx.expected, policy=over), artifact_base=fx.base
        )

    edge = dataclasses.replace(fx.expected, policy=sized(limit - full_size))
    built: list[tuple[set[str], dict]] = []
    real = vd.build_document

    def spy(**kwargs):
        document = real(**kwargs)
        built.append((set(kwargs["artifacts"]), document))
        return document

    monkeypatch.setattr(vd, "build_document", spy)
    metadata = mvd.release_metadata(VERSION, edge.policy, artifact_base=fx.base)
    final = mvd.release_document_bytes(fx.dist, expected=edge, artifact_base=fx.base)
    assert len(vd.canonical_document_bytes(metadata)) == len(final) == limit
    assert [targets for targets, _ in built] == [cand.release_targets()] * 2
    assert metadata is built[0][1]


def test_the_expectations_class_reads_no_directory():
    names = {f.name for f in dataclasses.fields(ReleaseExpectations)}
    assert names == {"version", "identity", "policy", "stage_manifests", "sboms"}
    with pytest.raises(TypeError):
        ReleaseExpectations(Path("dist"))  # type: ignore[call-arg]


@pytest.mark.parametrize("floor", ["1.0..0", "not-a-version", ""])
def test_a_malformed_committed_floor_is_refused(fx, monkeypatch, tmp_path, floor):
    assert len(verify(fx)) == 36
    inputs = tmp_path / "release_inputs.toml"
    inputs.write_text(f'min_supported = "{floor}"\n', encoding="utf-8")
    monkeypatch.setattr(mvd, "_RELEASE_INPUTS", inputs)
    with pytest.raises(ValueError, match=INVALID):
        mvd.release_metadata(VERSION, fx.expected.policy, artifact_base=fx.base)
    refuses(fx, "candidate_document_invalid")
