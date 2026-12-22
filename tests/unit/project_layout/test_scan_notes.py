"""`_scan_notes`: the one reader of the engine's starter notes (INIT-REVIEW-QUIET C1).

The starters here are built from the real engine `ColumnNote`, `NotePart` and `NoteKind`.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from decoy_engine.profiling.starter import NOTE_LEGEND, ColumnNote, NoteKind, NotePart

from decoy._display import WITHHELD
from decoy._safe_messages import text_of
from decoy.cli.project import ScaffoldError, init_text
from decoy.cli.project._scan_notes import (
    json_notes,
    legend_lines,
    note_records,
    review_map,
    withheld_count,
)

Slot = tuple[str, str]


def _note(
    text: str = "found email", kind: NoteKind = NoteKind.REGEX, names: tuple[Slot, ...] = ()
) -> ColumnNote:
    return ColumnNote((NotePart(kind, text),), names)


def _starter(
    reasons: dict[Slot, ColumnNote], notes: dict[Slot, str] | None = None
) -> SimpleNamespace:
    longs = notes if notes is not None else {slot: f"long {slot[1]}" for slot in reasons}
    return SimpleNamespace(notes=longs, reasons=reasons)


def test_records_keep_the_order_of_the_notes_and_the_table_slot() -> None:
    reasons = {
        ("t", ""): _note("S3 and GCS are not read or written yet", NoteKind.CLOUD),
        ("t", "b"): _note(),
        ("t", "a"): _note("model found date", NoteKind.CLASSIFIER),
    }

    records = note_records(_starter(reasons))

    assert [r.slot for r in records] == [("t", ""), ("t", "b"), ("t", "a")]
    assert [r.short for r in records] == [
        "S3 and GCS are not read or written yet",
        "found email",
        "model found date",
    ]
    assert review_map(records)[("t", "")] == "S3 and GCS are not read or written yet"


@pytest.mark.parametrize(
    "reasons",
    [{}, {("secret_table", "secret_column"): ColumnNote(())}],
    ids=["no reason", "no parts"],
)
def test_a_slot_with_no_short_note_is_an_internal_refusal_that_names_nothing(
    reasons: dict[Slot, ColumnNote],
) -> None:
    """M-C1d drops the `None` check, M-C1e the empty check: the slot would lose its note."""
    starter = _starter(reasons, notes={("secret_table", "secret_column"): "long"})

    with pytest.raises(ScaffoldError) as caught:
        note_records(starter)

    assert caught.value.internal is True
    assert text_of(caught.value) == init_text.starter_notes_mismatch()
    shown = f"{caught.value!s} {caught.value!r} {caught.value.__context__!r}"
    assert "secret_table" not in shown and "secret_column" not in shown


def test_a_reason_that_has_no_note_makes_no_record() -> None:
    """M-C1f iterates `starter.reasons`: the marks follow `notes`."""
    starter = _starter({("t", "a"): _note(), ("t", "extra"): _note()}, notes={("t", "a"): "x"})

    assert [r.slot for r in note_records(starter)] == [("t", "a")]


LONG_TABLE = "t" * 70  # a bare word, but over the 64 character display limit


@pytest.mark.parametrize(
    ("slot", "names", "table", "column", "note_shown"),
    [
        (("orders", "amount"), (), "orders", "amount", True),
        (("orders", "First Name"), (), "orders", WITHHELD, True),
        ((LONG_TABLE, "amount"), (), WITHHELD, "amount", True),
        (
            ("a", "customer_id"),
            (("a", "customer_id"), ("b", "Customer ID")),
            "a",
            "customer_id",
            False,
        ),
        (("orders", ""), (), "orders", "", True),
    ],
    ids=["all safe", "own column unsafe", "own table unsafe", "partner unsafe", "table note"],
)
def test_the_json_member_shows_each_name_on_its_own_and_withholds_a_note_for_a_partner(
    slot: Slot, names: tuple[Slot, ...], table: str, column: str, note_shown: bool
) -> None:
    """M-C1a prints the raw column, M-C1b the raw table, M-C1c checks only the slot itself, and
    M-C1g also checks the slot's own column for the note text."""
    starter = _starter({slot: _note(names=names)}, notes={slot: "the long note"})

    [record] = note_records(starter)
    [entry] = json_notes([record])

    assert record.note_shown is note_shown
    assert entry == {
        "table": table,
        "column": column,
        "kinds": ["regex"],
        "note": "the long note" if note_shown else WITHHELD,
    }
    assert withheld_count([entry]) == (0 if note_shown else 1)


def test_the_legend_covers_every_kind_in_use_in_engine_order_withheld_notes_included() -> None:
    """M-C1h builds the legend from every kind."""
    reasons = {
        ("a", "k"): _note("shared key with b.k", NoteKind.SHARED_KEY, names=(("b", "K K"),)),
        ("a", "e"): _note(),
    }

    records = note_records(_starter(reasons))

    assert [r.note_shown for r in records] == [False, True]
    assert legend_lines(records) == (NOTE_LEGEND[NoteKind.REGEX], NOTE_LEGEND[NoteKind.SHARED_KEY])


@pytest.mark.parametrize(
    "partner", [("b", WITHHELD), (WITHHELD, "customer_id")], ids=["column", "table"]
)
def test_a_reason_that_names_the_withheld_placeholder_keeps_no_full_note(partner: Slot) -> None:
    """M-C1o, M-C1q: `shown("<withheld>")` returns its own input, so a copy of the comparison
    (on the column or on the table) misses it."""
    slot = ("a", "customer_id")
    starter = _starter({slot: _note(names=(slot, partner))}, notes={slot: "the long note"})

    [record] = note_records(starter)

    assert record.note_shown is False
    assert json_notes([record])[0]["note"] == WITHHELD


@pytest.mark.parametrize(
    ("name", "plain"),
    [("customer_id", True), (WITHHELD, False), ("t" * 65, False), ("my orders", False)],
)
def test_is_plain_says_whether_a_name_shows_as_itself(name: str, plain: bool) -> None:
    from decoy._display import is_plain

    assert is_plain(name) is plain


@pytest.mark.parametrize("bad", ["two\nlines", "a\rb", "sep" + chr(0x2028)])
def test_a_legend_entry_with_a_line_break_is_refused_by_the_shared_block(bad: str) -> None:
    """M-C1p: the legend check lives in `legend_block`, not in each header writer."""
    from decoy.cli.project._columns import UnsafeNameError
    from decoy.cli.project._scan_notes import legend_block

    with pytest.raises(UnsafeNameError):
        legend_block("# lead", (bad,))
