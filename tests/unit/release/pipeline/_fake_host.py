"""An in-memory `HostAdapter` for the publish tests."""

from __future__ import annotations

import hashlib
from pathlib import Path

from tests.unit.release._rel_loader import load_rel


class FakeHost:
    def __init__(self) -> None:
        self._files: dict[str, dict[str, bytes]] = {}
        self._sealed: set[str] = set()

    def list(self, version: str) -> dict[str, str]:
        files = self._files.get(version, {})
        return {name: hashlib.sha256(data).hexdigest() for name, data in files.items()}

    def put_new(self, version: str, name: str, path: Path) -> None:
        files = self._files.setdefault(version, {})
        if version in self._sealed or name in files:
            load_rel("_rel_host").refuse_conflict()
        files[name] = path.read_bytes()

    def read_origin(self, version: str, name: str) -> bytes:
        return self._files[version][name]

    def seal(self, version: str) -> None:
        if version in self._sealed:
            load_rel("_rel_host").refuse_conflict()
        self._sealed.add(version)

    def sealed(self, version: str) -> bool:
        return version in self._sealed
