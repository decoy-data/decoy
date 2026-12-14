"""Every text that names exit codes agrees with `decoy.cli.exit_codes`.

Scans each `Exit codes:` block under `src/decoy` (help text and the installer) and every file under
`docs/qa`. It fails when a word tied to one constant sits beside another integer, when a precedence
chain (`5 > 3 > ...` or the comma form `5, 3, ...`) differs from `PRECEDENCE`, when a legend such as
`2 warnings` or a table row `| 2 | ... usage ...` names the wrong integer, when a "0 to N" range
differs from the registry, or when a checklist row that triggers the warnings gate does not list the
warnings code. The named docs have their own sentry (`test_exit_code_docs.py`); this one covers the
text no other test reads.
"""

from __future__ import annotations

import re
from pathlib import Path

from decoy.cli import exit_codes

ROOT = Path(__file__).resolve().parents[3]
SRC = ROOT / "src" / "decoy"
QA = ROOT / "docs" / "qa"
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


# A legend entry: an integer then the word for its constant, as in `2 warnings` or `1 input`.
LEGEND_WORDS = {
    "input": exit_codes.EXIT_INPUT,
    "usage": exit_codes.EXIT_USAGE,
    "runtime": exit_codes.EXIT_RUNTIME,
    "findings": exit_codes.EXIT_FINDINGS,
    "capacity": exit_codes.EXIT_CAPACITY,
    "partial": exit_codes.EXIT_PARTIAL,
    "warnings": exit_codes.EXIT_WARNINGS,
}
LEGEND = re.compile(r"\b(\d{1,3}) (" + "|".join(LEGEND_WORDS) + r")\b(?= ?[,(;])")
# The order written as a comma list of single digits (7 or more), not followed by more integers
# (an Exit cell such as `0, 1, 7, 3, 4, 5, 130` is a trigger list, not an order).
COMMA_ORDER = re.compile(r"\b\d(?:, \d\b){6,}(?!,\s*\d)")
ROW_TIED = {
    re.compile(r"\bwarnings?\b"): exit_codes.EXIT_WARNINGS,
    re.compile(r"\busage\b"): exit_codes.EXIT_USAGE,
    re.compile(r"\bcapacity\b"): exit_codes.EXIT_CAPACITY,
    re.compile(r"\bfindings\b"): exit_codes.EXIT_FINDINGS,
}
TABLE_ROW = re.compile(r"^\|\s*(\d{1,3})\s*\|(.*)$", re.MULTILINE)


def _chain_problems(text: str) -> list[str]:
    out = []
    for chain in CHAIN.findall(text):
        if _flat(chain) != PRECEDENCE_TEXT:
            out.append(f"chain {chain} is not {PRECEDENCE_TEXT}")
    for order in COMMA_ORDER.findall(text):
        if order != ", ".join(str(c) for c in exit_codes.PRECEDENCE):
            out.append(f"order {order} is not {PRECEDENCE_TEXT}")
    return out


def _range_problems(text: str) -> list[str]:
    return [
        f"range 0 to {top} is not 0 to {PUBLIC_MAX}"
        for top in RANGE.findall(text)
        if int(top) != PUBLIC_MAX
    ]


def _legend_problems(text: str) -> list[str]:
    return [
        f"legend {number} {word} should be {LEGEND_WORDS[word]}"
        for number, word in LEGEND.findall(text)
        if int(number) != LEGEND_WORDS[word]
    ]


def _row_problems(text: str) -> list[str]:
    return [
        f"row {number} names {word.pattern}, which is {code}"
        for number, rest in TABLE_ROW.findall(text)
        for word, code in ROW_TIED.items()
        if word.search(rest) and int(number) != code
    ]


def _global_problems(text: str) -> list[str]:
    """Rules that read any text: chains, the comma order, ranges, legend entries, numbered rows."""
    return (
        _chain_problems(text) + _range_problems(text) + _legend_problems(text) + _row_problems(text)
    )


def _segment_problems(block: str) -> list[str]:
    """The word-beside-integer rule, per `;` or sentence segment of a help block."""
    out = []
    plain = re.sub(r"\([^)]*\)", "", block.replace("--fail-on-warning", ""))
    for segment in re.split(r";|\. ", plain):
        lead = re.match(r"\s*(\d+)\b", segment)
        if lead:
            out += [
                f"{lead.group(1)} next to {word.pattern}: {segment.strip()[:60]}"
                for word, code in TIED.items()
                if word.search(segment) and int(lead.group(1)) != code
            ]
    return out


def _problems(block: str) -> list[str]:
    """A help block: the global rules plus the word-beside-integer rule per segment."""
    return _segment_problems(block) + _global_problems(block)


def _help_blocks() -> list[tuple[str, str]]:
    found = []
    for path in sorted(SRC.rglob("*.py")):
        found += [(str(path.relative_to(ROOT)), b) for b in _blocks(path.read_text("utf-8"))]
    return found


def _qa_files() -> list[Path]:
    return sorted(p for p in QA.rglob("*") if p.is_file() and p.suffix in {".md", ".toml"})


def test_the_scan_finds_the_help_blocks() -> None:
    assert len(_help_blocks()) >= 9
    assert any(p.endswith("first_install.py") for p, _ in _help_blocks())
    assert len(_qa_files()) >= 3


def test_every_exit_codes_help_line_matches_the_registry() -> None:
    bad = [(p, why) for p, b in _help_blocks() for why in _problems(b)]
    assert not bad, bad


def test_every_qa_doc_matches_the_registry() -> None:
    bad = [(p.name, why) for p in _qa_files() for why in _global_problems(p.read_text("utf-8"))]
    assert not bad, bad


def test_the_scan_catches_a_stale_line() -> None:
    assert _problems("0 clean; 2 blocking warnings; 5 capacity refusal")
    assert _problems("exits with the first of 5 > 3 > 1 > 6 > 4 > 2 > 0")
    assert _problems("Exit codes 0 to 6 and 130")
    assert not _problems("0 clean; 7 blocking warnings; 2 usage error; 4 findings")


def test_the_scan_catches_the_qa_spellings_that_slipped_through() -> None:
    # The exact stale strings found in docs/qa before the table moved.
    assert _global_problems("the first of 5, 3, 1, 6, 4, 2, 0 any child produced")
    assert _global_problems("(`5, 3, 1, 6, 4, 2, 0`) and keeps it")
    assert _global_problems("0 OK, 1 usage,\n  2 warnings (also a Click usage error), 3 runtime")
    assert _global_problems("| 2 | a documented warning code is present | anything else |")
    assert _global_problems("| 7 | a documented findings exit | anything else |")
    assert not _global_problems("the first of 5, 3, 2, 1, 6, 4, 7, 0 any child produced")
    assert not _global_problems("| 7 | a documented warning code is present | anything else |")
    assert not _global_problems("| 0, 1, 2, 7, 3, 4, 5, 130 | each exits with its code |")


def _rows() -> list[list[str]]:
    lines = CHECKLIST.read_text("utf-8").splitlines()
    return [[c.strip() for c in ln.strip("|").split(" | ")] for ln in lines if ln.startswith("| ")]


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
        if "--no-such-flag" not in row[1]:  # a trigger row may also hold the usage code
            assert exit_codes.EXIT_USAGE not in codes, row[0]
