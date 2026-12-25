"""AT-K1 and AT-K2: the `sign-set` command, which is the one step of the tag run that holds the
key. No stream and no uploaded file holds a key form, the command opens no connection, and no
child process gets the key."""

from __future__ import annotations

import datetime as dt
import os
import shutil
import socket
import subprocess
from pathlib import Path

import pytest
from packaging_tools import release_evidence, sign_release
from tests.unit.release._rel_loader import load_rel
from tests.unit.release._sign_fixture import Run, build_run, private_pem
from tests.unit.release.test_sign_set import _inject, _secrets


class Signing:
    def __init__(self, run: Run, tmp_path: Path) -> None:
        self.run = run
        self.inputs = tmp_path / "sign-inputs"
        self.stages, self.wheels = tmp_path / "stages", tmp_path / "wheels"
        for number, tar in enumerate(run.tars):
            (self.stages / f"stage-{number}").mkdir(parents=True)
            shutil.copy(tar, self.stages / f"stage-{number}" / tar.name)
        self.wheels.mkdir()
        shutil.copy(run.wheels[0], self.wheels)
        release_evidence.write_sign_inputs(
            self.inputs,
            run_id=4242,
            version=run.version,
            created_at=dt.datetime.now(dt.timezone.utc).replace(microsecond=0),
            live=None,
        )

    def argv(self) -> list[str]:
        return [
            "sign-set",
            "--stages",
            str(self.stages),
            "--wheels",
            str(self.wheels),
            "--inputs",
            str(self.inputs),
            "--out",
            str(self.run.out),
        ]

    def command(self) -> int:
        return load_rel("release_pipeline").main(self.argv())

    def uploaded(self) -> str:
        """Every file of the two upload folders, as text."""
        return "".join(
            path.read_bytes().decode("latin-1")
            for root in (self.run.out, self.inputs)
            for path in root.rglob("*")
            if path.is_file()
        )


@pytest.fixture
def signing(tmp_path, release_pins, monkeypatch) -> Signing:
    monkeypatch.setenv("GITHUB_REF_NAME", "v1.0.0")
    monkeypatch.setenv("GITHUB_RUN_ID", "4242")
    return Signing(build_run(tmp_path, release_pins, monkeypatch), tmp_path)


@pytest.mark.parametrize(
    "after", ["none", "loader", "bundle", "document", "sidecar", "candidate_sig"]
)
def test_no_key_in_the_outputs_of_the_command(
    signing: Signing, monkeypatch: pytest.MonkeyPatch, capfd, after: str
) -> None:
    if after == "loader":
        text = private_pem(signing.run.pins.k1)

        def loader():
            raise RuntimeError(text)

        monkeypatch.setattr(sign_release, "load_private_key", loader)
    else:
        _inject(after, monkeypatch)
    capfd.readouterr()
    code = signing.command()
    seen = capfd.readouterr()
    assert code == (0 if after == "none" else 1), seen.err
    if after == "none":
        assert (signing.run.out / "candidate.json.sig").is_file()
    else:
        assert seen.err.startswith("release_pipeline: ")
    haystack = seen.out + seen.err + signing.uploaded()
    assert not [s for s in _secrets(signing.run) if s in haystack]


def test_the_key_step_opens_no_connection_and_its_children_hold_no_key(
    signing: Signing, monkeypatch: pytest.MonkeyPatch, capfd
) -> None:
    opened: list[object] = []

    def no_socket(*args: object, **kwargs: object):
        opened.append(args)
        raise AssertionError("the key step opened a connection")

    monkeypatch.setattr(socket, "socket", no_socket)
    monkeypatch.setattr(socket, "create_connection", no_socket)
    environments: list[dict[str, str] | None] = []
    real = subprocess.run

    def spy(*args, **kwargs):
        environments.append(kwargs.get("env"))
        return real(*args, **kwargs)

    monkeypatch.setattr(subprocess, "run", spy)
    assert os.environ.get("DECOY_RELEASE_KEY_PEM")
    assert signing.command() == 0, capfd.readouterr().err
    assert opened == []
    assert environments
    for env in environments:
        assert env is not None, "an inherited environment holds the key"
        assert not [k for k in env if k.startswith("DECOY_RELEASE_KEY")]


@pytest.mark.parametrize(
    ("cell", "code"),
    [
        ("a missing stage", "candidate_set_incomplete"),
        ("a missing wheel", "version_chain_mismatch"),
    ],
)
def test_a_missing_input_is_refused_before_the_key(
    signing: Signing, capfd, cell: str, code: str
) -> None:
    if cell == "a missing stage":
        shutil.rmtree(signing.stages / "stage-0")
    else:
        shutil.rmtree(signing.wheels)
    assert signing.command() == 1
    assert capfd.readouterr().err.splitlines()[-1] == f"release_pipeline: {code}"
    assert signing.run.key_calls == []


@pytest.mark.parametrize(
    ("name", "value", "code"),
    [
        ("GITHUB_RUN_ID", "4243", "release_ref_refused"),
        ("GITHUB_RUN_ID", "", "release_ref_refused"),
        ("GITHUB_REF_NAME", "v1.0.0rc1", "release_ref_refused"),
        ("GITHUB_REF_NAME", "", "version_chain_mismatch"),
    ],
)
def test_sign_inputs_of_another_run_or_tag_are_refused_before_the_key(
    signing: Signing, monkeypatch, capfd, name: str, value: str, code: str
) -> None:
    monkeypatch.setenv(name, value)
    assert signing.command() == 1
    assert capfd.readouterr().err.splitlines()[-1] == f"release_pipeline: {code}"
    assert signing.run.key_calls == []
