"""Where one post-scan report is written, with the lookup that names it afterwards."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from decoy import operands

__all__ = ["ReportDestination"]


@dataclass(frozen=True)
class ReportDestination:
    """Where one post-scan report is written, and the lookup that names it afterwards.

    `path` is private to the writer: a failed or findings run never shows it. `location` is the
    typed lookup of the same file (`operands.PublicLocation`), chosen where the destination is
    chosen, so no later step guesses a role from a path. A destination counts as published only
    after its write returned; holding one is not evidence that the file exists.
    """

    path: Path
    location: operands.PublicLocation

    def at(self, path: Path) -> ReportDestination:
        """The same report written at another physical path (a staged member, an attempt file)."""
        return ReportDestination(path, self.location)
