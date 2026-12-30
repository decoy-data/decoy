"""The `--json` document of a stopped command that wrote none of its own."""

from __future__ import annotations

from functools import partial

from decoy._safe_messages import fallback_text
from decoy.ui import stop_signals
from decoy.ui.output import emit_error, json_stdout_claimed, setup_output


def report_stop(command: str, *, json_: bool) -> None:
    """One document, written when the command is over. Nothing without `--json`, without a stop
    signal, or when the command has its own report or already wrote one."""
    written = stop_signals.report_pending() or json_stdout_claimed()
    if stop_signals.received() is None or written or not json_:
        return
    from decoy_engine import reasons  # loaded only for a stopped command

    state = setup_output(json_=True, quiet=False, verbose=False)
    code = str(reasons.decoy.RUN_CANCELLED)
    write = partial(emit_error, state, command, fallback_text("interrupted"), code=code)
    stop_signals.report_last(write)
