"""KEY-ONE C1: `decoy demo` runs on a fresh install with a key the user never sees.

The demo has no mask secret to start from. With `DECOY_MASK_SECRET` unset it makes a random
key in memory for the run, says so in one line, and writes the key nowhere. With the variable
set it uses that secret, so two runs give the same file.
"""

from __future__ import annotations

import base64
import secrets
from pathlib import Path

import pytest
import yaml
from typer.testing import CliRunner

from decoy.__main__ import app

runner = CliRunner()

ENV = "DECOY_MASK_SECRET"


@pytest.fixture
def fresh_install(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.delenv(ENV, raising=False)
    return tmp_path


def _demo(out_dir: Path, *extra: str):
    return runner.invoke(app, ["demo", "--out-dir", str(out_dir), *extra])


def test_demo_runs_on_a_fresh_install(fresh_install: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """AT-C1 (key half): exit 0, one notice line, the pipeline names the variable, no key leaks."""
    real = secrets.token_bytes
    drawn: list[bytes] = []

    def spy(n: int) -> bytes:
        value = real(n)
        drawn.append(value)
        return value

    monkeypatch.setattr(secrets, "token_bytes", spy)
    out_dir = fresh_install / "demo"
    result = _demo(out_dir)

    assert result.exit_code == 0, result.output
    assert (out_dir / "customers_masked.csv").exists()
    notice = [line for line in result.output.splitlines() if "one-time key" in line]
    assert len(notice) == 1, result.output
    assert f"export {ENV}=" in notice[0], notice[0]

    pipeline = yaml.safe_load((out_dir / "pipeline.yaml").read_text(encoding="utf-8"))
    assert pipeline["global_settings"]["mask_secret_ref"] == f"env:{ENV}"

    keys = [k for k in drawn if len(k) == 32]
    assert keys, "the demo drew no 32-byte key"
    for key in keys:
        forms = (key, key.hex().encode(), base64.b64encode(key), base64.urlsafe_b64encode(key))
        for path in out_dir.rglob("*"):
            if path.is_file():
                data = path.read_bytes()
                assert not any(form in data for form in forms), path
        text = result.output.encode()
        assert not any(form in text for form in forms)


def test_demo_repeats_with_a_set_secret(
    fresh_install: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """AT-C1b: the same secret gives the same masked file, and no one-time-key notice."""
    monkeypatch.setenv(ENV, secrets.token_hex(32))
    first = _demo(fresh_install / "a")
    second = _demo(fresh_install / "b")
    assert first.exit_code == 0 and second.exit_code == 0, first.output + second.output
    assert "one-time key" not in first.output
    one = (fresh_install / "a" / "customers_masked.csv").read_bytes()
    two = (fresh_install / "b" / "customers_masked.csv").read_bytes()
    assert one == two
