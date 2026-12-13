"""Every help line that names exit codes agrees with `decoy.cli.exit_codes`.

Scans each `Exit codes:` block under `src/decoy/cli` and the QA checklist. It fails when a word
tied to one constant sits beside another integer, when a `>` chain differs from `PRECEDENCE`, when
a "0 to N" range differs from the registry, or when a checklist row that triggers the warnings
gate does not list the warnings code. The named docs have their own sentry
(`test_exit_code_docs.py`); this one covers the text no other test reads.
"""

from __future__ import annotations

import re
from pathlib import Path

from decoy.cli import exit_codes

ROOT = Path(__file__).resolve().parents[3]
CLI = ROOT / "src" / "decoy" / "cli"
CHECKLIST = ROOT / "docs" / "qa" / "cli-v1-checklist.md"

# A word that belongs to one constant. The integer that starts the segment must be that constant.
TIED = {
    re.compile(r"\bblocking warnings?\b"): exit_codes.EXIT_WARNINGS,
    re.compile(r"\busage\b"): exit_codes.EXIT_USAGE,
    re.compile(r"\bcapacity\b"): exit_codes.EXIT_CAPACITY,
    re.compile(r"\bfindings?\b"): exit_codes.EXIT_FINDINGS,
}
CHAIN = re.compile(r"\b\d(?:\s*>\s*\d)+\b")
# Only a range of exit integers: "0 to 7 as named" or "0 to 7 and 130", not any "0 to 1".
RANGE = re.compile(r"\b0 to (\d+)(?= (?:as named|and 130))")
PUBLIC_MAX = max(getattr(exit_codes, n) for n in exit_codes.__all__ if n.startswith("EXIT_"))
PRECEDENCE_TEXT = " > ".join(str(c) for c in exit_codes.PRECEDENCE)


def _flat(text: str) -> str:
    return " ".join(text.split())


def _blocks(text: str) -> list[str]:
    """Each `Exit codes:` block: from the marker to the next blank line."""
    found = re.findall(r"Exit codes?:(.*?)(?:\n\s*\n|\Z)", text, re.DOTALL)
    return [_flat(b) for b in found]


def _problems(block: str) -> list[str]:
    out = []
    plain = re.sub(r"\([^)]*\)", "", block.replace("--fail-on-warning", ""))
    for segment in re.split(r";|\. ", plain):
        lead = re.match(r"\s*(\d+)\b", segment)
        if not lead:
            continue
        for word, code in TIED.items():
            if word.search(segment) and int(lead.group(1)) != code:
                out.append(f"{lead.group(1)} next to {word.pattern}: {segment.strip()[:60]}")
    for chain in CHAIN.findall(block):
        if _flat(chain) != PRECEDENCE_TEXT:
            out.append(f"chain {chain} is not {PRECEDENCE_TEXT}")
    for top in RANGE.findall(block):
        if int(top) != PUBLIC_MAX:
            out.append(f"range 0 to {top} is not 0 to {PUBLIC_MAX}")
    return out


def _help_blocks() -> list[tuple[str, str]]:
    found = []
    for path in sorted(CLI.rglob("*.py")):
        found += [(str(path.relative_to(ROOT)), b) for b in _blocks(path.read_text("utf-8"))]
    return found


def test_the_scan_finds_the_help_blocks() -> None:
    assert len(_help_blocks()) >= 8


def test_every_exit_codes_help_line_matches_the_registry() -> None:
    bad = [(p, why) for p, b in _help_blocks() for why in _problems(b)]
    assert not bad, bad


def test_the_scan_catches_a_stale_line() -> None:
    assert _problems("0 clean; 2 blocking warnings; 5 capacity refusal")
    assert _problems("exits with the first of 5 > 3 > 1 > 6 > 4 > 2 > 0")
    assert _problems("Exit codes 0 to 6 and 130")
    assert not _problems("0 clean; 7 blocking warnings; 2 usage error; 4 findings")


def _rows() -> list[list[str]]:
    lines = CHECKLIST.read_text("utf-8").splitlines()
    return [[c.strip() for c in ln.strip("|").split(" | ")] for ln in lines if ln.startswith("| ")]


def test_the_checklist_text_matches_the_registry() -> None:
    text = CHECKLIST.read_text("utf-8")
    assert not _problems(_flat(text.replace("Exit codes:", "")))


def test_checklist_rows_that_trip_the_warnings_gate_expect_its_code() -> None:
    gated = [
        r
        for r in _rows()
        if len(r) > 2
        and ("--fail-on-warning" in r[1] or "fail_on_warning: true" in r[1])
        and "report fidelity" not in r[1]
    ]
    assert len(gated) >= 3
    for row in gated:
        codes = [int(c) for c in re.findall(r"\d+", row[2])]
        assert exit_codes.EXIT_WARNINGS in codes, row[0]
        assert exit_codes.EXIT_USAGE not in codes, row[0]
