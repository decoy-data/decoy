from __future__ import annotations

from pathlib import Path

import pytest

from tests.e2e.output_contract._project import decoy, pipeline


@pytest.fixture
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("DECOY_HOME", str(tmp_path / "home"))
    monkeypatch.delenv("DECOY_DEBUG", raising=False)
    assert decoy("project", "new", ".").exit_code == 0
    pipeline(tmp_path, "p", {"strategy": "redact"})
    return tmp_path
