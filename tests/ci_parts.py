"""`pytest --part K/N`: run one of N parts of the suite, split by test file.

A file's part follows from its path alone, so it is the same on every run and a new file is in a
part without anybody editing a list. CI runs the parts beside each other.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

import pytest


def pytest_addoption(parser: pytest.Parser) -> None:
    parser.addoption("--part", default=None, help="K/N: run only the test files of part K of N")


def is_test_file(path: Path) -> bool:
    return path.suffix == ".py" and (path.name.startswith("test_") or path.stem.endswith("_test"))


def pytest_ignore_collect(collection_path: Path, config: pytest.Config) -> bool | None:
    part = config.getoption("--part")
    if part is None or not is_test_file(collection_path) or not collection_path.is_file():
        return None
    index, count = (int(n) for n in part.split("/"))
    if not 1 <= index <= count:
        raise pytest.UsageError("--part takes K/N with 1 <= K <= N")
    name = collection_path.relative_to(config.rootpath).as_posix()
    digest = hashlib.sha256(name.encode("utf-8")).digest()
    return True if int.from_bytes(digest[:8], "big") % count != index - 1 else None
