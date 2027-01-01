"""`RunContext.add_cli_warning` is the one way to record a CLI warning, and its codes are closed."""

from __future__ import annotations

import pytest

from decoy.cli.run._context import RunContext
from decoy.cli.run._warning_codes import CLI_WARNING_CODES


def _ctx() -> RunContext:
    # The warning list needs no run state, so skip the option-heavy constructor.
    return object.__new__(RunContext)


def test_unknown_code_is_refused() -> None:
    ctx = _ctx()
    ctx._cli_warnings = []
    with pytest.raises(ValueError, match="unknown CLI warning code"):
        ctx.add_cli_warning("not_a_registered_code", "message")
    assert ctx._cli_warnings == []


def test_known_code_is_recorded() -> None:
    ctx = _ctx()
    ctx._cli_warnings = []
    code = next(iter(CLI_WARNING_CODES))
    ctx.add_cli_warning(code, "message")
    assert ctx._cli_warnings == [{"code": code, "message": "message"}]


def test_every_registered_code_builds_through_the_one_builder() -> None:
    from decoy.cli.run._warning_codes import CLI_WARNING_CODES as registered
    from decoy.cli.run._warning_codes import warning_entry

    assert "delivery_cleanup_incomplete" in registered
    for code in sorted(registered):
        assert warning_entry(code, "message")["code"] == code
