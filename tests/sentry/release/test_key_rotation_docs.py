"""AT-UK3-1: the key rotation runbook stays true to the signer and the repository.

Every `python -m packaging_tools.sign_release` line in the runbook must parse with the real
argument parser, key files must go to absolute paths outside the checkout, and the sections the
plan names must exist.
"""

from __future__ import annotations

import argparse
import re
import shlex
from itertools import pairwise
from pathlib import Path

import pytest
from packaging_tools import sign_release

ROOT = Path(__file__).resolve().parents[3]
RUNBOOK = ROOT / "docs" / "distribution" / "key-rotation.md"
PATH_FLAGS = ("--out", "--pub", "--key", "--backup-key-file")
SIGNER = "python -m packaging_tools.sign_release "


class _Parsed(Exception):
    pass


def signer_lines(text: str) -> list[str]:
    return [ln.strip() for ln in text.splitlines() if ln.strip().startswith(SIGNER)]


def parses(line: str) -> bool:
    """Run the real parser on one runbook line, without running the command."""
    argv = shlex.split(line.removeprefix(SIGNER))
    real = argparse.ArgumentParser.parse_args

    def capture(self: argparse.ArgumentParser, args=None, namespace=None):  # type: ignore[no-untyped-def]
        real(self, args, namespace)
        raise _Parsed

    argparse.ArgumentParser.parse_args = capture  # type: ignore[method-assign]
    try:
        try:
            sign_release.main(argv)
        except _Parsed:
            return True
        except SystemExit:
            return False
        return False
    finally:
        argparse.ArgumentParser.parse_args = real  # type: ignore[method-assign]


def outside_repo(line: str) -> list[str]:
    """Path flag values that are not absolute paths outside the repository."""
    argv = shlex.split(line)
    bad = []
    for flag, value in pairwise(argv):
        if flag in PATH_FLAGS:
            path = Path(value).expanduser()
            if not path.is_absolute() or path.is_relative_to(ROOT):
                bad.append(value)
    return bad


def gitignore_ok(text: str) -> bool:
    lines = text.splitlines()
    return "*.key" in lines and "*.enc" in lines


def section(text: str, heading: str) -> str:
    m = re.search(rf"^## {re.escape(heading)}\n(.*?)(?=^## |\Z)", text, re.S | re.M)
    assert m, heading
    return m.group(1)


@pytest.fixture(scope="module")
def runbook() -> str:
    return RUNBOOK.read_text(encoding="utf-8")


def test_status_and_sections(runbook: str) -> None:
    assert "Status: current" in runbook
    for heading in ("Ceremony", "Stop and resume", "Lost or leaked keys", "Recovery release"):
        assert section(runbook, heading).strip()


def test_ceremony_has_fourteen_numbered_steps(runbook: str) -> None:
    steps = re.findall(r"^(\d+)\. ", section(runbook, "Ceremony"), re.M)
    assert [int(s) for s in steps] == list(range(1, 15))


def test_stop_and_resume_has_six_rows(runbook: str) -> None:
    rows = [r for r in section(runbook, "Stop and resume").splitlines() if r.startswith("| ")]
    assert len(rows) - 1 == 6


def test_every_signer_line_parses(runbook: str) -> None:
    lines = signer_lines(runbook)
    assert len(lines) >= 7
    assert [ln for ln in lines if not parses(ln)] == []


def test_a_flag_the_parser_lacks_turns_it_red() -> None:
    assert not parses(SIGNER + "rotation --no-such-flag 1")


def test_key_paths_are_outside_the_repository(runbook: str) -> None:
    assert [ln for ln in signer_lines(runbook) if outside_repo(ln)] == []


def test_a_path_inside_the_repository_turns_it_red() -> None:
    assert outside_repo(SIGNER + "keygen --out K2.key")


def test_gitignore_holds_key_patterns() -> None:
    assert gitignore_ok((ROOT / ".gitignore").read_text(encoding="utf-8"))
    assert not gitignore_ok("*.enc\n")


def test_editable_install_check_before_first_signer_command(runbook: str) -> None:
    for heading in ("Ceremony", "Recovery release"):
        body = section(runbook, heading)
        first = body.index(SIGNER)
        head = body[:first]
        assert "pip install -e ." in head and "print(d.__file__)" in head


def test_contract_docs_carry_the_rotation_rules() -> None:
    contract = (ROOT / "docs/distribution/version-endpoint-contract.md").read_text("utf-8")
    for needle in (
        "key_rotation",
        "opaque",
        "cli-key-rotation/v1",
        "upgrade_format_unknown",
        "key_rotation_v2",
    ):
        assert needle in contract
    assert "--replace" in (ROOT / "docs/install.md").read_text("utf-8")
    frozen = (ROOT / "docs/release/frozen-surfaces.md").read_text("utf-8")
    for needle in ("key_rotation", "cli-key-rotation/v1", "key_epoch", "revoked_keys", "D12"):
        assert needle in frozen
    assert "check-keys" in (ROOT / "docs/release/release-readiness.md").read_text("utf-8")
