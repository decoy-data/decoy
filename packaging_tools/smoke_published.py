"""Stub."""

from __future__ import annotations

from pathlib import Path

from packaging_tools.smoke_candidate import _Candidate

REPO_ROOT = Path(__file__).resolve().parents[1]


class _Published(_Candidate):
    pass


def published_main(argv: list[str], *, serve) -> int:
    return 3


def downloads_expected(seen: set[str], bundle: str) -> bool:
    return bundle == ""


def recorder_script(real: str, names: dict[str, str], record: Path) -> str:
    return "#!/bin/sh\n"
