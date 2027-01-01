"""The `messages[]` entry of a gate finding: the one projection `validate` and `run` share.

Rules consulted: universal, development-loop, testing, cross-cutting-concerns.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from decoy import operands
from decoy._safe_messages import checked, loc_text, token_text
from decoy._text_codes import ADVICE_CODE
from decoy.ui.output import ErrorContext, error_context, owned_context, rendered_context

if TYPE_CHECKING:
    from decoy.cli.gate._layers import GateFinding


def finding_entry(
    f: GateFinding, *, config_only: bool = False, cap: int | None = None
) -> ErrorContext:
    """One typed `messages[]` entry.

    The layer, severity and code are the gate's own words (a gate producer builds each finding
    from a registry), so they are marked source-owned and an ordinary file name never withholds
    one. The message and hint are the finding's typed text, the location is rebuilt from its own
    segments through the name rule, and the position is integers. `hint` and `position` appear
    only when the finding has them. `config_only` is the envelope of `validate config`, which has
    no layers: it leaves out `layer` and a null `location` (a frozen contract). `cap` cuts the
    message; `run` passes it because its refusal also goes to a one-line summary.
    """
    message = checked(f.message, site="gate.message")
    if cap is not None:
        message = checked(message.clipped(cap), site="gate.message")
    # A producer can set a code from a code enum (a `str` subclass); the owned mark takes the
    # plain entry it names.
    layer, severity, code = (str.__str__(w) for w in (f.layer, f.severity, f.code))
    entry = error_context()
    if not config_only:
        entry["layer"] = token_text(operands.owned(layer))
    entry["severity"] = token_text(operands.owned(severity))
    entry["code"] = token_text(operands.owned(code))
    entry["message"] = message
    if not (config_only and f.location is None):
        entry["location"] = None if f.location is None else loc_text(f.location)
    if f.hint is not None:
        entry["hint"] = f.hint
    place = f.loader_position
    if place:
        # `loader_position` writes its own four field names, in order, and only integers.
        entry["position"] = owned_context({operands.owned(k): v for k, v in place.items()})
    return entry


def finding_message(f: GateFinding, *, config_only: bool = False) -> dict[str, Any]:
    """One `messages[]` entry of a `validate --json` document: `finding_entry` as written."""
    return rendered_context(finding_entry(f, config_only=config_only))


# The memory line of `validate` is advice.


def is_advice(code: str) -> bool:
    """Whether a warning under this code is advice only: listed, and counted by nothing that
    can refuse a job (exit code, status, summary, the `--quiet` line)."""
    return code == ADVICE_CODE


def counted_warning(finding: "GateFinding") -> bool:
    """Whether a gate finding is a warning that `--fail-on-warning` and the summary count."""
    return finding.severity == "warning" and not is_advice(finding.code)
