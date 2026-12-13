"""The build smoke writes only under its --work directory.

It builds decoy-cli wheels that pin its own ephemeral key. That must never reach the checkout's
shipped pin pair, and the caller's --wheels directory is only read. A failed first bundle build
is the case that used to leave both behind.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest
from packaging_tools import smoke_install as smoke

PIN_NAMES = ("release_key.pub.pem", "release_key.allowed_signers")


def test_a_failed_first_bundle_build_leaves_the_checkout_and_the_callers_wheels_alone(
    tmp_path, monkeypatch
):
    pins = [smoke.REPO_ROOT / "src" / "decoy" / "distribution" / name for name in PIN_NAMES]
    pins_before = [path.read_bytes() for path in pins]
    wheels = tmp_path / "caller_wheels"
    wheels.mkdir()
    (wheels / "decoy_cli-0.1.0-py3-none-any.whl").write_bytes(b"the caller's cli wheel")
    (wheels / "decoy_engine-1.0-py3-none-any.whl").write_bytes(b"an engine wheel")
    wheels_before = {path.name: path.read_bytes() for path in wheels.iterdir()}

    real_run = subprocess.run
    pins_at_build: list[list[bytes]] = []

    def fake_run(argv, *args, **kwargs):
        if argv[0] == "uv":  # the wheel build: record the checkout pins, write a stand-in wheel
            pins_at_build.append([path.read_bytes() for path in pins])
            out = Path(argv[argv.index("-o") + 1])
            (out / "decoy_cli-0.1.0-py3-none-any.whl").write_bytes(b"a smoke wheel")
            return subprocess.CompletedProcess(argv, 0)
        if "packaging_tools.build_bundle" in argv:
            raise subprocess.CalledProcessError(1, argv)
        return real_run(argv, *args, **kwargs)

    monkeypatch.setattr(smoke.subprocess, "run", fake_run)
    with pytest.raises(subprocess.CalledProcessError):
        smoke.main(
            [
                "--python",
                str(tmp_path / "py"),
                "--wheels",
                str(wheels),
                "--work",
                str(tmp_path / "w"),
            ]
        )

    assert pins_at_build == [pins_before]  # never edited, even while the wheel is built
    assert [path.read_bytes() for path in pins] == pins_before
    assert {path.name: path.read_bytes() for path in wheels.iterdir()} == wheels_before
