"""The typed members of a `decoy run` error object, one builder per producer.

`emit_error` takes only typed context: a plain string, a key from a plain `dict` or a `Loc` is a
sink miss. Each builder here reads one producer of the run (the reason record, the pre-scan
verdict, the validator report, the post-scan block, the notify results, the cleanup warning) and
types each field by what that producer writes there:

- a schema word the producer wrote (a reason code, a status, a version, a detector id) is marked
  source-owned with `operands.owned` and shown by the engine's token rule, with no comparison
  against the operands, so an ordinary file name never turns a status into `<withheld>`;
- a table or column name takes the name rule (`name_text`), which withholds an operand;
- a path takes the path rule (`path_text`);
- counts, booleans and `None` stay as they are.

Keys are source literals (`error_context`) or a registry's own vocabulary (`owned_context`).
Nothing here reads a string to guess where it came from; a field no builder types is left out.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import TYPE_CHECKING, Any, Protocol, cast

from decoy import operands
from decoy._safe_messages import name_text, token_text
from decoy._text_codes import NOTIFY_INTERRUPTED, NOTIFY_REASONS
from decoy.ui.output import ErrorContext, error_context, owned_context

if TYPE_CHECKING:
    from decoy._safe_messages import SafeText


def _word(source: Mapping[str, Any], field: str) -> SafeText | int | None:
    """The schema word `source` (a producer's own record) holds at `field`, typed as owned.

    A whole number (a schema version) stays a number."""
    value = source.get(field)
    if isinstance(value, int) and not isinstance(value, bool):
        return value
    if not isinstance(value, str) or not value:
        return None
    # A registry code can arrive as a `str` subclass (a code enum); the owned mark takes the
    # plain entry it names.
    word = str.__str__(value)
    return token_text(operands.owned(word))


def _name(value: object) -> SafeText | None:
    return name_text(value) if isinstance(value, str) else None


def _names(values: Sequence[object]) -> list[SafeText | None]:
    return [_name(v) for v in values]


def _count(value: object) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


class ReasonRecord(Protocol):
    """The engine's `ReasonRecord`, as far as this module reads it (the run package imports the
    engine lazily)."""

    def to_payload(self) -> dict[str, Any]: ...


def reason_member(record: ReasonRecord) -> ErrorContext:
    """The `reason` member: an engine `ReasonRecord`, whose payload the registry builds.

    A context field this builder does not type (the old identity pair of a decoded unknown
    reason) keeps its key with a null value, so the member's shape does not change and no CLI
    output renders what the field held."""
    from decoy_engine.reasons import COUNT_KEYS

    payload = record.to_payload()
    context = payload.get("context") or {}
    counts = context.get("counts") or {}
    fields = error_context(
        object_ref=_name(context.get("object_ref")),
        operation=_word(context, "operation"),
        storage_ref=_name(context.get("storage_ref")),
        publication_state=_word(context, "publication_state"),
        cleanup_state=_word(context, "cleanup_state"),
        counts=owned_context(
            {
                operands.owned(key): _count(counts[key])
                for key in sorted(COUNT_KEYS)
                if key in counts
            }
        ),
        truncated=context.get("truncated") is True,
    )
    fields.update(owned_context({operands.owned(k): None for k in context if k not in fields}))
    return error_context(
        schema_version=_word(payload, "schema_version"),
        registry_version=_word(payload, "registry_version"),
        namespace=_word(payload, "namespace"),
        code=_word(payload, "code"),
        kind=_word(payload, "kind"),
        phase=_word(payload, "phase"),
        severity=_word(payload, "severity"),
        retry_class=_word(payload, "retry_class"),
        outcome=_word(payload, "outcome"),
        context=fields,
    )


def notify_member(results: Sequence[Mapping[str, Any]]) -> list[ErrorContext]:
    """The `notify` member of a failure: each channel's kind, whether it delivered, and the
    reason code when Decoy itself did not deliver.

    The target host is left out: it is part of the URL or address the user typed.
    """
    return [_notify_entry(r) for r in results]


def _notify_entry(result: Mapping[str, Any]) -> ErrorContext:
    kind, delivered = _word(result, "kind"), result.get("delivered") is True
    if "reason" not in result:
        return error_context(kind=kind, delivered=delivered)
    return error_context(kind=kind, delivered=delivered, reason=_word(result, "reason"))


def with_undelivered(ctx: object, context: ErrorContext) -> ErrorContext:
    """`context` with a `warnings` entry for each channel Decoy itself did not deliver to, as a
    success envelope lists it."""
    from decoy_engine.safe_output import SafeText

    results = getattr(ctx, "notify_results", ())
    own = [
        error_context(
            code=token_text(operands.owned(r["reason"])),
            table=None,
            column=None,
            message=SafeText.literal_template(
                "notify {kind}{missed}: {why}",
                texts={
                    "kind": token_text(operands.owned(r["kind"])),
                    # `missed_words` as literals: a slot takes typed text only.
                    "missed": SafeText.const("")
                    if r["reason"] == NOTIFY_INTERRUPTED
                    else SafeText.const(" did not deliver"),
                    "why": NOTIFY_REASONS[r["reason"]](),
                },
            ),
            detail=None,
        )
        for r in results
        if "reason" in r
    ]
    if own:
        context["warnings"] = [*cast("list", context.get("warnings", [])), *own]
    return context
