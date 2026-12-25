"""AT-P1 and AT-P2: `release_pipeline.py preflight` over a temporary git repository.

The command reads the run facts from the `GITHUB_*` variables and the checkout through the one
`_run_tool` git boundary, whose working directory is `_rel_inputs.ROOT`.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from packaging_tools.verified_install import StepFailed
from tests.unit.release._rel_loader import load_rel

from decoy.distribution import release_identity, release_key

REPO = release_identity.CLI_REPO


def _git(repo: Path, *args: str) -> str:
    env = {
        "PATH": os.environ["PATH"],
        "HOME": str(repo),
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_AUTHOR_NAME": "t",
        "GIT_AUTHOR_EMAIL": "t@example.invalid",
        "GIT_COMMITTER_NAME": "t",
        "GIT_COMMITTER_EMAIL": "t@example.invalid",
    }
    done = subprocess.run(
        ["git", *args], cwd=repo, env=env, check=True, capture_output=True, text=True
    )
    return done.stdout.strip()


def _commit(repo: Path, message: str) -> str:
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "--allow-empty", "-m", message)
    return _git(repo, "rev-parse", "HEAD")


def _write_version(repo: Path, version: str) -> None:
    (repo / "pyproject.toml").write_text(f'[project]\nversion = "{version}"\n', encoding="utf-8")
    source = repo / "src" / "decoy"
    source.mkdir(parents=True, exist_ok=True)
    (source / "_version.py").write_text(f'__version__ = "{version}"\n', encoding="utf-8")


def _repo(path: Path, version: str) -> tuple[Path, str]:
    path.mkdir()
    _git(path, "init", "-q", "-b", "main")
    _write_version(path, version)
    return path, _commit(path, "base")


class _Run:
    def __init__(self, monkeypatch: pytest.MonkeyPatch, capfd, repo: Path, tmp: Path) -> None:
        self.monkeypatch, self.capfd, self.repo = monkeypatch, capfd, repo
        self.pipeline = load_rel("release_pipeline")
        monkeypatch.setattr(load_rel("_rel_inputs"), "ROOT", repo)
        pem = (
            Ed25519PrivateKey.generate()
            .public_key()
            .public_bytes(
                serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
            )
        )
        self.pin = tmp / "pin.pem"
        self.pin.write_bytes(pem)
        monkeypatch.setattr(release_key, "_KEY_FILE", self.pin)

    def at(self, tag: str, commit: str, *, main: str | None = None, **env: str) -> tuple[int, str]:
        """Check out `commit`, tag it, put `origin/main` at `main` and run the command."""
        _git(self.repo, "tag", "-f", tag, commit)
        _git(self.repo, "update-ref", "refs/remotes/origin/main", main or commit)
        _git(self.repo, "checkout", "-q", "--detach", commit)
        return self.run(tag, commit, **env)

    def run(self, tag: str, commit: str, **env: str) -> tuple[int, str]:
        values = {
            "GITHUB_REPOSITORY": REPO,
            "GITHUB_EVENT_NAME": "push",
            "GITHUB_REF": f"refs/tags/{tag}",
            "GITHUB_REF_NAME": tag,
            "GITHUB_SHA": commit,
        } | env
        for name, value in values.items():
            self.monkeypatch.setenv(name, value)
        self.capfd.readouterr()
        code = self.pipeline.main(["preflight"])
        return code, self.capfd.readouterr().err


@pytest.fixture
def released(monkeypatch, capfd, tmp_path):
    repo, base = _repo(tmp_path / "repo", "1.0.0")
    return _Run(monkeypatch, capfd, repo, tmp_path), base


def _refused(result: tuple[int, str], code: str) -> None:
    status, err = result
    assert (status, err.splitlines()[-1:]) == (1, [f"release_pipeline: {code}"])


def _merged_history(repo: Path, base: str) -> tuple[str, str]:
    """`main` = base, then a merge of a two-commit side branch. Returns (merge, side tip)."""
    _git(repo, "checkout", "-q", "-b", "side", base)
    _commit(repo, "side one")
    side = _commit(repo, "side two")
    _git(repo, "checkout", "-q", "main")
    _commit(repo, "main one")
    _git(repo, "merge", "-q", "--no-ff", "-m", "merge side", "side")
    return _git(repo, "rev-parse", "HEAD"), side


def test_a_first_parent_commit_passes(released) -> None:
    run, base = released
    merge, _side = _merged_history(run.repo, base)
    assert run.at("v1.0.0", base, main=merge) == (0, "")
    assert run.at("v1.0.0", merge) == (0, "")


def test_a_commit_reachable_only_through_a_second_parent_is_off_main(released) -> None:
    run, base = released
    merge, side = _merged_history(run.repo, base)
    _refused(run.at("v1.0.0", side, main=merge), "release_off_main")


def test_a_side_branch_is_off_main(released) -> None:
    run, base = released
    _git(run.repo, "checkout", "-q", "-b", "other", base)
    other = _commit(run.repo, "never merged")
    _refused(run.at("v1.0.0", other, main=base), "release_off_main")


@pytest.mark.parametrize(
    "env",
    [
        {"GITHUB_REPOSITORY": "someone-" + REPO},
        {"GITHUB_REPOSITORY": REPO.upper()},
        {"GITHUB_REPOSITORY": REPO + "\n"},
        {"GITHUB_REPOSITORY": ""},
        {"GITHUB_EVENT_NAME": "pull_request"},
        {"GITHUB_EVENT_NAME": "workflow_dispatch"},
        {"GITHUB_REF": "refs/heads/v1.0.0"},
        {"GITHUB_REF": "refs/tags/v1.0.0\n"},
        {"GITHUB_SHA": "0" * 40},
    ],
    ids=[
        "fork",
        "changed-case",
        "trailing-newline",
        "no-repo",
        "pull-request",
        "dispatch",
        "branch-ref",
        "ref-newline",
        "wrong-sha",
    ],
)
def test_a_wrong_run_fact_is_refused(released, env: dict[str, str]) -> None:
    run, base = released
    _refused(run.at("v1.0.0", base, **env), "release_ref_refused")


def test_a_moved_tag_is_refused(released) -> None:
    run, base = released
    later = _commit(run.repo, "later")
    assert run.at("v1.0.0", base, main=later) == (0, "")
    _git(run.repo, "tag", "-f", "v1.0.0", later)
    _refused(run.run("v1.0.0", base), "release_ref_refused")


def test_an_annotated_tag_is_peeled(released) -> None:
    run, base = released
    assert run.at("v1.0.0", base) == (0, "")
    _git(run.repo, "tag", "-f", "-a", "-m", "release", "v1.0.0", base)
    assert run.run("v1.0.0", base) == (0, "")


def test_a_head_that_is_not_the_tagged_commit_is_refused(released) -> None:
    run, base = released
    later = _commit(run.repo, "later")
    assert run.at("v1.0.0", later) == (0, "")
    _git(run.repo, "checkout", "-q", "--detach", base)
    _refused(run.run("v1.0.0", later), "release_ref_refused")


@pytest.mark.parametrize("tag", ["1.0.0", "v1.0", "v01.0.0", "v1.0.0-rc1", "v1.0.0\n"])
def test_a_name_outside_the_tag_grammar_is_refused(released, tag: str) -> None:
    run, base = released
    assert run.at("v1.0.0", base) == (0, "")
    _refused(run.run(tag, base), "version_chain_mismatch")


def test_a_tag_over_another_tree_version_is_refused(monkeypatch, capfd, tmp_path) -> None:
    repo, base = _repo(tmp_path / "repo", "0.1.0")
    run = _Run(monkeypatch, capfd, repo, tmp_path)
    _refused(run.at("v1.0.0", base), "version_chain_mismatch")


def test_a_release_candidate_tag_over_its_own_tree_passes(monkeypatch, capfd, tmp_path) -> None:
    repo, base = _repo(tmp_path / "repo", "1.0.0rc1")
    run = _Run(monkeypatch, capfd, repo, tmp_path)
    assert run.at("v1.0.0rc1", base) == (0, "")


def test_a_placeholder_pin_is_refused(released) -> None:
    run, base = released
    run.pin.write_text(release_key.PLACEHOLDER_MARKER + "\n", encoding="utf-8")
    _refused(run.at("v1.0.0", base), "preflight_placeholder_key")


def test_a_decoy_of_another_checkout_is_refused(released, monkeypatch) -> None:
    """The pin is read through the imported `decoy`, so that must be this checkout's."""
    from packaging_tools import candidate

    run, base = released
    monkeypatch.setattr(candidate, "own_package", lambda expected_root=None: False)
    _refused(run.at("v1.0.0", base), "candidate_rotation_mismatch")


def test_the_new_git_shapes_are_exact(released) -> None:
    """Only the three forms, only for a release tag, and only in the checkout."""
    run, base = released
    assert run.at("v1.0.0", base) == (0, "")
    inputs = load_rel("_rel_inputs")
    pin_path = "src/decoy/distribution/release_key.pub.pem"
    accepted = [
        ["rev-parse", "--verify", "refs/tags/v1.0.0^{commit}"],
        ["rev-list", "--first-parent", "refs/remotes/origin/main"],
        ["show", f"refs/tags/v1.0.0rc1:{pin_path}"],
    ]
    git = shutil.which("git")
    assert git
    for tail in accepted:
        assert inputs._git_read(tail), tail
        with pytest.raises(StepFailed) as caught:
            inputs._run_tool([git, *tail], cwd=run.repo.parent)
        assert caught.value.args == ("release_tool_refused",), tail
    refused = [
        ["rev-parse", "--verify", "refs/tags/main^{commit}"],
        ["rev-parse", "--verify", "refs/tags/v1.0.0"],
        ["rev-list", "refs/remotes/origin/main"],
        ["rev-list", "--first-parent", "refs/heads/main"],
        ["show", "refs/tags/v1.0.0:pyproject.toml"],
        ["show", f"refs/tags/v1.0.0\n:{pin_path}"],
        ["show", f"refs/heads/main:{pin_path}"],
    ]
    for tail in refused:
        assert not inputs._git_read(tail), tail
