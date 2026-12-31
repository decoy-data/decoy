"""What a stopped run notifies: its one outcome, once, and a further stop ends the sending."""

from __future__ import annotations

import json
import signal
from collections.abc import Iterator

import pytest

from tests.e2e.notify._servers import Hooks

STOPS = [
    pytest.param(signal.SIGTERM, 143, id="sigterm"),
    pytest.param(signal.SIGINT, 130, id="ctrl-c"),
]
# After the `--notify` specs are read, before any source is.
EARLY = {"target": "decoy.cli.run._flow:_note_leftover_scratch", "label": "early"}
SENDING = {"target": "decoy.notify:send_webhook", "when": "before", "label": "sending"}


@pytest.fixture
def hook() -> Iterator[Hooks]:
    server = Hooks(200)
    yield server
    server.close()


def _args(hook: Hooks, *more: str) -> list[str]:
    return ["run", "p", "--notify", f"webhook:{hook.url}", *more]


@pytest.mark.parametrize(("signum", "code"), STOPS)
def test_a_stopped_run_is_notified_as_cancelled(project, cli, hook, signum, code) -> None:
    running = cli(_args(hook, "--notify-on", "failure", "--json"), [EARLY])
    running.held("early")

    running.signal(signum)

    assert running.wait() == code, running.err
    (body,) = hook.bodies
    assert body["status"] == "cancelled" and body["severity"] == "error", body
    assert body["detail"] == "decoy run cancelled - run_cancelled"
    assert body["config"] is None
    assert json.loads(running.out)["notify"] == [{"kind": "webhook", "delivered": True}]


def test_a_stopped_run_is_not_a_success_to_notify(project, cli, hook) -> None:
    running = cli(_args(hook, "--notify-on", "success"), [EARLY])
    running.held("early")

    running.signal(signal.SIGTERM)

    assert running.wait() == 143, running.err
    assert hook.bodies == []


def test_a_further_stop_ends_the_sending_of_a_stopped_run(project, cli, hook) -> None:
    running = cli(_args(hook), [EARLY, SENDING])
    running.held("early")
    running.signal(signal.SIGTERM)
    running.held("sending")

    running.signal(signal.SIGTERM)

    assert running.wait() == 143, running.err
    assert hook.bodies == []


def test_a_stop_while_a_failure_is_sent_sends_no_second_message(project, cli, hook) -> None:
    (project.root / "data.csv").unlink()
    running = cli(_args(hook), [SENDING])
    running.held("sending")

    running.signal(signal.SIGTERM)

    assert running.wait() == 143, running.err
    assert hook.bodies == []


def test_a_stop_after_delivery_keeps_the_outcome_of_the_delivery(project, cli, hook) -> None:
    """A first stop is only recorded once the outputs are in place: the message goes out with
    what the run's documents say, and the process exits by the signal."""
    running = cli(_args(hook, "--json"), [SENDING])
    running.held("sending")

    running.signal(signal.SIGTERM)
    running.let_go()

    assert running.wait() == 143, running.err
    (body,) = hook.bodies
    assert body["status"] == "success", body
    assert json.loads(running.out)["result"]["status"] == "succeeded"
