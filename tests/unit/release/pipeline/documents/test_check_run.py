"""AT-R1: `check-run` binds one tag run, its artifacts and the approved `SHA256SUMS` digest."""

from __future__ import annotations

import hashlib
import json
import shutil
from pathlib import Path

import pytest
from packaging_tools import release_evidence, release_inventory
from packaging_tools.verified_install import StepFailed
from tests.unit.release.pipeline.documents import _doc_fixture as fix

from decoy.distribution import signing
from decoy.distribution import version_document as vd


@pytest.fixture
def run(release_pins, tmp_path, monkeypatch) -> fix.TagRun:
    head = fix.make_checkout(tmp_path, monkeypatch)
    fx = fix.make_release(tmp_path / "one", release_pins)
    fix.write_artifacts(fx, tmp_path / "art")
    return fix.TagRun(fx, tmp_path / "art", head, fix.run_answer(head))


def _sums(run: fix.TagRun) -> str:
    return hashlib.sha256(run.fx.path("SHA256SUMS").read_bytes()).hexdigest()


def _check(run: fix.TagRun, out: Path, **over) -> str:
    kwargs = {
        "run_id": fix.RUN_ID,
        "version": "1.0.0",
        "sums_sha256": _sums(run),
        "artifacts": run.artifacts,
        "out": out,
        "get_json": run.get_json,
    } | over
    run_id, version, sums = (kwargs.pop(k) for k in ("run_id", "version", "sums_sha256"))
    return fix.rel_run.check_run(run_id, version, sums, **kwargs)


def _refused(run: fix.TagRun, out: Path, code: str, **over) -> None:
    with pytest.raises((StepFailed, ValueError)) as caught:
        _check(run, out, **over)
    assert str(caught.value) == code
    assert not out.exists(), "a refused run must leave nothing to upload"


def test_the_good_run_passes(run, tmp_path) -> None:
    out = tmp_path / "out"
    digest = _check(run, out)
    inventory = release_inventory.load_inventory(out / "verified" / "inventory.json", sha256=digest)
    assert inventory.version == "1.0.0"
    release_inventory.check_files(run.artifacts / "release-set", inventory)
    assert (out / "verified" / "version.json").read_bytes() == fix.sealed_of(run.fx)
    evidence = release_evidence.load_evidence(out / "evidence")
    assert (evidence.run_id, evidence.version) == (fix.RUN_ID, "1.0.0")
    assert evidence.candidate == run.fx.path("candidate.json").read_bytes()
    assert sorted(p.name for p in out.iterdir()) == ["evidence", "verified"]


@pytest.mark.parametrize(
    "edit",
    [
        {"id": fix.RUN_ID + 1},
        {"id": str(fix.RUN_ID)},
        {"repository": {"full_name": "someone/decoy"}},
        {"head_repository": {"full_name": "someone/decoy"}},
        {"head_repository": None},
        {"path": ".github/workflows/ci.yml"},
        {"event": "workflow_dispatch"},
        {"head_branch": "main"},
        {"head_branch": "v1.0.0\n"},
        {"head_sha": "0" * 40},
        {"conclusion": "failure"},
        {"conclusion": None},
        {"created_at": "2026-01-01T00:00:00Z"},
    ],
    ids=lambda edit: "-".join(f"{k}={v}"[:40] for k, v in edit.items()),
)
def test_one_wrong_api_field_is_refused(run, tmp_path, edit) -> None:
    run.answer.update(edit)
    _refused(run, tmp_path / "out", "run_identity_mismatch")


@pytest.mark.parametrize("answer", [None, [], "run"], ids=["not-found", "list", "text"])
def test_another_api_answer_is_refused(run, tmp_path, answer) -> None:
    run.answer = answer
    _refused(run, tmp_path / "out", "run_identity_mismatch")


@pytest.mark.parametrize("run_id", [str(fix.RUN_ID), True, 0], ids=["string", "bool", "zero"])
def test_a_run_id_that_is_no_positive_integer_is_refused(run, tmp_path, run_id) -> None:
    _refused(run, tmp_path / "out", "run_identity_mismatch", run_id=run_id)


def test_a_head_that_is_not_the_tagged_commit_is_refused(run, tmp_path, monkeypatch) -> None:
    root = fix.rel_inputs.ROOT
    fix.git(root, "commit", "-q", "--allow-empty", "-m", "later")
    _refused(run, tmp_path / "out", "run_identity_mismatch")


def test_evidence_from_another_run_is_refused(run, tmp_path) -> None:
    shutil.rmtree(run.artifacts)
    fix.write_artifacts(run.fx, run.artifacts, run_id=fix.RUN_ID + 1)
    _refused(run, tmp_path / "out", "run_identity_mismatch")


def test_only_the_approved_digest_passes(release_pins, run, tmp_path) -> None:
    """Two valid sets with the same run id, version, commit and `created_at`: a second attempt
    of the run. The digest the approver copied names one of them."""
    other = fix.make_release(tmp_path / "two", release_pins)
    other.make_bundle(
        "linux-x86_64", mutate=lambda stage: (stage / "again.txt").write_bytes(b"rebuilt\n")
    )
    other.refresh("primaries")
    second = fix.TagRun(other, tmp_path / "art2", run.head, run.answer)
    fix.write_artifacts(other, second.artifacts)
    approved = _sums(run)
    assert _sums(second) != approved
    _refused(second, tmp_path / "out2", "run_identity_mismatch", sums_sha256=approved)
    _check(run, tmp_path / "out", sums_sha256=approved)


def test_the_set_is_verified_and_not_only_listed(release_pins, run, tmp_path) -> None:
    """A set whose every digest and signature holds, but whose document is not the one this run
    should have made."""
    bent = run.artifacts / "release-set"
    shutil.rmtree(bent)
    payload = json.loads(fix.sealed_of(run.fx)) | {"message": "not from this run"}
    run.fx.replace("version.json", vd.canonical_document_bytes(payload))
    shutil.copytree(run.fx.dist, bent)
    _refused(run, tmp_path / "out", "candidate_document_invalid")


def test_an_existing_out_folder_is_refused(run, tmp_path) -> None:
    (tmp_path / "out").mkdir()
    with pytest.raises(ValueError, match="release_evidence_invalid"):
        _check(run, tmp_path / "out")
    assert not list((tmp_path / "out").iterdir())


def _command(tmp_path: Path, run: fix.TagRun, run_id: str) -> int:
    argv = ["check-run", "--run-id", run_id, "--version", "1.0.0"]
    argv += ["--sums-sha256", _sums(run), "--artifacts", str(run.artifacts)]
    return fix.pipeline.main([*argv, "--out", str(tmp_path / "out")])


def test_the_command_reads_the_run_with_the_token_and_prints_two_outputs(
    release_pins, run, tmp_path, monkeypatch, capfd
) -> None:
    from packaging_tools import release_net

    seen: list[str | None] = []

    def get_json(path: str, *, token: str | None = None):
        seen.append(token)
        return run.get_json(path)

    monkeypatch.setattr(release_net, "get_json", get_json)
    monkeypatch.setenv("GH_TOKEN", "read-token-sentinel")
    assert _command(tmp_path, run, str(fix.RUN_ID)) == 0
    out, err = capfd.readouterr()
    inventory = (tmp_path / "out" / "verified" / "inventory.json").read_bytes()
    assert out.splitlines() == [
        f"inventory_sha256={hashlib.sha256(inventory).hexdigest()}",
        f"signer_fingerprint={signing.fingerprint(release_pins.pem(release_pins.k1))}",
    ]
    assert seen == ["read-token-sentinel"]
    assert "read-token-sentinel" not in out + err


@pytest.mark.parametrize("run_id", [" 4242", "+4242", "4_242", "04242", "4242\n", "x"])
def test_the_command_takes_only_a_plain_run_id(run, tmp_path, run_id: str, capfd) -> None:
    assert _command(tmp_path, run, run_id) == 1
    assert capfd.readouterr().err == "release_pipeline: run_identity_mismatch\n"
