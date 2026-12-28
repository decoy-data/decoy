"""What the installed engine can do, for tests of a behaviour that comes with a newer engine.

A test under one of these marks runs by itself when the pin moves to an engine that has it. Delete
the mark, and here its name, in the change that moves the pin.
"""

from __future__ import annotations

import inspect

import decoy_engine
import decoy_engine.config
import pytest

# A `where`, a `name = ...` and a `sort by` read a CSV column by its declared type.
reads_declared_types = pytest.mark.skipif(
    not hasattr(decoy_engine.config, "typed_source_columns"),
    reason="the pinned engine reads a declared CSV column as text in a table step",
)
# `run_config_only_checks` takes the schemas of the sources.
checks_source_types = pytest.mark.skipif(
    "sources" not in inspect.signature(decoy_engine.run_config_only_checks).parameters,
    reason="the config checks of the pinned engine take no source schemas",
)

__all__ = ["checks_source_types", "reads_declared_types"]
