"""Engine validation of a compiled config, reported on source lines.

The engine's `parse_pipeline_config` stays the only validator, and its problems are value-free:
codes, locations and text that never quote the config. This module runs it and translates each
problem's location into the source span recorded during lowering, the way Elm and Rust report a
type error on the expression that caused it rather than on the generated code.
"""

from __future__ import annotations

import dataclasses
from typing import Any

from decoy_engine import parse_pipeline_config
from decoy_engine.config import PipelineConfigError

from decoy._source_positions import nearest, segments, span_at
from decoy.lang._codes import CONFIG
from decoy.lang._errors import LangError, SourceMap, diagnostic

_WHEN_HINT = (
    "a condition compares one column with a value (`country == 'US'`) or tests a list "
    "(`state in ['CA', 'NY']`), joined with `and`, `or`, `not`; inside a condition, true and false "
    "are written `True` and `False`"
)


def validate(config: dict[str, Any], spans: SourceMap) -> None:
    try:
        parse_pipeline_config(config)
    except PipelineConfigError as error:
        problems = []
        for problem in error.problems:
            parts = segments(problem.location) or ()
            hint = _WHEN_HINT if parts and parts[-1] == "when" else None
            # A location that names no place (a wildcard) still has to land somewhere: the program.
            span = span_at(config, spans, problem.location) or nearest((), spans)
            problems.append(
                dataclasses.replace(diagnostic(CONFIG, span, hint), engine_code=str(problem.code))
            )
    else:
        return
    # Raised outside the handler so the engine error is not attached as context.
    raise LangError(problems)
