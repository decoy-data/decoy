"""Every call that can put an output of a run in place says when it is about to.

A vault is removed after a failed publication only when nothing had begun to be replaced, so a
publishing call that does not pass `placing` would let a needed vault be removed. The callback is
a required keyword of both publishing functions, so no spelling of a call can leave it out: a
qualified call, an alias or a star-argument all reach the same signature. The order (the callback
before the first replacement) is held by the rollback test in
`tests/e2e/stop_signals/test_stop_review.py`.
"""

from __future__ import annotations

import inspect
from collections.abc import Callable

import pytest

from decoy._atomic_batch import publish_staged
from decoy.cli.io._batch import publish_one


@pytest.mark.parametrize("publisher", [publish_staged, publish_one], ids=lambda f: f.__name__)
def test_the_publishing_functions_require_placing(publisher: Callable[..., None]) -> None:
    parameter = inspect.signature(publisher).parameters["placing"]
    assert parameter.kind is inspect.Parameter.KEYWORD_ONLY
    assert parameter.default is inspect.Parameter.empty
