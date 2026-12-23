"""The functions that mint a name, token, path or count slot for typed error text.

Each calls the engine mint directly, so the engine sees this module's function as the caller.
The first mint registers the keys with the engine (`register_mint_callers` accepts only a
module named `decoy._safe_slots`). The engine loads at that first mint, never at import, so
`import decoy.__main__` stays light. A refused mint prints `<withheld>` in its slot, and raises
under the engine's strict switch.
"""

from __future__ import annotations

import os

from decoy import operands

_KEYS = (
    "decoy._safe_slots:name_slot",
    "decoy._safe_slots:token_slot",
    "decoy._safe_slots:path_slot",
    "decoy._safe_slots:count_slot",
    "decoy._safe_slots:class_label",
    "decoy._safe_slots:memory_fit_slots",
)
_registered = False


def _register() -> None:
    global _registered
    if _registered:
        return
    from decoy_engine.safe_output import register_mint_callers

    register_mint_callers(_KEYS)
    _registered = True


def name_slot(name: str) -> object:
    """A table or column name for a slot.

    The one display rule (`decoy._display.shown`) runs first: a word that is not a bare word
    gets the engine's withheld slot, which prints `<withheld>` and never trips the strict
    switch. The engine's own name rule stays behind it, so every caller prints a name exactly
    when a location prints it."""
    from decoy._display import is_plain

    _register()
    from decoy_engine.safe_output import WITHHELD, SafeName

    if not isinstance(name, str) or not is_plain(name) or operands.matches(name):
        return WITHHELD
    return SafeName.identifier(str(name))


def name_refused(name: str) -> bool:
    """Whether the display rule refuses `name` (a credential URL, an operand): a lookup then names
    the target by its position instead (`operands.target`)."""
    from decoy_engine.safe_output import WITHHELD

    return name_slot(name) is WITHHELD


def token_slot(token: str) -> object:
    """A closed-vocabulary word for a slot: a reason code, a version, a closed reason.

    Not for a name the user chose. Those go through `name_slot`, which holds them to the display
    rule. This one keeps the engine's own rule only."""
    _register()
    from decoy_engine.safe_output import SafeName

    if operands.matches(token):
        from decoy_engine.safe_output import WITHHELD

        return WITHHELD
    return SafeName.identifier(str(token))


def path_slot(path: str | os.PathLike[str]) -> object:
    """A local path for a slot, in the spelling the caller gave (never `Path(raw)`)."""
    _register()
    from decoy_engine.safe_output import SafePath

    if operands.matches(os.fspath(path)):
        from decoy_engine.safe_output import WITHHELD

        return WITHHELD
    return SafePath.local_display(str(path) if isinstance(path, str) else path)


def count_slot(n: int) -> object:
    """A small count for a slot; a bool or a negative number is refused."""
    _register()
    from decoy_engine.safe_output import SafeCount

    return SafeCount.item_count(n)


def is_decoy_class(cls: type) -> bool:
    """True when `cls` is defined under the `decoy` package. The one owner of this rule."""
    return cls.__module__ == "decoy" or cls.__module__.startswith("decoy.")


def class_label(cls: type) -> object:
    """The class name of a class defined under `decoy.`, for a slot.

    Any other class is refused: an empty name fails the engine's name rule, so the refusal
    follows the same strict and production paths as every other mint.
    """
    _register()
    from decoy_engine.safe_output import SafeName

    return SafeName.identifier(cls.__name__ if is_decoy_class(cls) else "")


def memory_fit_slots(record: object) -> tuple[object, object, object] | None:
    """The lower bound, budget and host limit of a memory-fit reason record, as three count slots.

    The engine reads the record (`SafeCount.memory_fit_counts`): it takes the registered refusal
    and notice and nothing else. `None` for any other record or a withheld mint, so the caller
    prints nothing.
    """
    _register()
    from decoy_engine.safe_output import SafeCount

    slots = SafeCount.memory_fit_counts(record)
    return slots if isinstance(slots, tuple) else None
