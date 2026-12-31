"""`pytest --part K/N`: run one of N parts of the suite, split by test file.

Only over the whole `tests` folder (filters such as `-k` work on top). A file's part follows from its path alone, so it is the same on every run and a new file is in a
part without anybody editing a list. CI runs the parts beside each other.
"""

from __future__ import annotations

import hashlib
import re
from pathlib import Path

import pytest


def pytest_addoption(parser: pytest.Parser) -> None:
    parser.addoption("--part", default=None, help="K/N: run only the test files of part K of N")


def _asked(config: pytest.Config) -> tuple[int, int] | None:
    given = config.getoption("--part")
    if given is None:
        return None
    match = re.fullmatch(r"([0-9]+)/([0-9]+)", given)
    index, count = (int(n) for n in match.groups()) if match else (0, 0)
    if not 1 <= index <= count:
        raise pytest.UsageError("--part takes K/N with 1 <= K <= N")
    return index, count


def pytest_configure(config: pytest.Config) -> None:
    """A part is a part of the whole suite: a path named on its own would run in every part."""
    if _asked(config) is None:
        return
    suite, called_from = config.rootpath / "tests", config.invocation_params.dir
    if any((called_from / arg).resolve() != suite.resolve() for arg in config.args):
        raise pytest.UsageError(
            "--part splits the whole suite: run `pytest tests --part K/N`, "
            "without other paths or test names"
        )


def is_test_file(path: Path) -> bool:
    return path.suffix == ".py" and (path.name.startswith("test_") or path.stem.endswith("_test"))


def pytest_ignore_collect(collection_path: Path, config: pytest.Config) -> bool | None:
    part = _asked(config)
    if part is None or not is_test_file(collection_path) or not collection_path.is_file():
        return None
    index, count = part
    name = collection_path.relative_to(config.rootpath).as_posix()
    digest = hashlib.sha256(name.encode("utf-8")).digest()
    return True if int.from_bytes(digest[:8], "big") % count != index - 1 else None
