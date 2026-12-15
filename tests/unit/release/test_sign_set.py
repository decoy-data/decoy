"""AT-S3, AT-VC1 (link 7 and order), AT-H2, AT-K1: the one signing pass `_rel_signset.sign_set`.

Every cell starts from a valid run and changes one thing. A cell that must refuse before the key
asserts zero `release_key()` calls. The signatures are checked with `cryptography` and `ssh-keygen`
called here, not through the project's own verifier.
"""

from __future__ import annotations

import base64
import inspect
import json
import shutil
import subprocess
import tempfile
from dataclasses import replace
from pathlib import Path

import pytest
from cryptography.hazmat.primitives import serialization
from packaging_tools import build_bundle, candidate, make_version_document, sign_release
from packaging_tools.release_expectations import PriorChannel, document_policy
from packaging_tools.verified_install import StepFailed
from tests.conftest import ReleasePins, public_pem
from tests.unit.release._set_fixture import read_tar, sbom_document, target_dependency
from tests.unit.release._sign_fixture import Run, build_run, git, private_pem, signset
from tests.unit.release._stage_fixture import LIBOTHER, LIBWIDGET, WIDGET_WHEEL, write_dist_info

from decoy.distribution import key_rotation, release_identity
from decoy.distribution import version_document as vd

V = "1.0.0"
NO_CANDIDATE = (
    candidate.CANDIDATE_NAME,
    candidate.CANDIDATE_NAME + ".sig",
    candidate.CANDIDATE_NAME + ".sshsig",
    candidate.SUMS_NAME,
)


@pytest.fixture
def run(tmp_path: Path, release_pins: ReleasePins, monkeypatch: pytest.MonkeyPatch) -> Run:
    return build_run(tmp_path, release_pins, monkeypatch)


def _names(path: Path) -> set[str]:
    return {p.name for p in path.iterdir()} if path.exists() else set()


def _clean_refusal(run: Run, code: str, **over) -> None:
    """A refusal before the key: one code, no `release_key()` call, no archive or signature."""
    run.refused(code, **over)
    assert run.key_calls == []
    assert not [n for n in _names(run.out) if n.endswith((".tar.gz", ".sig", ".sshsig"))]


def test_sign_set_end_to_end(run: Run) -> None:
    out = run.sign()
    assert out == run.out.resolve()
    want = candidate.expected_release_set(V, candidate.release_targets())
    assert _names(out) == set(want)
    assert "install.ps1" not in _names(out)  # the template directory holds one
    pub = run.pins.k1.public_key()
    for name in sorted(_names(out)):
        if name.endswith(".sig"):  # (a) the raw signatures, verified here
            pub.verify(base64.b64decode((out / name).read_text()), (out / name[:-4]).read_bytes())
    for name in sorted(n for n in _names(out) if n.endswith(".sshsig")):
        signers = run.work / "allowed"
        blob = sign_release.pinned_forms(run.pins.k1)[1]
        signers.write_text(f"decoy-release ssh-ed25519 {blob}\n")
        with (out / name[:-7]).open("rb") as fin:
            cmd = ["ssh-keygen", "-Y", "verify", "-f", str(signers), "-I", "decoy-release"]
            cmd += ["-n", "decoy-release", "-s", str(out / name)]
            assert subprocess.run(cmd, stdin=fin, capture_output=True).returncode == 0
    for target in run.manifests:
        members = {m.name.split("/", 1)[1] for m, _ in read_tar(out / f"decoy-{V}-{target}.tar.gz")}
        assert "manifest.json.sig" in members
    expected = run.expected()
    document = json.loads((out / "version.json").read_bytes())
    for target, entry in document["artifacts"].items():  # (b)
        name = f"decoy-{V}-{target}.tar.gz"
        assert entry["url"] == release_identity.artifact_url(
            V, name, release_identity.ARTIFACT_BASE
        )
    base = release_identity.ARTIFACT_BASE  # (c)
    again = make_version_document.release_document_bytes(out, expected=expected, artifact_base=base)
    assert (out / "version.json").read_bytes() == again
    assert candidate.verify_release_set(out, expected=expected) == frozenset(want)  # (f)
    assert run.key_calls == [1]
    assert not _names(run.work.parent / "out.work")


def test_verifier_refusal_leaves_no_candidate(run: Run, monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(*_a, **_k):
        raise ValueError("candidate_bundle_identity")

    monkeypatch.setattr(candidate, "verify_release_set", refuse)
    run.refused("candidate_bundle_identity")
    assert not set(NO_CANDIDATE) & _names(run.out)


def test_candidate_identity_is_checked_after_the_write(
    run: Run, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = candidate.write

    def other(dist, **kw):
        return real(dist, **{**kw, "engine_commit": "c" * 40})

    monkeypatch.setattr(candidate, "write", other)
    run.refused("release_identity_mismatch")
    assert not set(NO_CANDIDATE) & _names(run.out)


@pytest.mark.parametrize("cell", ["two", "windows", "missing"])
def test_the_stage_set_must_be_the_release_targets(run: Run, cell: str) -> None:
    tars = list(run.tars)
    if cell == "two":
        tars.append(run.make_stage("linux-x86_64"))
    elif cell == "windows":
        tars[2] = run.make_stage("windows-x86_64")
    else:
        tars = tars[:2]
    _clean_refusal(run, "candidate_set_incomplete", stage_tars=tars)


def test_pins_are_checked_before_the_key(run: Run) -> None:
    other = private_pem(run.pins.k2)
    main = run.pins.main_file.read_bytes() + other.encode()
    _clean_refusal(
        run,
        "candidate_bundle_key",
        stage_tars=[run.make_stage("linux-x86_64", main_pin=main), *run.tars[1:3]],
    )
    backup = public_pem(run.pins.k3).encode()
    tars = [run.make_stage("linux-x86_64", backup_pin=backup), *run.tars[1:3]]
    _clean_refusal(run, "candidate_rotation_mismatch", stage_tars=tars)


def test_document_preflight_before_the_key(
    run: Run, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    floor = tmp_path / "inputs.toml"
    floor.write_text('min_supported = "1.0.0"\n')
    monkeypatch.setattr(make_version_document, "_RELEASE_INPUTS", floor)
    _clean_refusal(run, "candidate_document_invalid", tag="v1.0.0rc1")  # below the floor
    yanks = PriorChannel(1, (V,), "")
    _clean_refusal(run, "candidate_document_invalid", prior=yanks)
    stale = run.run_created.replace(year=run.run_created.year - 1)
    _clean_refusal(run, "candidate_document_invalid", run_created=stale)
    # Only the final document is over the writer limit: the size is checked before any signing.
    policy = PriorChannel(1, (), "")
    size = len(vd.canonical_document_bytes(make_version_document.release_metadata(
        V, document_policy(run.run_created, policy), artifact_base=release_identity.ARTIFACT_BASE)))  # fmt: skip
    fits = PriorChannel(1, (), "x" * (vd.MAX_DOCUMENT_BYTES - size))
    over = PriorChannel(1, (), "x" * (vd.MAX_DOCUMENT_BYTES - size + 1))
    _clean_refusal(run, "candidate_document_invalid", prior=over)
    # The same inputs one byte under the limit pass.
    run.sign(prior=fits)


@pytest.mark.parametrize("field", ["cli_sha", "engine_tag", "engine_commit"])
def test_a_wrong_ids_is_refused_at_step_one(run: Run, field: str) -> None:
    value = {"cli_sha": "d" * 40, "engine_tag": "v9.9.9", "engine_commit": "d" * 40}[field]
    ids = replace(run.ids, **{field: value})
    run.refused("release_identity_mismatch", ids=ids)
    assert run.key_calls == [] and not run.out.exists()


def test_the_chain_is_checked_before_the_bundle_rules(run: Run, capsys) -> None:
    # Tag 1.0.1 over a 1.0.0 tree and stages: the chain names link 2. The strict stage check runs
    # after it, so it cannot answer first with `candidate_bundle_identity`.
    _clean_refusal(run, "version_chain_mismatch", tag="v1.0.1")
    assert capsys.readouterr().err == "version chain: link 2\n"
    assert _names(run.out) == set()


def test_an_empty_wheel_list_is_link_four(run: Run, capsys) -> None:
    _clean_refusal(run, "version_chain_mismatch", wheels=[])
    assert capsys.readouterr().err == "version chain: link 4\n"
    assert "tree" not in inspect.signature(signset.sign_set).parameters


def test_link_seven_is_checked_after_signing(
    run: Run, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    real = candidate.write
    monkeypatch.setattr(
        candidate, "write", lambda d, **kw: real(d, **{**kw, "cli_version": "0.1.0"})
    )
    run.refused("version_chain_mismatch")
    assert capsys.readouterr().err == "version chain: link 7\n"
    assert not set(NO_CANDIDATE) & _names(run.out)


def test_a_pretty_printed_bundle_info_is_refused_before_the_key(run: Run) -> None:
    def pretty(stage: Path) -> None:
        info = stage / "BUNDLE_INFO.json"
        info.write_text(json.dumps(json.loads(info.read_bytes()), indent=2) + "\n")

    tars = [run.make_stage("linux-x86_64", mutate=pretty), *run.tars[1:3]]
    _clean_refusal(run, "candidate_bundle_identity", stage_tars=tars)
    assert build_bundle.bundle_info_bytes(V, "linux-x86_64") != b""


def test_an_uncommitted_change_is_refused(run: Run) -> None:
    for name in ("requirements-certified.txt", "pyproject.toml"):
        path = run.root / name
        before = path.read_bytes()
        path.write_bytes(before + b"\n# edited\n")
        run.refused("release_identity_mismatch")
        assert run.key_calls == [] and run.sbom_calls() == []
        path.write_bytes(before)
    (run.root / "untracked.txt").write_text("not tracked")
    run.sign()  # an untracked file does not refuse
    assert git(run.root, "status", "--porcelain", "--untracked-files=no") == ""


def test_origin_exception_removed(run: Run, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(release_identity, "ARTIFACT_HOST_EXCEPTION", None)
    run.refused("release_identity_mismatch")
    assert run.key_calls == [] and not run.out.exists()


def _secrets(run: Run) -> list[str]:
    key = run.pins.k1
    openssh = key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.OpenSSH,
        serialization.NoEncryption(),
    ).decode()
    seed = key.private_bytes_raw()
    body = lambda text: [ln for ln in text.splitlines() if ln and "-----" not in ln]  # noqa: E731
    return [*body(private_pem(key)), *body(openssh), seed.hex(), base64.b64encode(seed).decode()]


def _boom(*_a, **_k):
    raise RuntimeError("ssh-keygen failed")


def _inject(after: str, monkeypatch: pytest.MonkeyPatch) -> None:
    """A failure right after the named key-using step."""
    if after == "bundle":
        real = build_bundle.finish_bundle
        monkeypatch.setattr(
            build_bundle, "finish_bundle", lambda *a, **k: (real(*a, **k), _boom())[0]
        )
    elif after == "document":
        monkeypatch.setattr(make_version_document, "release_document_bytes", _boom)
    elif after == "sidecar":
        monkeypatch.setattr(sign_release, "sshsig_file", _boom)
    elif after == "candidate_sig":
        real_sshsig = sign_release.sshsig_file

        def only_candidate(path, out, key):
            if Path(path).name == candidate.CANDIDATE_NAME:
                _boom()
            real_sshsig(path, out, key)

        monkeypatch.setattr(sign_release, "sshsig_file", only_candidate)


def _output_text(run: Run, seen) -> str:
    """Every captured stream and every file the pass left behind, as text."""
    text = seen.out + seen.err
    for path in [*run.out.rglob("*"), *run.work.parent.glob("out.work/**/*")]:
        if path.is_file():
            text += path.read_bytes().decode("latin-1")
    return text


@pytest.mark.parametrize("after", ["none", "bundle", "document", "sidecar", "candidate_sig"])
def test_no_key_in_outputs(
    run: Run, monkeypatch: pytest.MonkeyPatch, capfd, tmp_path: Path, after: str
) -> None:
    # `ssh-keygen` temp directories go to a directory only this test uses. The shared one is also
    # used by tests in other workers, so a leftover check there would race with them.
    private_tmp = tmp_path / "private-tmp"
    private_tmp.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(private_tmp))
    _inject(after, monkeypatch)
    if after == "none":
        run.sign()
    else:
        with pytest.raises(StepFailed) as err:
            run.sign()
        assert str(err.value) == err.value.code
    haystack = _output_text(run, capfd.readouterr())
    assert not [s for s in _secrets(run) if s in haystack]
    assert not list(private_tmp.glob("decoy-sshsig-*"))


def test_the_work_directory_is_private_while_stages_are_checked(
    run: Run, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: list[int] = []
    real = candidate.check_pin_files

    def spy(root: Path, pins) -> None:
        seen.append(root.parent.stat().st_mode & 0o777)
        real(root, pins)

    monkeypatch.setattr(candidate, "check_pin_files", spy)
    run.sign()
    assert seen and set(seen) == {0o700}


def test_an_existing_work_directory_is_refused(run: Run) -> None:
    run.out.with_name("out.work").mkdir()
    run.refused("dest_not_fresh")
    assert run.key_calls == []


def test_an_interrupt_during_teardown_removes_the_candidate(
    run: Run, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = shutil.rmtree

    def interrupt(path, *a, **k):
        if str(path).endswith("out.work"):
            raise KeyboardInterrupt
        real(path, *a, **k)

    monkeypatch.setattr(shutil, "rmtree", interrupt)
    with pytest.raises(KeyboardInterrupt):
        run.sign()
    assert not set(NO_CANDIDATE) & _names(run.out)


def test_a_rotation_statement_must_be_committed(run: Run, monkeypatch: pytest.MonkeyPatch) -> None:
    statement = run.root / "key_rotation.json"
    monkeypatch.setattr(key_rotation, "_STATEMENT_FILE", statement)
    statement.write_text("{}")  # untracked: the signed set would embed a file the commit lacks
    run.refused("release_identity_mismatch")
    assert run.key_calls == [] and run.sbom_calls() == [] and not run.out.exists()
    git(run.root, "add", "key_rotation.json")
    git(run.root, "commit", "-q", "-m", "statement")
    ids = replace(run.ids, cli_sha=git(run.root, "rev-parse", "HEAD"))
    # Committed, so step one passes. The stub statement is not a valid one, so the document preflight refuses it.
    run.refused("candidate_document_invalid", ids=ids)
    assert run.key_calls == []
    (run.root / ".gitignore").write_text("other\n")  # unrelated untracked files stay allowed
    (run.root / "build.log").write_text("x")
    git(run.root, "add", ".gitignore")
    git(run.root, "commit", "-q", "-m", "ignore")
    ids = replace(run.ids, cli_sha=git(run.root, "rev-parse", "HEAD"))
    shutil.rmtree(run.out, ignore_errors=True)
    run.refused("candidate_document_invalid", ids=ids)


def test_an_untyped_error_text_never_becomes_the_public_code(
    run: Run, monkeypatch: pytest.MonkeyPatch
) -> None:
    def leak(*_a, **_k):
        raise ValueError("secret-value-from-a-file")

    monkeypatch.setattr(candidate, "verify_release_set", leak)
    with pytest.raises(StepFailed) as err:
        run.sign()
    assert err.value.code == "release_tool_failed" and str(err.value) == "release_tool_failed"
    assert err.value.__cause__ is None and err.value.__suppress_context__


def _widget_stages(
    run: Run, monkeypatch: pytest.MonkeyPatch, components, *, notice: bool
) -> list[Path]:
    """Three new stages that each install the platform wheel ``widget``, under fixture review data."""
    from packaging_tools import stage_licences as sl
    from tests.unit.release._stage_fixture import widget_licences, widget_wheel

    wheel_dir = run.work / "widget-pool"
    wheel_dir.mkdir()
    sha = widget_wheel(wheel_dir)
    monkeypatch.setattr(sl, "LICENCES_TOML", widget_licences(run.work, sha, components))

    def install(target: str):
        def mutate(stage: Path) -> None:
            site = stage / "python/lib/python3.12/site-packages"
            write_dist_info(site, "widget", "1.0")
            if notice:
                (site / "widget-1.0.dist-info" / "NOTICE").write_text("widget notice\n")
            document = sbom_document(run.version, (target_dependency(target), ("widget", "1.0")))
            sbom = json.dumps(document).encode("utf-8")
            (stage / build_bundle.SBOM_NAME).write_bytes(sbom)
            run.sboms[target] = sbom

        return mutate

    return [
        run.make_stage(t, mutate=install(t), pool_wheels=(wheel_dir / WIDGET_WHEEL,))
        for t in ("linux-x86_64", "linux-aarch64", "macos-arm64")
    ]


def test_a_cleared_platform_wheel_row_is_signed_by_the_set(
    run: Run, monkeypatch: pytest.MonkeyPatch
) -> None:
    run.sign(stage_tars=_widget_stages(run, monkeypatch, [LIBWIDGET], notice=True))


@pytest.mark.parametrize(
    ("components", "notice"),
    [([LIBWIDGET], False), ([LIBWIDGET, LIBOTHER], True), (None, True)],
    ids=["notice-missing", "missing-tuple", "no-row"],
)
def test_an_uncleared_platform_wheel_is_refused_before_the_key(
    run: Run, monkeypatch: pytest.MonkeyPatch, components, notice: bool
) -> None:
    tars = _widget_stages(run, monkeypatch, components, notice=notice)
    _clean_refusal(run, "bundle_legal_file_missing", stage_tars=tars)
