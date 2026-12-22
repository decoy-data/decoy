"""Leak-safe messaging for YAML parse failures.

PyYAML's ``YAMLError`` string form (and ``MarkedYAMLError.get_snippet()``) embeds the offending
source line verbatim, so interpolating ``str(exc)`` into a user-facing message echoes whatever sat
on that line (a password, an API key, raw PII) into stdout, stderr and the ``--json`` envelope.

The text lives in the engine (``decoy_engine.safe_output.yaml_error_text``), the one copy the
engine's own config loader uses. This module sits below the CLI so the shared config loader
(``decoy._config_file``) can use it without importing upward.
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, cast

if TYPE_CHECKING:
    from decoy_engine.safe_output import SafeText

_PARSE_AT = re.compile(r"could not parse YAML: invalid syntax at line (\d+), column (\d+)")


def sanitize_yaml_error(exc: Exception) -> str:
    """The leak-safe one-line YAML parse text. Imports the engine on call: the CI modules
    import this file and must not load the engine."""
    from decoy_engine.safe_output import yaml_error_text

    return yaml_error_text(exc)


def parse_failure_text(parse_failure: str) -> SafeText:
    """The typed form of the engine's one-line YAML parse text, which has two fixed shapes.

    Only the mark (line and column) is kept, each as a count slot; any other text gives the fixed
    line, so nothing the engine quoted can reach the output."""
    from decoy_engine.safe_output import SafeText

    from decoy._safe_slots import count_slot

    found = _PARSE_AT.fullmatch(parse_failure)
    if found is None:
        return cast("SafeText", SafeText.const("could not parse YAML: the file is not valid YAML"))
    return cast(
        "SafeText",
        SafeText.literal_template(
            "could not parse YAML: invalid syntax at line {line}, column {column}",
            counts={"line": count_slot(int(found[1])), "column": count_slot(int(found[2]))},
        ),
    )


def typed_yaml_error(exc: Exception) -> SafeText:
    """`sanitize_yaml_error` as typed text: the mark only, as a literal with count slots."""
    return parse_failure_text(sanitize_yaml_error(exc))


__all__ = ["parse_failure_text", "sanitize_yaml_error", "typed_yaml_error"]
