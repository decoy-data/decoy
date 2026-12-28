"""What `decoy init` does with the engine's starter notes: the one reader of both.

The engine words every note (`decoy_engine.profiling.starter`): a short note for the line, the
long note for `--json`, and the legend for the header. This module reads `StarterConfig.notes`
and `.reasons`, checks that each slot has a short note, decides which long notes may reach
stdout, and builds the review map, the legend lines and the `notes` member of the JSON envelope.
No note text is built or parsed here.

Name safety. The file keeps real names in its short notes: it already holds every name in its
rules. Stdout does not. The JSON `table` and `column` each pass `decoy._display.shown`, and the
long note is withheld whole when any `(table, column)` it embeds (`ColumnNote.names`) fails
`shown`. A slot's own name decides nothing about the note text on its own.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from decoy._display import WITHHELD, is_plain, shown
from decoy.cli.project import _init_text
from decoy.cli.project._columns import check_text
from decoy.cli.project._init_errors import ScaffoldError

if TYPE_CHECKING:
    from decoy_engine.profiling import StarterConfig
    from decoy_engine.profiling.starter import NoteKind

Slot = tuple[str, str]


@dataclass(frozen=True)
class NoteRecord:
    """One reviewed slot: its short note, its long note, its kinds, and whether the long note
    may print on stdout."""

    slot: Slot
    short: str
    long: str
    kinds: tuple[NoteKind, ...]
    note_shown: bool


def _plain(table: str, column: str) -> bool:
    return is_plain(table) and (column == "" or is_plain(column))  # "" marks a table note


def note_records(starter: StarterConfig) -> list[NoteRecord]:
    """One record per slot of `starter.notes`, in that order.

    Raises `ScaffoldError` (fixed text, internal) when a slot has no short note or an empty one:
    a `?` mark must never lose its note without a word.
    """
    records: list[NoteRecord] = []
    for slot, long in starter.notes.items():
        reason = starter.reasons.get(slot)
        if reason is None or not reason.short:
            raise ScaffoldError(_init_text.starter_notes_mismatch(), internal=True)
        records.append(
            NoteRecord(
                slot,
                reason.short,
                long,
                reason.kinds,
                all(_plain(table, column) for table, column in reason.names),
            )
        )
    return records


def review_map(records: list[NoteRecord]) -> dict[Slot, str]:
    """The short note of each slot, for the scaffold writers."""
    return {r.slot: r.short for r in records}


def legend_lines(records: list[NoteRecord]) -> tuple[str, ...]:
    """The engine's legend for the kinds the records use, in legend order."""
    from decoy_engine.profiling import note_legend

    return note_legend(kind for r in records for kind in r.kinds)


def legend_block(lead: str, legend: tuple[str, ...]) -> list[str]:
    """The header comment lines that explain the notes: `lead`, one line per kind in use, a
    pointer to `--json`. Nothing when the file has no note."""
    if not legend:
        return []
    check_text(lead, *legend)  # the engine's own text, checked where it is written
    return [
        lead,
        *(f"#   {line}" for line in legend),
        "# `decoy init --json` also prints the full note for each column.",
    ]


def json_notes(records: list[NoteRecord]) -> list[dict[str, Any]]:
    """The `notes` member of `decoy init --json`, in file order."""
    return [
        {
            "table": shown(r.slot[0]),
            "column": "" if r.slot[1] == "" else shown(r.slot[1]),
            "kinds": [kind.value for kind in r.kinds],
            "note": r.long if r.note_shown else WITHHELD,
        }
        for r in records
    ]


def schema_fit_count(notes: list[dict[str, Any]]) -> int:
    """How many columns have a note that says the output may not fit the old schema."""
    from decoy_engine.profiling.starter import NoteKind

    return sum(NoteKind.SCHEMA_FIT.value in n["kinds"] for n in notes)


def withheld_count(notes: list[dict[str, Any]]) -> int:
    """How many entries of the `notes` member carry `<withheld>` in place of the long note."""
    return sum(n["note"] == WITHHELD for n in notes)


__all__ = [
    "NoteRecord",
    "json_notes",
    "legend_block",
    "legend_lines",
    "note_records",
    "review_map",
    "schema_fit_count",
    "withheld_count",
]
