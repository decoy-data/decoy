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
    from decoy._display import shown

    _register()
    from decoy_engine.safe_output import WITHHELD, SafeName

    if not isinstance(name, str) or shown(name) != name or operands.matches(name):
        return WITHHELD
    return SafeName.identifier(str(name))


def target_key(name: str, index: int) -> "operands.Owned | int":
    """How a lookup names the declared target `name`: the key as a source-owned word, or, when the
    display rule refuses it (a credential URL), its position in `targets` (`operands.target`)."""
    from decoy_engine.safe_output import WITHHELD

    return index if name_slot(name) is WITHHELD else operands.owned(name)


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
