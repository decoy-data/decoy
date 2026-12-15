"""The `channel` fixture of the `decoy upgrade` rotation tests (see `_channel.py`)."""

from __future__ import annotations

from pathlib import Path

import pytest
from tests.conftest import ReleasePins
from tests.unit.distribution._channel import TARGET, Channel

from decoy.cli import upgrade as upgrade_mod
from decoy.distribution import targets


@pytest.fixture
def channel(release_pins: ReleasePins, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Channel:
    home = tmp_path / "decoy_home"
    home.mkdir()
    monkeypatch.setenv("DECOY_HOME", str(home))
    monkeypatch.setenv("DECOY_BIN_DIR", str(tmp_path / "bin"))
    ch = Channel(release_pins, tmp_path, home)
    monkeypatch.setattr(upgrade_mod, "_managed_home", lambda: home)
    monkeypatch.setattr(upgrade_mod, "_fetch", ch.fetch)
    monkeypatch.setattr(targets, "detect_target", lambda: TARGET)
    monkeypatch.setattr(upgrade_mod, "__version__", "0.0.1")
    return ch
