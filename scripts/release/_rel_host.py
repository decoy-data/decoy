"""The release host contract of the publish steps (build host only).

A host holds the files of one release per version, first as a draft. `put_new` only creates, and
`seal` makes the release public and final. `refuse_conflict` is the one refusal for a host that
holds something else than the approved files.
"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import NoReturn, Protocol

import _rel_inputs  # noqa: F401  (puts the repo root on sys.path)
from packaging_tools.verified_install import StepFailed


class HostAdapter(Protocol):
    def list(self, version: str) -> dict[str, str]:
        """Name to SHA-256 of every file of the release, a draft included. An empty map means the
        host confirmed that there is no file. A failed lookup raises."""
        ...

    def put_new(self, version: str, name: str, path: Path) -> None:
        """Add one file. Refuse when the name exists or the release is sealed."""
        ...

    def read_origin(self, version: str, name: str) -> bytes:
        """The bytes the host serves for one file."""
        ...

    def seal(self, version: str) -> None:
        """Publish the release. It happens once, and nothing changes after it."""
        ...

    def sealed(self, version: str) -> bool: ...


def refuse_conflict() -> NoReturn:
    raise StepFailed("publish_release_conflict")


def missing_names(listed: Mapping[str, str], wanted: Mapping[str, str]) -> list[str]:
    """The names still to upload, from two maps of name to SHA-256. A name on the host that is not
    wanted, or that has other bytes, is a conflict."""
    if any(wanted.get(name) != digest for name, digest in listed.items()):
        refuse_conflict()
    return sorted(set(wanted) - set(listed))
