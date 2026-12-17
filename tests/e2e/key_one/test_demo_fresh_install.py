"""KEY-ONE C3: `decoy demo` runs on a fresh install with no seed and no warning.

AT-C1 (the no-warning and no-seed halves) and AT-C1b (a rerun in one folder is byte-identical).
The demo keeps its key in `demo.secret` in the demo folder and prints no key.
"""

from __future__ import annotations

import warnings
from pathlib import Path

import pytest
import yaml
from typer.testing import CliRunner

from decoy.__main__ import app
from tests.keyed_secret import TEST_MASK_SECRET_ENV

runner = CliRunner()


@pytest.fixture
def fresh_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    monkeypatch.delenv("DECOY_MASK_SECRET", raising=False)
    monkeypatch.delenv(TEST_MASK_SECRET_ENV, raising=False)
    monkeypatch.delenv("DECOY_PROJECT", raising=False)
    monkeypatch.chdir(tmp_path)
    return home


def _leaked(out_dir: Path, key: str) -> list[str]:
    """Every regular file under the folder holding `key`, except the owner-only key file itself."""
    exempt = out_dir / "demo.secret"
    scanned = [p for p in out_dir.rglob("*") if p.is_file() and p != exempt]
    assert scanned
    return [str(p.relative_to(out_dir)) for p in scanned if key.encode() in p.read_bytes()]


def test_leak_scan_exempts_only_the_top_level_key_file(tmp_path: Path) -> None:
    """A copy of the key file anywhere else, such as `archive/demo.secret`, is a leak."""
    (tmp_path / "demo.secret").write_text("k1", encoding="utf-8")
    (tmp_path / "other.csv").write_text("x", encoding="utf-8")
    assert _leaked(tmp_path, "k1") == []
    (tmp_path / "archive").mkdir()
    (tmp_path / "archive" / "demo.secret").write_text("k1", encoding="utf-8")
    assert _leaked(tmp_path, "k1") == ["archive/demo.secret"]


def test_demo_runs_on_a_fresh_install(
    tmp_path: Path, fresh_home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """AT-C1: exit 0, no warning, no `seed` in the written pipeline, the key shown nowhere."""
    keys: list[str] = []
    real = __import__("secrets").token_hex

    def capture(n: int) -> str:
        key = real(n)
        if n == 32:
            keys.append(key)
        return key

    monkeypatch.setattr("decoy.cli.demo.secrets.token_hex", capture)
    out_dir = tmp_path / "demo"
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        result = runner.invoke(app, ["demo", "--dir", str(out_dir)])

    assert result.exit_code == 0, result.output
    assert [str(w.message) for w in caught] == []
    assert result.stderr == "" or "warning" not in result.stderr.lower(), result.stderr
    assert "without a seed" not in result.output
    assert (out_dir / "customers_masked.csv").exists()

    config = yaml.safe_load((out_dir / "pipeline.yaml").read_text(encoding="utf-8"))
    assert "seed" not in (config.get("global_settings") or {})
    assert config["global_settings"]["mask_secret_ref"].startswith("file:")

    assert len(keys) == 1
    assert _leaked(out_dir, keys[0]) == []
    assert keys[0] not in result.output
    assert keys[0] not in result.stderr


def test_demo_repeats_with_the_same_secret(tmp_path: Path, fresh_home: Path) -> None:
    """AT-C1b: a second run in the same folder reuses its secret and writes the same bytes."""
    out_dir = tmp_path / "demo"
    first = runner.invoke(app, ["demo", "--dir", str(out_dir)])
    assert first.exit_code == 0, first.output
    before = (out_dir / "customers_masked.csv").read_bytes()
    again = runner.invoke(app, ["demo", "--dir", str(out_dir)])
    assert again.exit_code == 0, again.output
    assert (out_dir / "customers_masked.csv").read_bytes() == before
