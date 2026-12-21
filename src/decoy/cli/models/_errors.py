"""The fixed `models.*` codes and texts of `decoy models`, and the one error that carries them.

Messages are fixed text plus names, versions and integer exit codes. Nothing an installer printed,
no index URL and no user path goes in one: configured index URLs can hold credentials.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from decoy._safe_messages import SafeMessageError, checked
from decoy.cli.exit_codes import EXIT_INPUT, EXIT_RUNTIME

INSTALL_FAILED = "models.install_failed"
MODEL_UNPINNED = "models.model_unpinned"
SOURCE_INVALID = "models.source_invalid"
ENV_CHANGED = "models.env_changed"
MANAGED_RUNTIME = "models.managed_runtime"
PIP_MISSING = "models.pip_missing"

DP_NOTE = (
    "Installing NER adds packages to this environment, so DP fits here refuse as uncertified "
    "(dp_stack_uncertified); keep NER in a separate environment if you need both."
)

# One list: every `models.*` constant above, found by prefix, so a new code cannot be left out.
CODES = tuple(
    v for v in tuple(globals().values()) if isinstance(v, str) and v.startswith("models.")
)
_RUNTIME = frozenset({INSTALL_FAILED, ENV_CHANGED})


if TYPE_CHECKING:
    from decoy._safe_messages import SafeText
    from decoy.ui.output import ErrorContext


class ModelsError(SafeMessageError):
    """A refused or failed model install. Always raised outside any `except` block."""

    def __init__(
        self,
        code: str | None,
        message: SafeText,
        *,
        hint: SafeText | None = None,
        context: ErrorContext | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.hint = None if hint is None else checked(hint, site="models.error_hint")
        self.context = context
        self.exit_code = EXIT_RUNTIME if code in _RUNTIME else EXIT_INPUT
