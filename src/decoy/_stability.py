"""Stability tier of every name in the CLI's Python surface (engine contract 3.6 wording).

A name is frozen or experimental. The tier belongs to the object, not the name: one object
exported from two places has one tier. The labels and the identity rule come from the engine's
public seam `decoy_engine.contracts.stability`; this module holds only the CLI's own names and
imports the rest, so the two repos share one vocabulary. The census in
`tests/sentry/release/test_public_census.py` applies the rules to every export and fails on a
name with no tier, an object with two, or a marker that disagrees with this table.

Order of the rules for one export: an explicit `TIER_EXCEPTIONS` row; then identity (the tier of
the surface module that exports the same object); a name that matches neither has no tier.
Every other CLI module and name is internal by the rule in `docs/release/versioning.md`.
"""

from __future__ import annotations

from typing import Final

from decoy_engine.contracts.stability import (
    EXPERIMENTAL,
    EXPERIMENTAL_MARKER,
    FROZEN,
    INTERNAL,
    TIERS,
    is_experimental_export,
    tier_key,
)

__all__ = [
    "EXPERIMENTAL",
    "EXPERIMENTAL_COMMANDS",
    "EXPERIMENTAL_MARKER",
    "FROZEN",
    "INTERNAL",
    "ROOT_MODULE",
    "SURFACE_MODULES",
    "TIERS",
    "TIER_EXCEPTIONS",
    "is_experimental_export",
    "tier_key",
]

# The default tier of every name a surface module lists in `__all__`. A new `decoy.api` name is
# experimental with no edit here.
SURFACE_MODULES: Final[dict[str, str]] = {
    "decoy.api": EXPERIMENTAL,
    "decoy.cli.exit_codes": FROZEN,
}

# The root module: its names are `_LAZY_API` plus `__version__`. A lazy name takes the tier of
# the surface object it resolves to.
ROOT_MODULE: Final = "decoy"

# `(module, name, tier)`: a name that no identity rule reaches.
TIER_EXCEPTIONS: Final[tuple[tuple[str, str, str], ...]] = (("decoy", "__version__", FROZEN),)

# Space-joined paths of visible commands whose help starts with the experimental marker. Empty
# at this row; the release gate may add `library`.
EXPERIMENTAL_COMMANDS: Final[tuple[str, ...]] = ()
