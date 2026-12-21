"""The classified leaves of a producer's record.

A producer that writes a nested document (the pre-scan verdict, the validator results, the
post-scan block) classifies each field once, where it knows what the field is: a table, column or
validator name, a schema word it wrote itself, a count. The classified leaf (`Classified`) keeps
the value an ordinary document shows and the typed leaf an error document takes. `plain_record`
and `typed_record` (in `ui.output`) project the one record both ways, so no step rebuilds a
failure copy from a mapping and guesses each field's kind again.
"""

from __future__ import annotations

from decoy import operands
from decoy._safe_messages import name_text, path_text, token_text
from decoy.ui.output import Classified, ErrorContext, owned_context

__all__ = [
    "count",
    "exact_path",
    "location",
    "location_record",
    "name",
    "typed_name",
    "typed_word",
    "word",
]


def typed_name(value: object) -> object:
    """A table, column or validator name as the error document shows it: the name rule withholds
    one that is an operand of this invocation. `None` for anything that is not text."""
    return name_text(value) if isinstance(value, str) else None


def typed_word(value: object) -> object:
    """A schema word the producer wrote (a status, a reason code, a version, a detector id), shown
    by the token rule with no comparison against the operands, so an ordinary file name never turns
    a status into `<withheld>`. A whole number (a schema version) stays a number."""
    if isinstance(value, int) and not isinstance(value, bool):
        return value
    if not isinstance(value, str) or not value:
        return None
    # A registry code can arrive as a `str` subclass (a code enum); the owned mark takes the
    # plain entry it names.
    return token_text(operands.owned(str.__str__(value)))


def name(value: object) -> Classified | None:
    """`value` classified as a name: itself in an ordinary document, `typed_name` in a failure."""
    return Classified(value, typed_name(value)) if isinstance(value, str) else None


def word(value: object) -> Classified | int | None:
    """`value` classified as a schema word: itself in an ordinary document, `typed_word` in a
    failure."""
    if isinstance(value, int) and not isinstance(value, bool):
        return value
    return Classified(value, typed_word(value)) if isinstance(value, str) else None


def count(value: object) -> int | None:
    """A count stays a number; anything else is left out."""
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def location_record(where: operands.PublicLocation) -> ErrorContext:
    """A lookup as the tagged fields of an error document: each word is the lookup's own closed
    vocabulary or an allocated id, shown by the token rule."""
    return owned_context(
        {operands.owned(k): token_text(operands.owned(v)) for k, v in where.lookup().items()}
    )


def location(where: operands.PublicLocation) -> Classified:
    """A lookup classified: the tagged dict in an ordinary document, `location_record` in a
    failure."""
    return Classified(where.lookup(), location_record(where))


def exact_path(where: operands.PublicLocation) -> Classified | None:
    """The absolute path of a lookup whose every part is the run's own (`PublicLocation.exact`),
    classified: the string in an ordinary document, the checked path text in a failure. `None`
    when the lookup has an operand in it, or when the path rule refuses the text; the caller then
    names the lookup instead. This is the one projection of an exact path."""
    exact = where.exact
    if exact is None:
        return None
    shown = path_text(str(exact))
    return None if shown is None else Classified(str(exact), shown)
