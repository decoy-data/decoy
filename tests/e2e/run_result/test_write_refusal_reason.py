"""A writer's refusal that reaches the run unwrapped has its registered reason too."""

from __future__ import annotations

from pathlib import Path

import pytest

from decoy._atomic import AtomicWriteError
from decoy.cli.io import _layout
from tests.e2e.delivery_sink._support import document, project, run


@pytest.mark.parametrize(
    ("code", "reason"),
    [
        ("atomic_write_failed", ("decoy", "atomic_write_failed")),
        ("atomic_sync_failed", ("decoy", "unexpected_error")),
    ],
)
def test_a_claim_that_cannot_be_written(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, code: str, reason: tuple[str, str]
) -> None:
    _, yml = project(tmp_path, tables=1)

    def refuse(*args: object, **kwargs: object) -> bool:
        raise AtomicWriteError(code, "made-up failure")

    monkeypatch.setattr(_layout, "write_atomic", refuse)

    result = run(yml)

    assert result.exit_code == 3, result.output
    found = document(result)["failure"]["reason"]
    assert (found["namespace"], found["code"]) == reason
