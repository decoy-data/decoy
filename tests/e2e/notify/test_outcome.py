"""The word a message gives for how the run ended, and the run result's warnings."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from decoy.cli.run import _result, _warning_codes
from tests.e2e.notify._servers import EMAIL, pipeline, run
from tests.e2e.run_result.test_run_result import _model


def _findings(monkeypatch: pytest.MonkeyPatch) -> None:
    """A run that finished and has findings: it exits 4 by the one blocking decision."""
    monkeypatch.setattr("decoy.cli.run._deliver.blocking_failed", lambda ctx: True)


@pytest.mark.parametrize(
    ("notify_on", "sent"), [("success", False), ("failure", True), ("always", True)]
)
def test_a_run_with_findings_is_not_a_success(
    tmp_path: Path, hooks, monkeypatch: pytest.MonkeyPatch, notify_on: str, sent: bool
) -> None:
    _findings(monkeypatch)
    server = hooks()
    result = run(
        pipeline(tmp_path), "--notify", f"webhook:{server.url}", "--notify-on", notify_on, "--json"
    )

    assert result.exit_code == 4, result.output
    assert json.loads(result.stdout)["status"] == "findings"
    if not sent:
        assert not server.bodies
        return
    (body,) = server.bodies
    assert body["status"] == "findings" and body["severity"] == "error"
    assert body["detail"] == "decoy run findings (2 rows)"


@pytest.mark.parametrize(
    ("exit_code", "word"),
    [(0, "success"), (4, "findings"), (3, "failure"), (1, "failure"), (130, "cancelled")],
)
def test_the_word_comes_from_the_exit(exit_code: int, word: str) -> None:
    from decoy.cli.run._notify import sent_word

    assert sent_word(exit_code) == word


def test_the_notify_codes_are_registered_warning_codes() -> None:
    from decoy import notify

    assert set(notify._REASON_CODES.values()) <= _warning_codes.CLI_WARNING_CODES


def test_a_full_warning_list_keeps_its_counts_beside_a_refused_mail(
    tmp_path: Path, mail, monkeypatch: pytest.MonkeyPatch
) -> None:
    full = [{"code": "chunked_key_check_not_run", "column": f"c{i}"} for i in range(256)]
    monkeypatch.setattr(_result, "seed_warnings", lambda *a, **k: full)
    mail("none")
    out = tmp_path / "result.json"
    result = run(pipeline(tmp_path), *EMAIL, "--json", "--result", str(out))

    assert result.exit_code == 0, result.output
    document = json.loads(out.read_text(encoding="utf-8"))
    _model(document)
    assert document == json.loads(result.stdout)["result"]
    assert {w["code"]: w["count"] for w in document["warnings"]} == {
        "chunked_key_check_not_run": 256,
        "notify_password_needs_encryption": 1,
    }


def test_two_refused_mails_count_as_two(tmp_path: Path, mail) -> None:
    mail("none")
    out = tmp_path / "result.json"
    result = run(pipeline(tmp_path), *EMAIL, *EMAIL, "--json", "--result", str(out))

    assert result.exit_code == 0, result.output
    assert json.loads(out.read_text(encoding="utf-8"))["warnings"] == [
        {"code": "notify_password_needs_encryption", "table": None, "column": None, "count": 2}
    ]
