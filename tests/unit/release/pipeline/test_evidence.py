"""AT-E1: the sign-input and evidence formats round trip, and both loaders are strict."""

from __future__ import annotations

import datetime as dt
import json
from dataclasses import dataclass
from pathlib import Path

import pytest
from packaging_tools import candidate, channel_document, release_evidence
from packaging_tools.release_expectations import (
    PriorChannel,
    ReleaseExpectations,
    SetIdentity,
    document_policy,
)
from tests.unit.release._set_fixture import ENGINE_COMMIT, ENGINE_TAG, SHA, TARGETS, make_set
from tests.unit.release.pipeline._channel_fixture import document, refusal, site

CREATED = dt.datetime(2026, 12, 25, 10, 30, 5, tzinfo=dt.timezone.utc)
IDENTITY = SetIdentity(SHA, ENGINE_TAG, ENGINE_COMMIT)


@dataclass
class Run:
    inputs: Path
    evidence: Path
    build: dict[str, Path]
    candidate: Path


def _live(release_pins):
    data = document(latest="1.0.0", serial=60, yanked=("0.9.0",), message="m")
    return channel_document.read_live(site(data, release_pins.k1))


def _build_dirs(root: Path) -> dict[str, Path]:
    build = {}
    for target in TARGETS:
        directory = root / f"evidence-{target}"
        directory.mkdir(parents=True)
        (directory / "manifest.json").write_bytes(f"manifest {target}".encode())
        (directory / "sbom.cdx.json").write_bytes(f"sbom {target}".encode())
        build[target] = directory
    return build


def _candidate(root: Path, version: str = "1.0.1", cli_sha: str = SHA) -> Path:
    record = {
        "schema": candidate.SCHEMA,
        "cli_version": version,
        "cli_sha": cli_sha,
        "engine_tag": ENGINE_TAG,
        "engine_commit": ENGINE_COMMIT,
        "sha256sums_sha256": "c" * 64,
    }
    path = root / "candidate.json"
    path.write_text(json.dumps(record, sort_keys=True, indent=2) + "\n", encoding="utf-8")
    return path


def _run(release_pins, tmp_path: Path, *, first: bool = False) -> Run:
    version = "1.0.0" if first else "1.0.1"
    inputs, evidence = tmp_path / "inputs", tmp_path / "evidence"
    release_evidence.write_sign_inputs(
        inputs,
        run_id=123,
        version=version,
        created_at=CREATED,
        live=None if first else _live(release_pins),
    )
    build = _build_dirs(tmp_path)
    record = _candidate(tmp_path, version)
    loaded = release_evidence.load_sign_inputs(inputs)
    release_evidence.write_evidence(
        evidence, sign_inputs=loaded, build=build, candidate=record, identity=IDENTITY
    )
    return Run(inputs, evidence, build, record)


def _expected(version: str, prior: PriorChannel) -> ReleaseExpectations:
    return ReleaseExpectations(
        version,
        IDENTITY,
        document_policy(CREATED, prior),
        {t: f"manifest {t}".encode() for t in TARGETS},
        {t: f"sbom {t}".encode() for t in TARGETS},
    )


def _files(root: Path) -> set[str]:
    return {p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file()}


@pytest.mark.parametrize("first", [False, True], ids=["with-prior", "first-release"])
def test_both_formats_round_trip(release_pins, tmp_path, first: bool) -> None:
    run = _run(release_pins, tmp_path, first=first)
    prior = PriorChannel.first_release() if first else PriorChannel(60, ("0.9.0",), "m")
    version = "1.0.0" if first else "1.0.1"
    sign = release_evidence.load_sign_inputs(run.inputs)
    assert sign is not None
    assert (sign.run_id, sign.version, sign.created_at, sign.first_release) == (
        123,
        version,
        CREATED,
        first,
    )
    assert sign.prior() == prior
    expected_files = {"sign-inputs.json"}
    if not first:
        expected_files |= {"prior/version.json", "prior/version.json.sig"}
    assert _files(run.inputs) == expected_files
    assert set(json.loads((run.inputs / "sign-inputs.json").read_bytes())) == {
        "schema",
        "run_id",
        "version",
        "created_at",
        "first_release",
    }
    evidence = release_evidence.load_evidence(run.evidence)
    assert evidence is not None
    assert (evidence.run_id, evidence.version) == (123, version)
    assert evidence.candidate == run.candidate.read_bytes()
    assert evidence.expectations() == _expected(version, prior)
    assert _files(run.evidence) == (
        {"run.json", "candidate.json"}
        | {f"manifests/{t}.json" for t in TARGETS}
        | {f"sboms/{t}.cdx.json" for t in TARGETS}
        | {f"sign-inputs/{name}" for name in expected_files}
    )


def test_evidence_expectations_accept_a_real_set(release_pins, tmp_path) -> None:
    """The format carries everything the set verifier compares with."""
    fx = make_set(tmp_path, release_pins)
    policy = document_policy(CREATED, PriorChannel.first_release())
    fx.serial, fx.generated = policy.serial, policy.generated
    fx.refresh("primaries")
    inputs = tmp_path / "inputs"
    release_evidence.write_sign_inputs(
        inputs, run_id=1, version="1.0.0", created_at=CREATED, live=None
    )
    build = {}
    for target in TARGETS:
        directory = tmp_path / f"evidence-{target}"
        directory.mkdir()
        (directory / "manifest.json").write_bytes(fx.manifests[target])
        (directory / "sbom.cdx.json").write_bytes(fx.sbom_bytes[target])
        build[target] = directory
    out = tmp_path / "evidence"
    release_evidence.write_evidence(
        out,
        sign_inputs=release_evidence.load_sign_inputs(inputs),
        build=build,
        candidate=fx.path("candidate.json"),
        identity=IDENTITY,
    )
    evidence = release_evidence.load_evidence(out)
    assert evidence is not None
    names = candidate.verify_release_set(
        fx.dist, expected=evidence.expectations(), artifact_base=fx.base
    )
    assert len(names) == 36


def _edit_json(path: Path, **changes: object) -> None:
    value = json.loads(path.read_bytes())
    value.update(changes)
    path.write_text(json.dumps(value), encoding="utf-8")


BAD_SIGN_INPUTS = {
    "bool-run-id": {"run_id": True},
    "string-run-id": {"run_id": "123"},
    "float-run-id": {"run_id": 123.0},
    "zero-run-id": {"run_id": 0},
    "next-schema": {"schema": "decoy-release-sign-inputs/v2"},
    "newline-version": {"version": "1.0.1\n"},
    "local-version": {"version": "1.0.1+x"},
    "newline-time": {"created_at": "2026-12-25T10:30:05Z\n"},
    "short-time": {"created_at": "2026-1-25T10:30:05Z"},
    "extra-field": {"other": 1},
    "string-first": {"first_release": "false"},
    "first-with-prior": {"first_release": True, "version": "1.0.0"},
}


@pytest.mark.parametrize("cell", [*BAD_SIGN_INPUTS, "extra-file", "empty-dir", "symlink",
                                  "no-signature", "duplicate-key", "stray-signer"])  # fmt: skip
def test_strict_sign_inputs(release_pins, tmp_path, cell: str) -> None:
    run = _run(release_pins, tmp_path)
    head = run.inputs / "sign-inputs.json"
    if cell in BAD_SIGN_INPUTS:
        _edit_json(head, **BAD_SIGN_INPUTS[cell])
    elif cell == "extra-file":
        (run.inputs / "prior" / "other").write_bytes(b"x")
    elif cell == "empty-dir":
        (run.inputs / "other").mkdir()
    elif cell == "symlink":
        real = tmp_path / "real"
        (run.inputs / "prior" / "version.json").rename(real)
        (run.inputs / "prior" / "version.json").symlink_to(real)
    elif cell == "no-signature":
        (run.inputs / "prior" / "version.json.sig").unlink()
    elif cell == "duplicate-key":
        head.write_bytes(head.read_bytes().replace(b"{", b'{"run_id":123,', 1))
    else:
        (run.inputs / "prior" / "signer.pub.pem").write_text(
            release_pins.pem(release_pins.k1), encoding="utf-8"
        )
    with pytest.raises(ValueError) as caught:
        release_evidence.load_sign_inputs(run.inputs)
    refusal(caught.value, "release_evidence_invalid")


def test_a_first_release_claim_for_a_later_version_is_refused(release_pins, tmp_path) -> None:
    run = _run(release_pins, tmp_path, first=True)
    _edit_json(run.inputs / "sign-inputs.json", version="1.0.1")
    with pytest.raises(ValueError) as caught:
        release_evidence.load_sign_inputs(run.inputs)
    refusal(caught.value, "release_evidence_invalid")


def test_no_prior_is_not_written_for_a_later_version(release_pins, tmp_path) -> None:
    with pytest.raises(ValueError) as caught:
        release_evidence.write_sign_inputs(
            tmp_path / "i", run_id=1, version="1.0.1", created_at=CREATED, live=None
        )
    refusal(caught.value, "channel_unreadable")
    assert not (tmp_path / "i").exists()


@pytest.mark.parametrize("target", ["inputs", "evidence"])
def test_a_tampered_prior_is_refused_and_never_becomes_a_first_release(
    release_pins, tmp_path, target: str
) -> None:
    run = _run(release_pins, tmp_path)
    loaded = release_evidence.load_evidence(run.evidence)
    root = run.inputs if target == "inputs" else run.evidence / "sign-inputs"
    path = root / "prior" / "version.json"
    path.write_bytes(path.read_bytes().replace(b'"serial":60', b'"serial":59'))
    read = release_evidence.load_sign_inputs if target == "inputs" else None
    with pytest.raises(ValueError) as caught:
        if read is not None:
            read(run.inputs)
        else:
            release_evidence.load_evidence(run.evidence)
    refusal(caught.value, "channel_unreadable")
    assert loaded is not None


def test_expectations_authenticate_the_prior_again(release_pins, tmp_path) -> None:
    run = _run(release_pins, tmp_path)
    evidence = release_evidence.load_evidence(run.evidence)
    assert evidence is not None
    release_pins.main_file.write_text(release_pins.pem(release_pins.k2), encoding="utf-8")
    with pytest.raises(ValueError) as caught:
        evidence.expectations()
    refusal(caught.value, "channel_unreadable")


BAD_EVIDENCE = [
    "missing-target",
    "extra-file",
    "bool-run-id",
    "next-schema",
    "other-run-id",
    "other-identity",
    "other-candidate",
    "missing-sbom",
]


@pytest.mark.parametrize("cell", BAD_EVIDENCE)
def test_strict_evidence(release_pins, tmp_path, cell: str) -> None:
    run = _run(release_pins, tmp_path)
    head = run.evidence / "run.json"
    if cell == "missing-target":
        (run.evidence / "manifests" / "macos-arm64.json").unlink()
        (run.evidence / "sboms" / "macos-arm64.cdx.json").unlink()
    elif cell == "extra-file":
        (run.evidence / "manifests" / "windows-x86_64.json").write_bytes(b"x")
    elif cell == "bool-run-id":
        _edit_json(head, run_id=True)
    elif cell == "next-schema":
        _edit_json(head, schema="decoy-release-evidence/v2")
    elif cell == "other-run-id":
        _edit_json(head, run_id=124)
    elif cell == "other-identity":
        _edit_json(head, cli_sha="d" * 40)
    elif cell == "other-candidate":
        _candidate(tmp_path, cli_sha="d" * 40).replace(run.evidence / "candidate.json")
    else:
        (run.evidence / "sboms" / "linux-x86_64.cdx.json").unlink()
    with pytest.raises(ValueError) as caught:
        release_evidence.load_evidence(run.evidence)
    refusal(caught.value, "release_evidence_invalid")


@pytest.mark.parametrize("cell", ["missing-target", "extra-file", "other-identity", "used-out"])
def test_write_evidence_refuses_bad_inputs(release_pins, tmp_path, cell: str) -> None:
    run = _run(release_pins, tmp_path)
    build, identity, out = dict(run.build), IDENTITY, tmp_path / "second"
    if cell == "missing-target":
        del build["macos-arm64"]
    elif cell == "extra-file":
        (build["macos-arm64"] / "other").write_bytes(b"x")
    elif cell == "other-identity":
        identity = SetIdentity("d" * 40, ENGINE_TAG, ENGINE_COMMIT)
    else:
        out = run.evidence
    with pytest.raises(ValueError) as caught:
        release_evidence.write_evidence(
            out,
            sign_inputs=release_evidence.load_sign_inputs(run.inputs),
            build=build,
            candidate=run.candidate,
            identity=identity,
        )
    refusal(caught.value, "release_evidence_invalid")


def _disk_full_after_one_write(monkeypatch) -> None:
    real, done = Path.write_bytes, []

    def write_bytes(self: Path, data) -> int:
        if done:
            raise OSError(28, "SENTINEL")
        done.append(self)
        return real(self, data)

    monkeypatch.setattr(Path, "write_bytes", write_bytes)


@pytest.mark.parametrize("kind", ["sign-inputs", "evidence"])
def test_an_interrupted_write_leaves_nothing_and_a_retry_succeeds(
    release_pins, tmp_path, kind: str
) -> None:
    run = _run(release_pins, tmp_path)
    inputs = release_evidence.load_sign_inputs(run.inputs)
    live = inputs.live
    out = tmp_path / "out" / kind

    def write() -> None:
        if kind == "sign-inputs":
            release_evidence.write_sign_inputs(
                out, run_id=1, version="1.0.1", created_at=CREATED, live=live
            )
        else:
            release_evidence.write_evidence(
                out,
                sign_inputs=inputs,
                build=run.build,
                candidate=run.candidate,
                identity=IDENTITY,
            )

    with pytest.MonkeyPatch.context() as patched:
        _disk_full_after_one_write(patched)
        with pytest.raises(ValueError) as caught:
            write()
    refusal(caught.value, "release_evidence_invalid")
    assert list(out.parent.iterdir()) == []
    write()
    assert [p.name for p in out.parent.iterdir()] == [kind]


@pytest.mark.parametrize("kind", ["current-directory", "empty-directory", "dangling-link", "loop"])
def test_a_destination_that_exists_in_any_form_is_refused(
    release_pins, tmp_path, monkeypatch, kind: str
) -> None:
    here = tmp_path / "here"
    here.mkdir()
    monkeypatch.chdir(here)
    out = Path() if kind == "current-directory" else here / "out"
    if kind == "empty-directory":
        out.mkdir()
    elif kind == "dangling-link":
        out.symlink_to(tmp_path / "elsewhere")
    elif kind == "loop":
        out.symlink_to(out)
    with pytest.raises(ValueError) as caught:
        release_evidence.write_sign_inputs(
            out, run_id=1, version="1.0.0", created_at=CREATED, live=None
        )
    refusal(caught.value, "release_evidence_invalid")
    assert not (tmp_path / "elsewhere").exists()
    assert not any(here.glob("**/sign-inputs.json"))
