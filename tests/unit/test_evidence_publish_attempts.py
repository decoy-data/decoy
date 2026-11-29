"""publish_attempts gives every pending file its own publish and raises the first failure."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from decoy.cli.run import _evidence


def test_a_memory_error_on_the_first_attempt_still_publishes_the_second(
    tmp_path: Path, monkeypatch
) -> None:
    evidence, report = tmp_path / "e.json", tmp_path / "r.json"
    first, second = tmp_path / ".e.attempt", tmp_path / ".r.attempt"
    first.write_text("evidence", encoding="utf-8")
    second.write_text("report", encoding="utf-8")
    ctx = SimpleNamespace(_attempts=[(first, evidence), (second, report)], _manifest=None)

    def replace(_ctx, attempt: Path, final: Path) -> None:
        if final == evidence:
            raise MemoryError
        final.write_bytes(attempt.read_bytes())

    monkeypatch.setattr(_evidence, "_replace", replace)
    with pytest.raises(MemoryError):
        _evidence.publish_attempts(ctx)  # type: ignore[arg-type]
    assert report.read_text(encoding="utf-8") == "report"
    assert not evidence.exists()
    assert ctx._attempts == []
    assert not first.exists() and not second.exists()
