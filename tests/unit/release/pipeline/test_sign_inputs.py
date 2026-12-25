"""AT-PR1: `sign-inputs`, the command the tag run uses to record what it will sign from.

It reads the run's creation time and the live document, and writes a directory that
`load_sign_inputs` accepts. No request leaves the process and every key is a throwaway.
"""

from __future__ import annotations

import datetime as dt
from pathlib import Path
from typing import Any

import pytest
from packaging_tools import release_evidence, release_net
from packaging_tools.verified_install import StepFailed
from tests.unit.release._rel_loader import load_rel
from tests.unit.release._set_fixture import rotate
from tests.unit.release._sign_fixture import git
from tests.unit.release.pipeline._channel_fixture import (
    URL,
    FakeGet,
    document,
    pin_rotation_prior,
    site,
)

from decoy.distribution import release_identity

PIN = "src/decoy/distribution/release_key.pub.pem"
CREATED = "2026-12-25T10:11:12Z"
RUN_PATH = f"/repos/{release_identity.CLI_REPO}/actions/runs/4242"


class Command:
    def __init__(self, monkeypatch, capfd, tmp_path: Path) -> None:
        self.monkeypatch, self.capfd, self.out = monkeypatch, capfd, tmp_path / "sign-inputs"
        self.asked: list[tuple[str, str | None]] = []
        self.answer: Any = {"id": 4242, "created_at": CREATED}
        monkeypatch.setenv("GITHUB_RUN_ID", "4242")
        monkeypatch.setenv("GH_TOKEN", "t0ken")

    def run(self, tag: str, live: FakeGet) -> tuple[int, str]:
        def get_json(path: str, *, token: str | None = None) -> object:
            self.asked.append((path, token))
            return self.answer

        self.monkeypatch.setattr(release_net, "get_json", get_json)
        self.monkeypatch.setattr(release_net, "get", live)
        self.monkeypatch.setenv("GITHUB_REF_NAME", tag)
        pipeline = load_rel("release_pipeline")
        self.capfd.readouterr()
        code = pipeline.main(["sign-inputs", "--out", str(self.out)])
        seen = self.capfd.readouterr()
        assert "t0ken" not in seen.out + seen.err
        return code, seen.err


@pytest.fixture
def command(monkeypatch, capfd, tmp_path) -> Command:
    return Command(monkeypatch, capfd, tmp_path)


def _refused(command: Command, result: tuple[int, str], code: str) -> None:
    assert result[0] == 1, result
    assert result[1].splitlines()[-1] == f"release_pipeline: {code}"
    assert not command.out.exists()


def test_a_good_live_document_is_written_with_the_run_time(release_pins, command) -> None:
    data = document(serial=7)
    assert command.run("v1.0.1", site(data, release_pins.k1)) == (0, "")
    loaded = release_evidence.load_sign_inputs(command.out)
    assert (loaded.run_id, loaded.version, loaded.first_release) == (4242, "1.0.1", False)
    assert loaded.created_at == dt.datetime(2026, 12, 25, 10, 11, 12, tzinfo=dt.timezone.utc)
    assert loaded.live is not None and loaded.live.document == data
    assert command.asked == [(RUN_PATH, "t0ken")]


def test_an_unreadable_live_document_writes_nothing(release_pins, command) -> None:
    result = command.run("v1.0.1", site(document(), release_pins.k3))
    _refused(command, result, "channel_unreadable")


def test_a_404_is_the_first_release_for_its_own_version(release_pins, command) -> None:
    assert command.run("v1.0.0", FakeGet({URL: None})) == (0, "")
    loaded = release_evidence.load_sign_inputs(command.out)
    assert loaded.first_release and loaded.version == "1.0.0"


def test_a_404_for_a_later_version_is_refused(release_pins, command) -> None:
    _refused(command, command.run("v1.0.1", FakeGet({URL: None})), "channel_unreadable")


def test_an_output_folder_that_exists_is_refused(release_pins, command) -> None:
    command.out.mkdir()
    code, err = command.run("v1.0.1", site(document(), release_pins.k1))
    assert (code, err.splitlines()) == (1, ["release_pipeline: release_evidence_invalid"])
    assert list(command.out.iterdir()) == []


@pytest.mark.parametrize(
    ("env", "value", "code"),
    [
        ("GITHUB_RUN_ID", "", "release_ref_refused"),
        ("GITHUB_RUN_ID", "4242/../1", "release_ref_refused"),
        ("GH_TOKEN", "", "release_fetch_failed"),
    ],
)
def test_a_wrong_run_fact_is_refused(release_pins, command, monkeypatch, env, value, code) -> None:
    monkeypatch.setenv(env, value)
    pipeline = load_rel("release_pipeline")  # the real `get_json`: it refuses before any request
    monkeypatch.setattr(release_net, "get", site(document(), release_pins.k1))
    monkeypatch.setenv("GITHUB_REF_NAME", "v1.0.1")
    assert pipeline.main(["sign-inputs", "--out", str(command.out)]) == 1
    assert command.capfd.readouterr().err.splitlines() == [f"release_pipeline: {code}"]
    assert not command.out.exists()


@pytest.mark.parametrize(
    "answer",
    [None, [], {"id": 4242}, {"created_at": 5}, {"created_at": "yesterday"}],
    ids=["404", "list", "absent", "number", "words"],
)
def test_a_run_without_a_creation_time_is_refused(release_pins, command, answer) -> None:
    command.answer = answer
    result = command.run("v1.0.1", site(document(), release_pins.k1))
    _refused(command, result, "release_tool_failed")


def _rotated(release_pins, tmp_path, monkeypatch, *, pinned: bool) -> tuple[FakeGet, str]:
    """A live document that names 1.0.0 and is signed by the old key, and a checkout whose tag
    `v1.0.0` holds that key, byte for byte with its final newline."""
    old = release_pins.pem(release_pins.k1)
    repo = tmp_path / "checkout"
    (repo / PIN).parent.mkdir(parents=True)
    (repo / PIN).write_bytes(old.encode("ascii"))
    git(repo, "init", "-q", "-b", "main")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "release")
    git(repo, "tag", "v1.0.0")
    monkeypatch.setattr(load_rel("_rel_inputs"), "ROOT", repo)
    data = document(latest="1.0.0", serial=50)
    rotate(release_pins, tmp_path, release_pins.k2, monkeypatch)
    pin_rotation_prior(monkeypatch, tmp_path, data if pinned else data + b" ")
    return site(data, release_pins.k1), old


def test_the_first_publish_after_a_rotation_reads_the_old_pin_at_its_tag(
    release_pins, command, monkeypatch, tmp_path
) -> None:
    live, old = _rotated(release_pins, tmp_path, monkeypatch, pinned=True)
    assert command.run("v1.0.1", live) == (0, "")
    assert (command.out / "prior" / "signer.pub.pem").read_bytes() == old.encode("ascii")


def test_an_old_key_document_without_the_pinned_digest_is_refused(
    release_pins, command, monkeypatch, tmp_path
) -> None:
    live, _ = _rotated(release_pins, tmp_path, monkeypatch, pinned=False)
    _refused(command, command.run("v1.0.1", live), "channel_unreadable")


def test_the_pin_reader_returns_the_bytes_of_the_tag(tmp_path, monkeypatch) -> None:
    repo = tmp_path / "checkout"
    (repo / PIN).parent.mkdir(parents=True)
    raw = b"first line\r\nsecond line\n\n"
    (repo / PIN).write_bytes(raw)
    git(repo, "init", "-q", "-b", "main")
    git(repo, "-c", "core.autocrlf=false", "add", "-A")
    git(repo, "commit", "-q", "-m", "pin")
    git(repo, "tag", "v1.0.0")
    rel_inputs = load_rel("_rel_inputs")
    monkeypatch.setattr(rel_inputs, "ROOT", repo)
    assert rel_inputs.tag_pin("1.0.0").encode("ascii") == raw
    with pytest.raises(StepFailed) as caught:
        rel_inputs.tag_pin("9.9.9")
    assert caught.value.code == "release_tool_failed"
