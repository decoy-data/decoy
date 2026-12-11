"""The loader codes whose problem text may be shown as it is.

A config problem with one of these codes carries a message built only from checked slots, so
`gate.problem_text` may print it. Every other code gets the catalog summary.

- `yaml.*`: fixed sentences that name no byte, line or value of the file.
- `config.variable_token`: a fixed sentence plus a checked location.
- `lang.*`: every code in the language registry except `lang.config`, which once embedded the
  engine's prose. Each diagnostic is built by `lang._errors.diagnostic`, whose token slots go
  through the display rule and whose other slots hold fixed words or a count.

The language registry is read on the first `lang.*` code, so a YAML run never loads the compiler.
`tests/unit/test_loader_text_codes.py` holds one case per code and fails when this set drifts.
"""

from __future__ import annotations

_LOADER_CODES = frozenset(
    {
        "yaml.not_utf8",
        "yaml.parse_error",
        "yaml.empty",
        "yaml.not_mapping",
        "config.variable_token",
    }
)


def checked_text_codes() -> frozenset[str]:
    """Every code whose problem text may be shown: the loader's own and the language's."""
    from decoy.lang._codes import CODES, CONFIG

    return _LOADER_CODES | (frozenset(CODES) - {CONFIG.code})


def is_checked_text_code(code: str) -> bool:
    """True when `code` may show its own text. The registry loads only for a `lang.*` code."""
    if code in _LOADER_CODES:
        return True
    return code.startswith("lang.") and code in checked_text_codes()
