"""The CLI-side work and run facts the delivery sink takes, injected so `cli/io` stays below
`cli/run`."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from decoy.cli.io._layout_errors import LayoutWarning
    from decoy.cli.io._side_lock import SideFile


@dataclass(frozen=True)
class DeliveryHooks:
    """What the sink calls, and what it records about the run.
    Every hook is value-free by construction: it raises a typed refusal or warns with a fixed
    code, and never carries a path or a value.
    """

    write_attempts: Callable[[Callable[[str], Path]], None]  # evidence and `--integrity-out`
    publish_attempts: Callable[[], None]  # attempt files become the live files
    discard_attempts: Callable[[], None]
    show_warning: Callable[[LayoutWarning], None]
    side_files: tuple[SideFile, ...] = ()  # the vault and evidence files other runs may share
    integrity_out: Path | None = None  # an explicit `--integrity-out`
    pipeline_sha256: str | None = None  # the pipeline file's digest, for the publication record


def quiet_hooks(show_warning: Callable[[LayoutWarning], None]) -> DeliveryHooks:
    """Hooks for a caller with no evidence or report of its own: only the warning goes out."""
    return DeliveryHooks(_nothing_for, _nothing, _nothing, show_warning)


def _nothing() -> None:
    return None


def _nothing_for(_staged: Callable[[str], Path]) -> None:
    return None
