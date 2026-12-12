"""AT-SB1: `sign_set` makes the SBOM itself, through the one subprocess boundary.

The `sbom.sh` here is a stub in the temp checkout that records its argv and environment.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest
from packaging_tools import candidate
from packaging_tools.verified_install import StepFailed
from tests.conftest import ReleasePins
from tests.unit.release._set_fixture import sbom_document
from tests.unit.release._sign_fixture import Run, build_run, rel_inputs


@pytest.fixture
def run(tmp_path: Path, release_pins: ReleasePins, monkeypatch: pytest.MonkeyPatch) -> Run:
    return build_run(tmp_path, release_pins, monkeypatch)


def test_the_two_calls_and_their_environment(run: Run, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DECOY_SEED_SECRET", "seeded-secret")
    out = run.sign()
    bash, script = shutil.which("bash"), str(run.root / "scripts" / "release" / "sbom.sh")
    work = out.with_name("out.work")
    made = str(work / "decoy-1.0.0-sbom.cdx.json")
    (gen, gen_env), (val, val_env) = run.sbom_calls()
    assert gen == [str(run.root / "requirements-certified.txt"), made]
    assert val == ["--validate", made]
    uv_dir = str(Path(shutil.which("uv") or "").parent)
    for env in (gen_env, val_env):
        assert env["PATH"] == f"{uv_dir}:/usr/bin:/bin"
        assert env["LC_ALL"] == env["LANG"] == "C.UTF-8"
        assert "DECOY_SEED_SECRET" not in env
        assert (
            Path(env["HOME"]).resolve()
            == Path((run.ctl / "call.0.cwd").read_text().strip()).resolve()
        )
    assert bash and script


def test_the_set_holds_the_sbom_with_its_sidecars(run: Run) -> None:
    out = run.sign()
    name = "decoy-1.0.0-sbom.cdx.json"
    assert (out / name).read_bytes() == run.expected().sbom
    listing = candidate.parse_sums((out / "SHA256SUMS").read_text())
    assert {name, name + ".sig", name + ".sshsig", name + ".sha256"} <= set(listing)


@pytest.mark.parametrize(
    ("flag", "code"),
    [
        ("gen_fail", "release_tool_failed"),
        ("no_output", "candidate_sbom_invalid"),
        ("validate_fail", "candidate_sbom_invalid"),
    ],
)
def test_a_failing_tool_stops_before_the_key(run: Run, flag: str, code: str) -> None:
    (run.ctl / flag).write_text("")
    run.refused(code)
    assert run.key_calls == []


def test_the_root_component_must_be_the_tag_version(run: Run) -> None:
    (run.ctl / "sbom.json").write_text(json.dumps(sbom_document("0.1.0")))
    run.refused("candidate_sbom_invalid")
    assert run.key_calls == []


def test_no_uv_is_a_tool_failure_before_the_key(run: Run, monkeypatch: pytest.MonkeyPatch) -> None:
    real = shutil.which
    monkeypatch.setattr(
        shutil, "which", lambda name, *a, **k: None if name == "uv" else real(name, *a, **k)
    )
    run.refused("release_tool_failed")
    assert run.key_calls == [] and run.sbom_calls() == []


def test_other_shapes_are_refused(run: Run, tmp_path: Path) -> None:
    bash, script = shutil.which("bash"), str(rel_inputs.sbom_script())
    other = tmp_path / "other.sh"
    other.write_text("exit 0\n")
    elsewhere = tmp_path / "elsewhere" / "sbom.sh"
    elsewhere.parent.mkdir()
    elsewhere.write_text("exit 0\n")
    cwd = tmp_path
    refused = [
        ([bash, str(other), "a", "b"], cwd),
        ([bash, str(elsewhere), "a", "b"], cwd),
        ([bash, script, "--validate"], cwd),
        ([bash, script, "a", "b"], None),
        ([bash, script, "--validate", "a"], None),
    ]
    git = shutil.which("git")
    refused += [
        ([git, "rev-parse", "HEAD"], run.root),
        ([git, "status", "--porcelain"], run.root),
        ([git, "rev-parse", "--verify", "HEAD"], tmp_path),
        ([git, "rev-parse", "--verify", "HEAD"], None),
        ([git, "status", "--porcelain", "--untracked-files=all", "--ignored"], run.root),
        ([git, "status", "--porcelain", "--ignored", "--", "x"], run.root),
        ([git, "status", "--porcelain", "--untracked-files=all", "--ignored", "--", "x"], tmp_path),
        (
            [git, "status", "--porcelain", "--untracked-files=all", "--ignored", "--", "-x"],
            run.root,
        ),
    ]
    for argv, where in refused:
        with pytest.raises(StepFailed) as err:
            rel_inputs._run_tool(argv, cwd=where)
        assert err.value.code == "release_tool_refused"
    # The two accepted shapes run the stub and nothing else.
    assert rel_inputs._run_tool([bash, script, "a", "b"], cwd=cwd).returncode == 0


def test_a_git_read_never_takes_the_index_lock(run: Run, monkeypatch: pytest.MonkeyPatch) -> None:
    envs = []
    real = rel_inputs.subprocess.run

    def spy(argv, **kw):
        envs.append(kw["env"])
        return real(argv, **kw)

    monkeypatch.setattr(rel_inputs.subprocess, "run", spy)
    run.refused("candidate_set_incomplete", stage_tars=run.tars[:2])
    reads = [e for e in envs if "GIT_OPTIONAL_LOCKS" in e]
    assert len(reads) == 2 and all(e["GIT_OPTIONAL_LOCKS"] == "0" for e in reads)
