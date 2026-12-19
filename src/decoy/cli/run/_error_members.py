"""The typed members of a `decoy run` error object.

`emit_error` takes only typed context: a plain string, a key from a plain `dict` or a `Loc` is a
sink miss. The run's members are built here from the run's own producers (the publication
ledger, the pre-scan verdict, the validator report, the reason record, the notify results). Every
string in them goes through the display rule one value at a time (a name) or the path rule (a
path), so a word that fails either shows as `<withheld>`. Nothing here decides by looking at
text where it came from: the origin is the producer, and the rule is the slot's.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from functools import cache
from typing import TYPE_CHECKING, Any

from decoy._safe_messages import checked_for_sink, name_text, path_text, token_text
from decoy.ui.output import ErrorContext, closed_context, error_context

if TYPE_CHECKING:
    from decoy.cli.run._context import RunContext

# Version fields the CLI's own producers write. A version word is trusted only under one of these
# keys and only inside a member a CLI producer owns (`_VERSION_OWNERS`): a nested mapping built
# from user data never gets the trust, whatever its keys are called.
_VERSION_KEYS = frozenset(
    {"registry_version", "schema_version", "model_version", "runtime_version"}
)
_VERSION_OWNERS = frozenset({"reason", "post_scan", "pre_scan"})
_VERSION = re.compile(r"\d{1,6}(\.\d{1,6}){0,3}")
_PATH_KEYS = frozenset({"path", "output_dir", "report", "report_path"})
# Fields whose value may be a closed-vocabulary word. The key name alone never grants trust: the
# value must also be in the closed set for the field (`_closed_words`), else it takes the name rule.
_TOKEN_KEYS = frozenset(
    {"code", "namespace", "family", "layer", "severity", "status", "category", "kind", "check"}
)
# Words the CLI itself writes for these fields (gate layers, severities, check and run states).
_FIXED_WORDS = frozenset(
    {
        "config", "compile", "preflight", "capacity", "schema", "layout", "run", "validation",
        "error", "warning", "info", "ok", "pass", "fail", "skipped", "failed", "mask", "generate",
        "missing_extra", "post_scan_blocked", "runtime", "usage",
    }
)  # fmt: skip


@cache
def _closed_words() -> frozenset[str]:
    """Every word a closed field may carry: the validation codes, the engine reason registry's
    codes, namespaces and families, and the CLI's own fixed words."""
    from decoy_engine import reasons

    from decoy.ci.rule_codes import validation_codes

    words = set(validation_codes()) | set(_FIXED_WORDS)
    for entry in reasons.manifest()["entries"]:
        for field in ("code", "namespace", "family", "category", "severity", "kind"):
            value = entry.get(field)
            if isinstance(value, str):
                words.add(value)
    return frozenset(words)


def typed(value: object, *, key: str = "", owner: str = "") -> object:
    """`value` with every string typed: a path under a path key, a name elsewhere.

    Numbers, booleans and `None` are kept. A mapping becomes an `ErrorContext` of its
    identifier-shaped keys. A path the path rule refuses becomes `None`.
    """
    if value is None or isinstance(value, (bool, int, float, ErrorContext)):
        return value
    if type(value).__module__.startswith(("decoy_engine.safe_output", "decoy._safe_messages")):
        # Already typed text: the one check keeps an exact `SafeText` or `FallbackText`.
        return checked_for_sink(value, site="run.error_members")
    if isinstance(value, str):
        if key in _PATH_KEYS:
            return path_text(value)
        if key in _VERSION_KEYS and owner in _VERSION_OWNERS and _VERSION.fullmatch(value):
            return token_text(value)
        if key in _TOKEN_KEYS and value in _closed_words():
            return token_text(value)
        return name_text(value)
    if isinstance(value, Mapping):
        return closed_context({k: typed(v, key=str(k), owner=owner) for k, v in value.items()})
    if isinstance(value, (list, tuple)):
        return [typed(v, key=key, owner=owner) for v in value]
    return name_text(str(value))


def typed_members(members: Mapping[str, Any]) -> ErrorContext:
    """The members of one producer, typed (see `typed`)."""
    return closed_context({k: typed(v, key=k, owner=k) for k, v in members.items()})


CLEANUP_CODE = "delivery_cleanup_incomplete"


def cleanup_noted(ctx: RunContext) -> bool:
    """Whether a delivery cleanup left something behind (the warning is on the context)."""
    return any(w["code"] == CLEANUP_CODE for w in ctx._cli_warnings)


def with_cleanup(ctx: RunContext, context: ErrorContext | None) -> ErrorContext:
    """`context` with the cleanup `warnings` member added when a cleanup was left."""
    merged = error_context()
    if context is not None:
        merged.update(context)
    merged.update(typed_members(cleanup_member(ctx)))
    return merged


def cleanup_member(ctx: RunContext) -> dict:
    """The `warnings` member of an error envelope when a cleanup was left, else nothing."""
    if not cleanup_noted(ctx):
        return {}
    from decoy.ui.summary import warning_records

    return {
        "warnings": warning_records([], [w for w in ctx._cli_warnings if w["code"] == CLEANUP_CODE])
    }
