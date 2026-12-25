"""`admit`: the first job of a dispatched run takes the inputs of its mode and nothing else."""

from __future__ import annotations

import pytest
from tests.unit.release.pipeline.documents import _doc_fixture as fix

from decoy.distribution import release_identity

SUMS = "a" * 64
GOOD = {
    "publish": {"--version": "1.0.0", "--run-id": "4242", "--sums-sha256": SUMS},
    "resign": {},
    "rollback": {"--version": "1.0.0"},
}


@pytest.fixture
def checkout(tmp_path, monkeypatch) -> str:
    """main with a side branch merged into it. `v1.0.0` is on the first-parent line."""
    head = fix.make_checkout(tmp_path, monkeypatch)
    root = tmp_path / "checkout"
    fix.git(root, "checkout", "-q", "-b", "side")
    fix.git(root, "commit", "-q", "--allow-empty", "-m", "side")
    fix.git(root, "tag", "v1.0.1")
    fix.git(root, "checkout", "-q", "main")
    fix.git(root, "merge", "-q", "--no-ff", "-m", "merge", "side")
    fix.git(root, "update-ref", "refs/remotes/origin/main", "HEAD")
    monkeypatch.setenv("GITHUB_REPOSITORY", release_identity.CLI_REPO)
    monkeypatch.setenv("GITHUB_EVENT_NAME", "workflow_dispatch")
    monkeypatch.setenv("GITHUB_REF", "refs/heads/main")
    return head


def _admit(mode: str, **changes: str) -> int:
    given = GOOD[mode] | {f"--{k.replace('_', '-')}": v for k, v in changes.items()}
    # The workflow always passes the four options. An input that was not filled in is empty.
    options = {"--version": "", "--run-id": "", "--sums-sha256": ""} | given
    argv = [part for pair in options.items() for part in pair]
    return fix.pipeline.main(["admit", "--mode", mode, *argv])


@pytest.mark.parametrize("mode", sorted(GOOD))
def test_the_inputs_of_each_mode_are_admitted(checkout, capsys, mode: str) -> None:
    assert _admit(mode) == 0
    wanted = f"tag_commit={checkout}\n" if mode == "publish" else ""
    assert capsys.readouterr().out == wanted


@pytest.mark.parametrize(
    ("mode", "changes"),
    [
        ("publish", {"version": ""}),
        ("publish", {"run_id": ""}),
        ("publish", {"sums_sha256": ""}),
        ("publish", {"run_id": "0"}),
        ("publish", {"run_id": "4242\n"}),
        ("publish", {"sums_sha256": "A" * 64}),
        ("publish", {"sums_sha256": SUMS + "\n"}),
        ("resign", {"version": "1.0.0"}),
        ("resign", {"run_id": "4242"}),
        ("rollback", {"version": ""}),
        ("rollback", {"sums_sha256": SUMS}),
    ],
)
def test_a_missing_an_extra_or_a_malformed_input_is_refused(
    checkout, capsys, mode: str, changes: dict
) -> None:
    assert _admit(mode, **changes) == 1
    out, err = capsys.readouterr()
    assert (out, err) == ("", "release_pipeline: dispatch_input_refused\n")


@pytest.mark.parametrize("version", ["v1.0.0", "1.0", "1.0.0\n", "1.0.0/..", "1.0.0 x"])
@pytest.mark.parametrize("mode", ["publish", "rollback"])
def test_a_version_outside_the_grammar_is_refused(checkout, capsys, mode, version) -> None:
    assert _admit(mode, version=version) == 1
    assert capsys.readouterr().out == ""


def test_a_tag_that_came_in_through_a_merge_is_off_main(checkout, capsys) -> None:
    assert _admit("publish", version="1.0.1") == 1
    assert capsys.readouterr() == ("", "release_pipeline: release_off_main\n")


def test_a_version_without_a_tag_is_refused(checkout, capsys) -> None:
    assert _admit("publish", version="1.0.2") == 1
    assert capsys.readouterr().out == ""


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("GITHUB_REPOSITORY", "someone/decoy"),
        ("GITHUB_EVENT_NAME", "push"),
        ("GITHUB_REF", "refs/heads/side"),
        ("GITHUB_REF", "refs/heads/main\n"),
    ],
)
def test_another_origin_of_the_run_is_refused(checkout, monkeypatch, capsys, name, value) -> None:
    monkeypatch.setenv(name, value)
    assert _admit("resign") == 1
    assert capsys.readouterr().err == "release_pipeline: release_ref_refused\n"
