"""Drift guard for the release-smoke CI workflow file (OSS.1 commit 3).

The workflow file at `.github/workflows/release-smoke.yml` is the
launch-day DX gate the README §8 R2 risk depends on. If a future
contributor silently empties the file, drops the Python matrix, or
removes one of the canonical smoke cells, this test trips before the
gate goes quiet.

This is a SHAPE check, not an execution test. The real verification
is the workflow itself running in CI; this only catches "did someone
delete the gate?" between releases.

The second half covers the canonical smoke (`smoke_install.py
--from-dist`, REL-GATE 5.4) against a fake signed candidate set: random
tarball bytes signed with a throwaway key, the real installers with
that key in place of the placeholder, and a signed version document.
The fake bundle cannot install, so the green path stubs the steps after
the key checks; a real run is AT-S6 evidence, not a unit test.
"""

from __future__ import annotations

import base64
import json
import re
import shutil
import subprocess
import tempfile
from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from packaging_tools import candidate as cand
from packaging_tools import smoke_candidate
from packaging_tools import smoke_install as smoke
from packaging_tools.sign_release import pinned_forms

from decoy.distribution import version_document as vd
from decoy.distribution.release_key import PLACEHOLDER_MARKER
from decoy.distribution.targets import SUPPORTED_TARGETS, detect_target

# The OpenSSH-form placeholder in install.sh (PINNED_SSH_PUBKEY), injected beside the PEM one.
SSH_PLACEHOLDER_MARKER = "__DECOY_RELEASE_SSH_PUBLIC_KEY__"

WORKFLOW = (
    Path(__file__).resolve().parent.parent.parent / ".github" / "workflows" / "release-smoke.yml"
)


def test_release_smoke_workflow_file_exists() -> None:
    assert WORKFLOW.exists(), (
        f"{WORKFLOW.name} was deleted; the OSS-CLI launch gate is gone. "
        "Recreate the file or call out the removal in a sprint spec."
    )


def test_release_smoke_workflow_pins_python_3_12() -> None:
    """The CLI floor is Python 3.12 (decided 2026-12-13), so the matrix is 3.12 only.
    Adding a version requires a deliberate edit to this test."""
    data = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
    job = data["jobs"]["fresh-install"]
    python_versions = set(job["strategy"]["matrix"]["python"])
    assert python_versions == {"3.12"}, (
        f"release-smoke Python matrix drifted from {{3.12}}: "
        f"now {python_versions}. If this is intentional, update both "
        f"the matrix and this assertion in the same commit."
    )


def test_release_smoke_workflow_runs_canonical_smoke_cells() -> None:
    """The three canonical CLI cells (`decoy --version`, `decoy demo
    --json`, the `decoy run` cell against the bundled minimal template)
    must all appear in the workflow's step list. The check is on the
    `run:` text of each step; spelling matters."""
    data = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
    steps = data["jobs"]["fresh-install"]["steps"]
    run_bodies = "\n".join(s.get("run", "") for s in steps)
    assert "decoy --version" in run_bodies, "smoke cell 1 (--version) missing"
    assert "decoy demo --json" in run_bodies, "smoke cell 2 (demo --json) missing"
    assert "decoy run" in run_bodies, "smoke cell 3 (decoy run) missing"
    assert "decoy show template minimal" in run_bodies, (
        "the run cell must source its pipeline from the bundled minimal "
        "template, not from examples/ (which is repo-only, not in the wheel). "
        "S3b redesign: `templates show` folded into `show <kind> <name>`."
    )


def test_release_smoke_workflow_does_not_publish() -> None:
    """OSS.1 is a smoke gate, not a publish pipeline. Any real publish
    action here is a scope violation; publishing belongs to OSS.7.

    The check scans the EXECUTABLE step entries (both ``run:`` shell
    bodies AND ``uses:`` action invocations). Mentioning PyPI in a
    comment that explains the eventual transition is fine; running
    ``twine upload`` (run body) or invoking ``pypa/gh-action-pypi-publish``
    (uses entry) is not.

    Follow-up (2026-06-02, FC-2/OSS.1):
    pre-fix this test only scanned ``run:`` bodies; a step that uses
    the trusted-publish action via ``uses:`` (no ``run:`` body) would
    have slipped past. Now both surfaces gate.
    """
    data = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
    job = data["jobs"]["fresh-install"]
    run_bodies = "\n".join(s.get("run", "") for s in job["steps"]).lower()
    uses_entries = [(s.get("uses", "") or "").lower() for s in job["steps"]]
    assert "twine upload" not in run_bodies, "OSS.1 must not publish; twine upload belongs to OSS.7"
    assert "upload-pypi" not in run_bodies, (
        "OSS.1 must not publish; the trusted-publish action belongs to OSS.7"
    )
    # The well-known PyPA trusted-publish action + any author/fork of
    # it. Pattern check on the `uses:` field, since trusted-publish
    # actions never have a `run:` body.
    publish_action_substrings = ("pypi-publish", "pypa/gh-action-pypi", "twine")
    for uses in uses_entries:
        for substring in publish_action_substrings:
            assert substring not in uses, (
                f"OSS.1 must not publish; step uses {uses!r} matches "
                f"publish-action pattern {substring!r} (belongs to OSS.7)"
            )


# --- canonical smoke: candidate mode (REL-GATE 5.4) ------------------------------------------

ROOT = Path(__file__).resolve().parents[2]
HOST = detect_target()
VERSION = "1.0.0"
needs_host = pytest.mark.skipif(HOST is None, reason="this host maps to no supported target")
needs_installer = pytest.mark.skipif(
    HOST is None or shutil.which("openssl") is None, reason="needs a supported host with openssl"
)


def _sign(key: Ed25519PrivateKey, data: bytes) -> str:
    return base64.b64encode(key.sign(data)).decode("ascii") + "\n"


def _write_document(
    dist: Path, key: Ed25519PrivateKey, artifacts: dict, latest: str = VERSION, **document
):
    payload = vd.build_document(
        latest=latest, min_supported=VERSION, artifacts=artifacts, serial=1, **document
    )
    data = vd.canonical_document_bytes(payload)
    (dist / "version.json").write_bytes(data)
    (dist / "version.json.sig").write_text(_sign(key, data))


def _artifacts(dist: Path) -> dict:
    base = f"https://downloads.example.invalid/cli/{VERSION}"
    out = {}
    for target in SUPPORTED_TARGETS:
        name = f"decoy-{VERSION}-{target}.tar.gz"
        out[target] = {
            "url": f"{base}/{name}",
            "sha256": cand.sha256_file(dist / name),
            "sig": f"{base}/{name}.sig",
        }
    return out


def _seal(dist: Path) -> dict:
    return cand.write(
        dist, cli_version=VERSION, cli_sha="a" * 40, engine_tag="v0.27.0", engine_commit="b" * 40
    )


@pytest.fixture
def candidate_set(tmp_path, monkeypatch):
    key = Ed25519PrivateKey.generate()
    pem = (
        key.public_key()
        .public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo)
        .decode()
    )
    # The release step injects both key forms; install.sh refuses a build with only one.
    body, ssh_blob = pinned_forms(key)
    dist = tmp_path / "dist"
    dist.mkdir()
    for target in SUPPORTED_TARGETS:
        tarball = dist / f"decoy-{VERSION}-{target}.tar.gz"
        tarball.write_bytes(target.encode() * 512)
        (dist / f"{tarball.name}.sig").write_text(_sign(key, tarball.read_bytes()))
    for name in cand.INSTALLERS:
        text = (ROOT / "packaging_tools" / "install" / name).read_text(encoding="utf-8")
        text = text.replace(PLACEHOLDER_MARKER, body).replace(SSH_PLACEHOLDER_MARKER, ssh_blob)
        (dist / name).write_text(text, encoding="utf-8")
    _write_document(dist, key, _artifacts(dist))
    _seal(dist)
    pubkey = tmp_path / "release.pub.pem"
    pubkey.write_text(pem)
    temp_roots: list[Path] = []
    real_mkdtemp = tempfile.mkdtemp

    def recording_mkdtemp(*args, **kwargs):
        temp_roots.append(Path(real_mkdtemp(*args, dir=tmp_path, **kwargs)))
        return str(temp_roots[-1])

    monkeypatch.setattr(smoke.tempfile, "mkdtemp", recording_mkdtemp)
    monkeypatch.delenv("DECOY_RELEASE_PUBKEY_FILE", raising=False)
    argv = ["--from-dist", str(dist), "--candidate", str(dist / cand.CANDIDATE_NAME),
            "--pubkey", str(pubkey), "--target", HOST or "linux-x86_64"]  # fmt: skip
    return SimpleNamespace(dist=dist, key=key, pubkey=pubkey, argv=argv, temp_roots=temp_roots)


def _run(argv: list[str], capsys) -> tuple[int, dict | None, str]:
    rc = smoke.main(argv)
    out, err = capsys.readouterr()
    return rc, (json.loads(out) if out.strip() else None), err


def test_candidate_mode_requires_dist_and_native_state(candidate_set, capsys) -> None:
    without_dist = candidate_set.argv[2:]
    assert smoke.main(without_dist) == 2
    assert smoke.main(candidate_set.argv[:2]) == 2
    assert candidate_set.temp_roots == []
    assert "--from-dist" in capsys.readouterr().err
    assert smoke_candidate.native_route_ok(
        json.dumps({"native_route": {"applicable": True, "state": "native"}})
    )
    for route in ({"applicable": True, "state": "unified_slice"}, {"applicable": True}, None):
        assert not smoke_candidate.native_route_ok(json.dumps({"native_route": route}))
    assert not smoke_candidate.native_route_ok("not json")


def test_run_outputs_are_the_written_files_under_the_work_dir(tmp_path) -> None:
    # `decoy run` writes into the implicit project's run folder, not beside the pipeline.
    work = tmp_path / "native"
    written = work / "out" / "native" / "run-1" / "masked.csv"
    written.parent.mkdir(parents=True)
    written.write_text("id\n1\n")

    def payload(*paths, status="ok"):
        outputs = [{"table": "accounts", "path": str(p)} for p in paths]
        return json.dumps({"status": status, "outputs": outputs})

    assert smoke_candidate.run_outputs(payload(written), work) == [written.resolve()]
    outside = tmp_path / "masked.csv"
    outside.write_text("id\n")
    for stdout in (
        payload(),
        payload(written, status="error"),
        payload(work / "out" / "missing.csv"),
        payload(outside),
        payload(written, outside),
        json.dumps({"status": "ok", "outputs": [{"path": 3}]}),
        "not json",
    ):
        assert smoke_candidate.run_outputs(stdout, work) is None, stdout


def test_native_smoke_pipeline_uses_every_native_strategy() -> None:
    # The CLI holds no copy of the engine's native rules; the smoke fixture pins its own list.
    config = yaml.safe_load(smoke_candidate.NATIVE_PIPELINE.read_text(encoding="utf-8"))
    strategies = {c["strategy"] for c in config["tables"][0]["columns"]}
    assert strategies == {
        "passthrough",
        "redact",
        "truncate",
        "hash",
        "categorical",
        "bucket_perturb",
        "group_key",
    }


# The steps that prove the bundled extras (tests/unit/release/test_smoke_extras.py) need a real
# installed slot. Here they are no-ops, so these tests stay about the steps they name.
EXTRA_STEPS = ("models", "ner", "geo", "imports", "date_shift", "mimesis", "slot_verify")


@pytest.fixture(autouse=True)
def _extra_steps_pass(monkeypatch) -> None:
    for step in EXTRA_STEPS:
        monkeypatch.setattr(smoke_candidate._Candidate, step, lambda self: None)


def test_windows_and_foreign_targets_are_usage_errors(candidate_set, capsys) -> None:
    argv = candidate_set.argv[:-1]
    assert smoke.main([*argv, "windows-x86_64"]) == 2
    assert "gated" in capsys.readouterr().err
    other = next(t for t in SUPPORTED_TARGETS if t != HOST)
    assert smoke.main([*argv, other]) == 2
    assert smoke.main([*candidate_set.argv, "--work", "x"]) == 2
    assert candidate_set.temp_roots == []


@needs_host
def test_failed_step_still_removes_the_temp_root(candidate_set, capsys) -> None:
    tarball = candidate_set.dist / f"decoy-{VERSION}-{HOST}.tar.gz"
    tarball.write_bytes(b"changed after the candidate was sealed")
    rc, summary, err = _run(candidate_set.argv, capsys)
    assert rc == 1
    assert summary["steps"] == {"candidate": "fail", "cleanup": "pass"}
    assert "smoke_candidate_mismatch" in err
    assert len(candidate_set.temp_roots) == 1
    assert not candidate_set.temp_roots[0].exists()


@needs_host
def test_a_temp_root_left_behind_fails_the_cleanup_step(candidate_set, capsys, monkeypatch) -> None:
    # Every other step passed; the summary itself must still say red, or a recorder fed
    # only the summary would take the run.
    monkeypatch.setattr(smoke_candidate._Candidate, "install", lambda self: None)
    pem = candidate_set.pubkey.read_text()
    monkeypatch.setattr(
        smoke_candidate._Candidate,
        "_bundle_python",
        lambda self, code: pem if "release_key" in code else "0.27.0\n",
    )
    monkeypatch.setattr(smoke_candidate._Candidate, "_decoy", _fake_decoy([]))
    monkeypatch.setattr(smoke.shutil, "rmtree", lambda *args, **kwargs: None)
    rc, summary, err = _run(candidate_set.argv, capsys)
    assert (rc, summary["steps"]["cleanup"]) == (1, "fail")
    assert all(summary["steps"][step] == "pass" for step in cand.SMOKE_STEPS[:-1])
    assert "smoke_temp_root_left" in err


def test_keep_is_refused_in_candidate_mode(candidate_set, capsys) -> None:
    assert smoke.main([*candidate_set.argv, "--keep"]) == 2
    assert "--keep" in capsys.readouterr().err
    assert candidate_set.temp_roots == []


@needs_host
def test_sums_must_match_the_candidate_record_not_themselves(candidate_set, capsys) -> None:
    tarball = candidate_set.dist / f"decoy-{VERSION}-{HOST}.tar.gz"
    tarball.write_bytes(b"swapped and relisted")
    (candidate_set.dist / cand.SUMS_NAME).write_text(cand.sums_text(candidate_set.dist))
    rc, summary, err = _run(candidate_set.argv, capsys)
    assert (rc, summary["steps"]) == (1, {"candidate": "fail", "cleanup": "pass"})
    assert "smoke_candidate_mismatch" in err


@needs_installer
def test_swapped_bundle_after_candidate_compare_fails_install(
    candidate_set, capsys, monkeypatch
) -> None:
    # The smoke prints none of the installer's text, so the reason is read from the child.
    said: list[str] = []
    real_run = subprocess.run

    def keeping_run(*args, **kwargs):
        done = real_run(*args, **kwargs)
        said.append(done.stderr)
        return done

    monkeypatch.setattr(subprocess, "run", keeping_run)
    rc, summary, err = _run(candidate_set.argv, capsys)
    assert rc == 1 and summary["steps"]["install"] == "fail"
    assert "checksum MISMATCH" not in said[-1], "the unswapped fake bundle passes the checksum"
    compare = smoke_candidate._Candidate.candidate

    def compare_then_swap(self) -> None:
        compare(self)
        (self.copy / f"decoy-{VERSION}-{HOST}.tar.gz").write_bytes(b"swapped after the compare")

    monkeypatch.setattr(smoke_candidate._Candidate, "candidate", compare_then_swap)
    rc, summary, err = _run(candidate_set.argv, capsys)
    assert rc == 1
    assert summary["steps"] == {
        "candidate": "pass",
        "version_document": "pass",
        "installer_key": "pass",
        "install": "fail",
        "cleanup": "pass",
    }
    assert "checksum MISMATCH" in said[-1]
    assert "installer: exit status 1" in err and "checksum MISMATCH" not in err


@needs_host
def test_placeholder_key_or_env_override_is_refused(candidate_set, capsys, monkeypatch) -> None:
    monkeypatch.setenv("DECOY_RELEASE_PUBKEY_FILE", str(candidate_set.pubkey))
    assert smoke.main(candidate_set.argv) == 2
    assert candidate_set.temp_roots == []
    monkeypatch.delenv("DECOY_RELEASE_PUBKEY_FILE")

    for name in cand.INSTALLERS:
        installer = candidate_set.dist / name
        original = installer.read_text(encoding="utf-8")
        shipped = (ROOT / "packaging_tools" / "install" / name).read_text(encoding="utf-8")
        installer.write_text(shipped, encoding="utf-8")
        _seal(candidate_set.dist)
        rc, summary, err = _run(candidate_set.argv, capsys)
        assert (rc, summary["steps"]["installer_key"]) == (1, "fail"), name
        assert "smoke_placeholder_key" in err
        installer.write_text(original, encoding="utf-8")
    _seal(candidate_set.dist)

    other = Ed25519PrivateKey.generate().public_key()
    other_pem = other.public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
    ).decode()
    other_body = "".join(other_pem.strip().splitlines()[1:-1])
    for name in cand.INSTALLERS:
        installer = candidate_set.dist / name
        original = installer.read_text(encoding="utf-8")
        shipped = (ROOT / "packaging_tools" / "install" / name).read_text(encoding="utf-8")
        installer.write_text(shipped.replace(PLACEHOLDER_MARKER, other_body), encoding="utf-8")
        _seal(candidate_set.dist)
        rc, summary, err = _run(candidate_set.argv, capsys)
        assert (rc, summary["steps"]["installer_key"]) == (1, "fail"), name
        assert "smoke_placeholder_key" in err
        installer.write_text(original, encoding="utf-8")
    _seal(candidate_set.dist)

    monkeypatch.setattr(smoke_candidate._Candidate, "install", lambda self: None)
    monkeypatch.setattr(smoke_candidate._Candidate, "_bundle_python", lambda self, code: other_pem)
    rc, summary, err = _run(candidate_set.argv, capsys)
    assert (rc, summary["steps"]["bundle_key"]) == (1, "fail")
    assert "smoke_placeholder_key" in err


@needs_host
def test_version_document_whose_sha256_disagrees_with_the_tarball_is_refused(
    candidate_set, capsys
) -> None:
    artifacts = _artifacts(candidate_set.dist)
    artifacts[HOST]["sha256"] = "0" * 64
    _write_document(candidate_set.dist, candidate_set.key, artifacts)
    _seal(candidate_set.dist)
    rc, summary, err = _run(candidate_set.argv, capsys)
    assert (rc, summary["steps"]["version_document"]) == (1, "fail")
    assert "smoke_version_document_invalid" in err

    _write_document(
        candidate_set.dist, Ed25519PrivateKey.generate(), _artifacts(candidate_set.dist)
    )
    _seal(candidate_set.dist)
    rc, summary, _ = _run(candidate_set.argv, capsys)
    assert (rc, summary["steps"]["version_document"]) == (1, "fail")

    _write_document(candidate_set.dist, candidate_set.key, _artifacts(candidate_set.dist), "1.0.1")
    _seal(candidate_set.dist)
    rc, summary, _ = _run(candidate_set.argv, capsys)
    assert (rc, summary["steps"]["version_document"]) == (1, "fail")

    # A local-bundle install never reads the document, so the smoke is the only check that
    # real installs will not refuse it as expired or the version as yanked.
    for document in (
        {"generated": "2026-01-01T00:00:00Z", "expires": "2026-01-02T00:00:00Z"},
        {"yanked": [VERSION]},
    ):
        _write_document(
            candidate_set.dist, candidate_set.key, _artifacts(candidate_set.dist), **document
        )
        _seal(candidate_set.dist)
        rc, summary, err = _run(candidate_set.argv, capsys)
        assert (rc, summary["steps"]["version_document"]) == (1, "fail"), document
        assert "smoke_version_document_invalid" in err


@needs_host
def test_the_engine_probe_keeps_only_a_version(candidate_set, capsys, monkeypatch) -> None:
    monkeypatch.setattr(smoke_candidate._Candidate, "install", lambda self: None)
    pem = candidate_set.pubkey.read_text()
    said = "warning: token=CREDENTIAL-SENTINEL\n0.27.0\n"
    monkeypatch.setattr(
        smoke_candidate._Candidate,
        "_bundle_python",
        lambda self, code: pem if "release_key" in code else said,
    )
    rc, summary, err = _run(candidate_set.argv, capsys)
    assert (rc, summary["steps"]["bundle_key"], summary["engine_version"]) == (1, "fail", "")
    assert "smoke_engine_version" in err and "CREDENTIAL-SENTINEL" not in err


@needs_host
def test_green_summary_names_every_step_and_the_candidate(
    candidate_set, capsys, monkeypatch
) -> None:
    for step in ("install", "version", "doctor", "native", "template"):
        monkeypatch.setattr(smoke_candidate._Candidate, step, lambda self: None)
    pem = candidate_set.pubkey.read_text()
    answers = {True: pem, False: "0.27.0\n"}
    monkeypatch.setattr(
        smoke_candidate._Candidate,
        "_bundle_python",
        lambda self, code: answers["release_key" in code],
    )
    rc, summary, _ = _run(candidate_set.argv, capsys)
    record = cand.read_candidate(candidate_set.dist / cand.CANDIDATE_NAME)
    assert rc == 0
    assert summary["steps"] == dict.fromkeys(cand.SMOKE_STEPS, "pass")
    assert summary["schema"] == cand.SUMMARY_SCHEMA
    assert (summary["platform"], summary["engine_version"]) == (HOST, "0.27.0")
    assert summary["sha256sums_sha256"] == record["sha256sums_sha256"]
    assert not candidate_set.temp_roots[0].exists()


def _done(rc: int, stdout: str) -> subprocess.CompletedProcess:
    return subprocess.CompletedProcess([], rc, stdout, "")


def _fake_decoy(seen: list[dict], **bad):
    """Canned answers for the installed `decoy`; ``bad`` swaps one answer for a wrong one."""

    def fake(self, *args, cwd=None):
        seen.append(self._env())
        if args[0] == "--version":
            return _done(*bad.get("version", (0, f"decoy {VERSION}\n")))
        if args[0] == "doctor":
            return _done(*bad.get("doctor", (0, "{}")))
        if args[0] == "show":
            return _done(*bad.get("show", (0, "version: 2\n")))
        written = cwd / "out" / "run-1" / "out.csv"
        if not bad.get("no_output"):
            written.parent.mkdir(parents=True, exist_ok=True)
            written.write_text("id\n1\n")
        payload = {"status": "ok", "outputs": [{"table": "t", "path": str(written)}]}
        if "--native" in args:
            payload["native_route"] = {"applicable": True, "state": bad.get("state", "native")}
            return _done(bad.get("native_rc", 0), json.dumps(payload))
        return _done(bad.get("template_rc", 0), json.dumps(payload))

    return fake


@needs_host
def test_steps_after_install_fail_on_a_wrong_answer(candidate_set, capsys, monkeypatch) -> None:
    monkeypatch.setattr(smoke_candidate._Candidate, "install", lambda self: None)
    pem = candidate_set.pubkey.read_text()
    monkeypatch.setattr(
        smoke_candidate._Candidate,
        "_bundle_python",
        lambda self, code: pem if "release_key" in code else "0.27.0\n",
    )
    cases = [
        ({"version": (0, "decoy 1.0.1\n")}, "version", "smoke_version_mismatch"),
        ({"version": (1, f"decoy {VERSION}\n")}, "version", "smoke_version_mismatch"),
        ({"doctor": (1, "{}")}, "doctor", "smoke_doctor_failed"),
        ({"doctor": (0, "doctor: ok")}, "doctor", "smoke_doctor_failed"),
        ({"state": "unified_slice"}, "native", "smoke_native_route"),
        ({"native_rc": 1}, "native", "smoke_native_route"),
        ({"no_output": True}, "native", "smoke_native_route"),
        ({"show": (1, "")}, "template", "smoke_template_failed"),
        ({"template_rc": 1}, "template", "smoke_template_failed"),
    ]
    for bad, step, code in cases:
        monkeypatch.setattr(smoke_candidate._Candidate, "_decoy", _fake_decoy([], **bad))
        rc, summary, err = _run(candidate_set.argv, capsys)
        assert (rc, summary["steps"][step], err.split()[-1]) == (1, "fail", code), bad
        assert not candidate_set.temp_roots[-1].exists()

    seen: list[dict] = []
    monkeypatch.setattr(smoke_candidate._Candidate, "_decoy", _fake_decoy(seen))
    assert _run(candidate_set.argv, capsys)[0] == 0
    assert seen


@needs_host
def test_installed_decoy_gets_none_of_the_callers_decoy_settings(
    candidate_set, capsys, monkeypatch
) -> None:
    # A caller's library, project or telemetry endpoint would send the smoke's records
    # outside its temp root.
    for name in ("DECOY_LIBRARY", "DECOY_PROJECT", "DECOY_OTEL_ENDPOINT", "XDG_CONFIG_HOME"):
        monkeypatch.setenv(name, "/elsewhere")
    monkeypatch.setattr(smoke_candidate._Candidate, "install", lambda self: None)
    pem = candidate_set.pubkey.read_text()
    monkeypatch.setattr(
        smoke_candidate._Candidate,
        "_bundle_python",
        lambda self, code: pem if "release_key" in code else "0.27.0\n",
    )
    seen: list[dict] = []
    monkeypatch.setattr(smoke_candidate._Candidate, "_decoy", _fake_decoy(seen))
    assert _run(candidate_set.argv, capsys)[0] == 0
    root = str(candidate_set.temp_roots[-1])
    for env in seen:
        settings = {k: v for k, v in env.items() if k.startswith(("DECOY_", "XDG_"))}
        assert set(settings) == {"DECOY_HOME", "DECOY_BIN_DIR", "DECOY_NO_UPDATE_CHECK"}
        assert settings["DECOY_HOME"].startswith(root)


# --- wheel runbook drift guards ---------------------------------------------------------------

RUNBOOK = WORKFLOW.parent.parent.parent / "docs" / "release" / "fresh-install-smoke.md"
LOCK_VERSION = WORKFLOW.parent.parent.parent / "scripts" / "dev" / "lock_version.sh"
_BASH_CSV = 'test -s "out/pipeline/$(cat out/pipeline/LATEST)/output.csv"'


def _runbook_cell(language: str, text: str | None = None) -> str:
    """The fenced code block of the Linux (``bash``) or Windows (``powershell``) steps."""
    text = RUNBOOK.read_text(encoding="utf-8") if text is None else text
    blocks = [
        b for lang, b in re.findall(r"```(\w+)\n(.*?)```", text, flags=re.S) if lang == language
    ]
    assert len(blocks) == 1, f"expected one {language} block in the runbook, found {len(blocks)}"
    return blocks[0]


def _commands(cell: str) -> list[str]:
    """The executable lines of a cell: blank lines and whole-line comments are dropped."""
    return [s for s in (ln.strip() for ln in cell.splitlines()) if s and not s.startswith("#")]


def _engine_spec() -> str:
    bash = shutil.which("bash")
    assert bash is not None, "bash is required to read the engine spec from the lock source"
    out = subprocess.run(
        [bash, str(LOCK_VERSION), "--engine-spec"], capture_output=True, text=True, check=True
    )
    return out.stdout.strip()


def _first(cmds: list[str], needle: str) -> int:
    return next((i for i, c in enumerate(cmds) if needle in c), -1)


def _common_problems(cmds: list[str], spec: str, wheel_install: str) -> list[str]:
    problems: list[str] = []
    engine = [i for i, c in enumerate(cmds) if "install" in c and "git+https://" in c]
    if not engine:
        problems.append("no executable engine install line")
    for i in engine:
        quoted = re.findall(r'"(git\+https://[^"]+)"', cmds[i])
        if quoted != [spec]:
            problems.append(f"engine argument {quoted!r} differs from lock source {spec!r}")
    wheel = _first(cmds, wheel_install)
    if wheel < 0:
        problems.append("no executable wheel install line")
    elif engine and min(engine) > wheel:
        problems.append("the engine is installed after the wheel")
    return problems


def _exact(cmds: list[str], needle: str) -> int:
    return cmds.index(needle) if needle in cmds else -1


def _after_install(
    cmds: list[str], needles: tuple[str, ...], wheel: int, locate: Callable[[list[str], str], int]
) -> list[str]:
    """Each identity assertion must exist and run after the final wheel install."""
    problems: list[str] = []
    for needle in needles:
        i = locate(cmds, needle)
        if i < 0:
            problems.append(f"identity assertion missing: {needle}")
        elif i < wheel:
            problems.append(f"identity assertion runs before the final install: {needle}")
    return problems


def _bash_build_and_run_problems(cmds: list[str]) -> list[str]:
    problems: list[str] = []
    if any(c.startswith("python -m pip") for c in cmds):
        problems.append("pip runs in the base interpreter")
    if "python -m venv .build" not in cmds or not any(
        c.startswith(".build/bin/python -m build --wheel") for c in cmds
    ):
        problems.append("the wheel is not built in a build venv")
    if "../.smoke/bin/decoy run --no-native pipeline.yaml" not in cmds:
        problems.append("the run command is missing or not executable")
    run = _first(cmds, "../.smoke/bin/decoy run --no-native pipeline.yaml")
    if _BASH_CSV not in cmds:
        problems.append("the non-empty output.csv assertion (LATEST read) is missing")
    elif cmds.index(_BASH_CSV) < run:
        problems.append("the output.csv assertion runs before the run")
    return problems


def _bash_problems(text: str, spec: str) -> list[str]:
    cmds = _commands(_runbook_cell("bash", text))
    problems = _common_problems(cmds, spec, "pip install dist/*.whl")
    if not cmds or cmds[0] != "set -euo pipefail":
        problems.append("the cell does not start with set -euo pipefail")
    problems += _bash_build_and_run_problems(cmds)
    wheel = _first(cmds, "pip install dist/*.whl")
    head = 'test "$(git rev-parse HEAD)" = "$G3_SHA"'
    if not any(i > wheel for i, c in enumerate(cmds) if c == head):
        problems.append("HEAD is not compared with the G3 SHA after the final install")
    problems += _after_install(
        cmds,
        (
            'test -n "$TAG_COMMIT"',
            'test "$TAG_COMMIT" = "$ENGINE_COMMIT"',
            'test "$INSTALLED_COMMIT" = "$ENGINE_COMMIT"',
            'test "$ENGINE_INSTALLED" = "$ENGINE_VERSION"',
            'test "$CLI_INSTALLED" = "decoy $RELEASE_VERSION"',
        ),
        wheel,
        _exact,
    )
    for var in ("INSTALLED_COMMIT=", "ENGINE_INSTALLED=", "CLI_INSTALLED="):
        i = _first(cmds, var)
        if i < wheel or i < 0:
            problems.append(f"{var} is read before the final install")
    if any(c.endswith(("|| true", "|| :")) or c.startswith("echo OK") for c in cmds):
        problems.append("a step swallows its own failure")
    return problems


def _powershell_problems(text: str, spec: str) -> list[str]:
    cmds = _commands(_runbook_cell("powershell", text))
    problems = _common_problems(cmds, spec, "pip.exe install $wheel.FullName")
    if '$ErrorActionPreference = "Stop"' not in cmds:
        problems.append("cmdlet errors do not stop the cell")
    for fn in ("function Step ", "function Capture "):
        if not any(c.startswith(fn) and "$LASTEXITCODE -ne 0" in c and "throw" in c for c in cmds):
            problems.append(f"{fn.strip()} does not throw on a non-zero native exit code")
    bare = [c for c in cmds if re.match(r"\.{1,2}\\.*\.exe\b|python |git ", c)]
    if bare:
        problems.append(f"native commands run outside Step or Capture: {bare[:2]}")
    if not any(
        c.startswith("Step {") and "decoy.exe run --no-native pipeline.yaml" in c for c in cmds
    ):
        problems.append("the run command is missing, commented out or not exit-checked")
    required = (
        "$latest = (Get-Content out\\pipeline\\LATEST).Trim()",
        '$csv = "out\\pipeline\\$latest\\output.csv"',
        'if (-not (Test-Path $csv)) { throw "output.csv is missing" }',
        'if ((Get-Item $csv).Length -le 0) { throw "output.csv is empty" }',
    )
    for needle in required:
        if needle not in cmds:
            problems.append(f"output assertion missing: {needle}")
    wheel = _first(cmds, "pip.exe install $wheel.FullName")
    problems += _after_install(
        cmds,
        (
            "if ($tagCommit -ne $EngineCommit) { throw",
            "if ($installedCommit -ne $EngineCommit) { throw",
            "if ($engineInstalled -ne $EngineVersion) { throw",
            'if ($cliInstalled -ne "decoy $ReleaseVersion") { throw',
        ),
        wheel,
        _first,
    )
    if _first(cmds, "-ne $G3Sha) { throw") < 0:
        problems.append("HEAD is not compared with the G3 SHA")
    return problems


_CHECKERS = {"bash": _bash_problems, "powershell": _powershell_problems}


@pytest.mark.parametrize("language", ["bash", "powershell"])
def test_runbook_cell_passes_its_guards(language: str) -> None:
    """Install lines match the lock source, the run reads LATEST, and the cell fails on any failure."""
    text = RUNBOOK.read_text(encoding="utf-8")
    assert _CHECKERS[language](text, _engine_spec()) == []


def _mutate(text: str, old: str, new: str) -> str:
    assert text.count(old) == 1, f"mutation target not unique: {old!r}"
    return text.replace(old, new)


_ENGINE_BASH = '.smoke/bin/pip install "git+https://github.com/decoy-data/decoy-engine@v0.28.20"'
_ENGINE_PS = (
    "Step { .\\.smoke\\Scripts\\pip.exe install "
    '"git+https://github.com/decoy-data/decoy-engine@v0.28.20" }'
)
_RUN_BASH = "../.smoke/bin/decoy run --no-native pipeline.yaml"
_RUN_PS = "Step { ..\\.smoke\\Scripts\\decoy.exe run --no-native pipeline.yaml }"

_MUTATIONS = [
    ("bash", "engine install commented out", _ENGINE_BASH, "# " + _ENGINE_BASH),
    ("bash", "run commented out", _RUN_BASH, "# " + _RUN_BASH),
    ("bash", "csv assertion dropped", _BASH_CSV, "true"),
    ("bash", "csv assertion on input", _BASH_CSV, "test -s input.csv"),
    ("bash", "no strict mode", "set -euo pipefail\n", ""),
    (
        "bash",
        "base interpreter install",
        "python -m venv .build\n",
        "python -m pip install build\n",
    ),
    ("bash", "commit check dropped", 'test "$INSTALLED_COMMIT" = "$ENGINE_COMMIT"\n', ""),
    (
        "bash",
        "expected commit from ls-remote",
        'test "$INSTALLED_COMMIT" = "$ENGINE_COMMIT"',
        'test "$INSTALLED_COMMIT" = "$TAG_COMMIT"',
    ),
    ("bash", "recorded commit not compared", 'test "$TAG_COMMIT" = "$ENGINE_COMMIT"\n', ""),
    ("bash", "engine version check dropped", 'test "$ENGINE_INSTALLED" = "$ENGINE_VERSION"\n', ""),
    ("powershell", "engine install commented out", _ENGINE_PS, "# " + _ENGINE_PS),
    ("powershell", "run commented out", _RUN_PS, "# " + _RUN_PS),
    (
        "powershell",
        "asserts the input file",
        "(Get-Item $csv).Length",
        "(Get-Item input.csv).Length",
    ),
    ("powershell", "empty csv not an error", 'throw "output.csv is empty"', 'Write-Output "empty"'),
    ("powershell", "errors do not stop", '$ErrorActionPreference = "Stop"', ""),
    (
        "powershell",
        "native exit code ignored",
        "function Step { param([scriptblock]$Cmd) & $Cmd; if ($LASTEXITCODE -ne 0) { throw",
        "function Step { param([scriptblock]$Cmd) & $Cmd; if ($false) { throw",
    ),
    (
        "powershell",
        "engine commit unchecked",
        "if ($installedCommit -ne $EngineCommit) { throw",
        "if ($false) { throw",
    ),
    (
        "powershell",
        "expected commit from ls-remote",
        "if ($installedCommit -ne $EngineCommit) { throw",
        "if ($installedCommit -ne $tagCommit) { throw",
    ),
    (
        "powershell",
        "recorded commit not compared",
        "if ($tagCommit -ne $EngineCommit) { throw",
        "if ($false) { throw",
    ),
]


@pytest.mark.parametrize(
    ("language", "name", "old", "new"), _MUTATIONS, ids=[f"{m[0]}-{m[1]}" for m in _MUTATIONS]
)
def test_runbook_guards_reject_a_broken_cell(language: str, name: str, old: str, new: str) -> None:
    """Each mutation of the runbook is a real defect and must produce a problem."""
    text = _mutate(RUNBOOK.read_text(encoding="utf-8"), old, new)
    assert _CHECKERS[language](text, _engine_spec()), name


def test_runbook_engine_spec_drift_is_rejected() -> None:
    text = RUNBOOK.read_text(encoding="utf-8").replace("@v0.28.20", "@v0.0.0")
    assert _bash_problems(text, _engine_spec())
    assert _powershell_problems(text, _engine_spec())


def test_workflow_run_form_matches_runbook() -> None:
    """The runbook's run command and LATEST read are the ones the workflow runs."""
    workflow_run = "\n".join(
        s.get("run", "")
        for s in yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))["jobs"]["fresh-install"][
            "steps"
        ]
    )
    assert "decoy run --no-native pipeline.yaml" in workflow_run
    assert "out/pipeline/$(cat out/pipeline/LATEST)/output.csv" in workflow_run
