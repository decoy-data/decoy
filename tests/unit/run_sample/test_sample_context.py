"""The sample's seams in `_context` and `_sample` (SAMPLE SC2: AT-C3b, AT-C4b)."""

from __future__ import annotations

import contextlib
from pathlib import Path
from types import SimpleNamespace

import pytest

from decoy.cli.io import mint_invocation_id
from decoy.cli.run import _sample
from decoy.cli.run._context import LibraryChoice, library_choice, subset_request


def _project_ctx(root: Path) -> SimpleNamespace:
    (root / "decoy.yaml").write_text("kind: decoy-project/v1\n", encoding="utf-8")
    return SimpleNamespace(
        _sample_project=SimpleNamespace(root=root),
        invocation_id=mint_invocation_id(),
        _library=None,
        _sample_library=None,
        _scratch=None,
        _sample_dir=None,
        layout=None,
        no_library=False,
        rows=None,
        sample=5,
        config=root / "p.yaml",
        state=SimpleNamespace(mode=None),
    )


def test_at_c3b_the_sample_library_and_the_run_library_are_two_fields(tmp_path: Path) -> None:
    root = tmp_path / "proj"
    root.mkdir()
    ctx = _project_ctx(root)

    with contextlib.ExitStack() as scopes:
        _sample.open_scratch(ctx, scopes)  # type: ignore[arg-type]
        folder = ctx._scratch
        assert folder is not None and folder.is_dir()
        assert isinstance(library_choice(ctx), LibraryChoice)  # type: ignore[arg-type]
        assert library_choice(ctx).root is None  # a sample stores no record
        _sample.discard_scratch(ctx)  # type: ignore[arg-type]

    assert not folder.exists()
    assert ctx._scratch is None and ctx._sample_dir == folder  # the place is still known


def test_at_c4b_a_sample_without_its_request_cannot_reach_the_engine() -> None:
    sample = SimpleNamespace(sample=5, _sample_request=None, no_subset=False)
    with pytest.raises(RuntimeError):
        subset_request(sample)  # type: ignore[arg-type]
    request = object()
    assert (
        subset_request(SimpleNamespace(sample=5, _sample_request=request, no_subset=False))
        is request
    )  # type: ignore[arg-type]


@pytest.mark.parametrize(("no_subset", "expected"), [(False, "config"), (True, "skip")])
def test_a_run_keeps_its_own_request(no_subset: bool, expected: str) -> None:
    run = SimpleNamespace(sample=None, _sample_request=None, no_subset=no_subset)
    assert subset_request(run) == expected  # type: ignore[arg-type]
