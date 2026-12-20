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
from typing import TYPE_CHECKING, Any, Protocol

from decoy import operands
from decoy._safe_messages import fallback_text, name_text, token_text
from decoy.ui.output import ErrorContext, error_context, owned_context

if TYPE_CHECKING:
    from decoy._safe_messages import SafeText
    from decoy.cli.run._context import RunContext

# The post-scan severity counts, in the order the report writes them (`post_scan_members`).
_POST_SCAN_COUNTS = ("pass", "warning", "fail", "error")
_CLEANUP_TEXT = fallback_text(
    "delivery finished, but cleaning up after it did not: a temporary file may remain beside "
    "the outputs."
)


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


def pre_scan_failure_member(view: Mapping[str, Any]) -> ErrorContext:
    """The `pre_scan` member, from the one serializer's record (`_pre_scan.pre_scan_member`)."""
    return error_context(
        status=_word(view, "status"),
        detectors=[token_text(operands.owned(d)) for d in view["detectors"]],
        tables_scanned=_names(view["tables_scanned"]),
        findings=[
            error_context(
                table=_name(f["table"]),
                column=_name(f["column"]),
                sources=[token_text(operands.owned(s)) for s in f["sources"]],
                partial=f["partial"] is True,
            )
            for f in view["findings"]
        ],
    )


def validation_member(checks: Mapping[str, Any]) -> ErrorContext:
    """The `validation` member, from the checks reader (`ui.checks.member`)."""
    return error_context(
        passed=checks["passed"] is True,
        results=[
            error_context(
                validator=_name(r["validator"]),
                entry_index=_count(r["entry_index"]),
                status=_word(r, "status"),
                checked=[
                    error_context(table=_name(t["table"]), column=_name(t["column"]))
                    for t in r["checked"]
                ],
                skipped=[
                    error_context(
                        table=_name(s["table"]), column=_name(s["column"]), code=_word(s, "code")
                    )
                    for s in r["skipped"]
                ],
                failing_row_count=_count(r["failing_row_count"]),
            )
            for r in checks["results"]
        ],
        warnings=[
            error_context(
                code=_word(w, "code"),
                table=_name(w["table"]),
                column=_name(w["column"]),
                reason=_word(w, "reason"),
            )
            for w in checks["warnings"]
        ],
    )


def location_member(location: operands.PublicLocation) -> ErrorContext:
    """A `PublicLocation` as the tagged fields of a document: each word is the lookup's own
    closed vocabulary or an allocated id, shown by the token rule."""
    return owned_context(
        {operands.owned(k): token_text(operands.owned(v)) for k, v in location.lookup().items()}
    )


def blocked_members(
    blocked: Mapping[str, Any], location: operands.PublicLocation | None = None
) -> ErrorContext:
    """The members a post-scan block adds (`io.blocked_run`): its kind, and the `post_scan` record.

    The reason code is the envelope's own `code`; the caller takes it before this runs. The
    report path is never shown on a failure: `report` is null and `report_location` is the lookup
    of the published file (the default path carries the config stem, an operand).
    """
    members = error_context(error_kind=token_text(operands.owned("post_scan_blocked")))
    post = blocked.get("post_scan")
    if isinstance(post, Mapping):
        counts = post.get("counts") or {}
        members["post_scan"] = error_context(
            detectors=[
                error_context(
                    source=_word(d, "source"),
                    model_id=_word(d, "model_id"),
                    model_version=_word(d, "model_version"),
                )
                for d in post.get("detectors") or ()
            ],
            counts=owned_context(
                {operands.owned(k): _count(counts.get(k)) for k in _POST_SCAN_COUNTS}
            ),
            report=None,
        )
        if location is not None:
            members["post_scan"]["report_location"] = location_member(location)
    return members


def notify_member(results: Sequence[Mapping[str, Any]]) -> list[ErrorContext]:
    """The `notify` member of a failure: each channel's kind and whether it delivered.

    The target host is left out: it is part of the URL or address the user typed.
    """
    return [
        error_context(kind=_word(r, "kind"), delivered=r.get("delivered") is True) for r in results
    ]


CLEANUP_CODE = "delivery_cleanup_incomplete"


def cleanup_noted(ctx: RunContext) -> bool:
    """Whether a delivery cleanup left something behind (the warning is on the context)."""
    return any(w["code"] == CLEANUP_CODE for w in ctx._cli_warnings)


def with_cleanup(ctx: RunContext, context: ErrorContext | None) -> ErrorContext:
    """`context` with the cleanup `warnings` member added when a cleanup was left."""
    merged = error_context()
    if context is not None:
        merged.update(context)
    if cleanup_noted(ctx):
        merged["warnings"] = [
            error_context(
                code=token_text(operands.owned(CLEANUP_CODE)),
                table=None,
                column=None,
                message=_CLEANUP_TEXT,
                detail=None,
            )
        ]
    return merged
