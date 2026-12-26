from __future__ import annotations

import os
from pathlib import Path

import pytest
from scripts.qa.prodsim import _watch, run
from tests.unit.qa.prodsim._stub import SOURCE_VALUE, SYSTEMCTL, SYSTEMD_RUN, script


@pytest.fixture
def node(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """This host accepted as the test node, with one tiny tier. Returns the scratch folder.

    The real counter runs, and then tells the stub that it saw its temp file, so that no test
    depends on how often a loaded host takes a sample."""
    count = _watch.PeakFiles.__call__

    def count_and_tell(self: _watch.PeakFiles) -> None:
        count(self)
        if self.peak:
            (self.folder.parent / "seen").touch()

    monkeypatch.setattr(_watch.PeakFiles, "__call__", count_and_tell)
    mark = tmp_path / "cgroup.controllers"
    mark.write_text("memory")
    tier = tmp_path / "tier"
    tier.mkdir()
    (tier / "patients.csv").write_text(f"FIRST\n{SOURCE_VALUE}\n")
    monkeypatch.setattr(run, "CGROUP_V2", mark)
    script(tmp_path / "bin/systemd-run", SYSTEMD_RUN.format(root=tmp_path))
    script(tmp_path / "bin/systemctl", SYSTEMCTL.format(root=tmp_path))
    monkeypatch.setenv("PATH", f"{tmp_path / 'bin'}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setattr(run.socket, "gethostname", lambda: run.NODE)
    monkeypatch.setattr(run, "build_tier", lambda name, corpus: tier)
    return tmp_path
