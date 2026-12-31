"""What a run notifies when it is stopped: at most one message, and documents that say whether
it went out. A stop before the outcome is fixed cancels the run; a stop during the sending ends
only the sending, and the process exits by the signal."""

from __future__ import annotations

import json
import signal
from collections.abc import Iterator

import pytest
from packaging_tools._test_channel import loopback_identity

from decoy import notify
from tests.e2e.notify._servers import Hooks, Mail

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


INTERRUPTED = {"kind": "webhook", "delivered": False, "reason": "notify_interrupted"}
# A run that is judged to have findings and so publishes nothing it may name.
WITHHELD = {"target": "decoy.cli.run._deliver:blocking_failed", "value": True}


def _failed(project) -> tuple[list[str], list[dict], int, str]:
    (project.root / "data.csv").unlink()
    return [], [], 1, "failed"


def _broken(project) -> tuple[list[str], list[dict], int, str]:
    """Fails in the engine, so the parent of `run --all` still starts the pipeline."""
    return [], [{"target": "decoy_engine:run_pipeline", "fail": True, "label": "-"}], 3, "failed"


def _withheld(project) -> tuple[list[str], list[dict], int, str]:
    return [], [WITHHELD], 4, "findings"


def _refused(project) -> tuple[list[str], list[dict], int, str]:
    out = project.root / "od"
    out.mkdir(mode=0o700)
    (out / ".decoy-batch.journal").write_text("not a journal", encoding="utf-8")
    return ["--out-dir", "od"], [], 3, "failed"


def _delivered(project) -> tuple[list[str], list[dict], int, str]:
    return [], [], 0, "succeeded"


@pytest.mark.parametrize("end", [_failed, _withheld, _refused, _delivered])
def test_a_stop_during_the_send_ends_only_the_send(project, cli, hook, end) -> None:
    flags, holds, exit_code, status = end(project)
    running = cli(_args(hook, *flags, "--json", "--result", "r.json"), [*holds, SENDING])
    running.held("sending")

    running.signal(signal.SIGTERM)

    assert running.wait() == 143, running.err
    assert hook.bodies == []
    printed = json.loads(running.out)
    saved = json.loads((project.root / "r.json").read_text(encoding="utf-8"))
    for document in (printed["result"], saved):
        assert (document["status"], document["exit_code"]) == (status, exit_code), document
        codes = [w["code"] for w in document["warnings"]]
        assert "notify_interrupted" in codes, document
    (entry,) = printed["notify"]
    assert {key: entry[key] for key in INTERRUPTED} == INTERRUPTED, entry
    said = " ".join(running.err.split())
    assert "stopped during the send, so delivery is not confirmed" in said, said
    # A receiver may hold the message already, so nothing says that it did not arrive.
    assert "did not deliver" not in said + running.out, said


@pytest.mark.parametrize("end", [_broken, _withheld])
def test_a_stopped_run_all_keeps_the_code_a_child_had_settled(project, cli, hook, end) -> None:
    _, holds, exit_code, status = end(project)
    notify_flags = ["--notify", f"webhook:{hook.url}", "--json"]
    running = cli(["run", "--all", *notify_flags], in_children=[*holds, SENDING])
    running.held("sending")

    running.signal(signal.SIGTERM)

    assert running.wait() == 143, running.err
    document = json.loads(running.out)
    assert (document["status"], document["exit_code"]) == ("cancelled", 143), document
    (child,) = document["pipelines"]
    settled = child["result"]
    assert (settled["status"], settled["exit_code"]) == (status, exit_code), child
    assert child["exit_code"] == exit_code, child


def test_a_stopped_run_that_the_filter_leaves_out_still_names_the_channels(
    project, cli, hook
) -> None:
    running = cli(_args(hook, "--notify-on", "success", "--json"), [EARLY])
    running.held("early")

    running.signal(signal.SIGTERM)

    assert running.wait() == 143, running.err
    assert json.loads(running.out)["notify"] == []


def test_a_stop_after_the_send_keeps_the_outcome_that_was_sent(project, cli, hook) -> None:
    (project.root / "data.csv").unlink()
    building = {"target": "decoy.cli.run._result:build", "when": "before", "label": "building"}
    running = cli(_args(hook, "--json"), [building])
    running.held("building")

    running.signal(signal.SIGTERM)
    running.let_go()

    assert running.wait() == 143, running.err
    (body,) = hook.bodies
    assert body["status"] == "failure", body
    assert json.loads(running.out)["result"]["status"] == "failed"


def test_a_stop_while_a_mail_waits_for_its_answer_ends_the_sending(tmp_path, hook) -> None:
    """In-process: the mail server signals this thread, so only its default handler runs."""
    cert, key = loopback_identity()
    pem = tmp_path / "loopback.pem"
    pem.write_bytes(cert + key)
    server = Mail("slow-ack", pem)
    smtp = notify.SmtpConfig(host="127.0.0.1", port=server.port, from_addr="d@example.test")
    channels = [
        notify.NotifyChannel("email", "ops@example.test"),
        notify.NotifyChannel("webhook", hook.url),
    ]
    # A test runner started in the background has SIGINT ignored.
    before = signal.signal(signal.SIGINT, signal.default_int_handler)
    try:
        results = notify.dispatch({"kind": "run_completed"}, channels, smtp=smtp)
    finally:
        signal.signal(signal.SIGINT, before)
        server.close()

    assert [r.reason for r in results] == ["notify_interrupted", "notify_interrupted"]
    assert hook.paths == [], "no next channel is sent after a stop"
    assert "QUIT" not in server.said, server.said
