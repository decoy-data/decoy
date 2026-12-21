"""publish_attempts gives every pending file its own publish and raises the first failure."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from decoy import operands
from decoy.cli.io import ReportDestination
from decoy.cli.run import _deliver, _evidence
from decoy.cli.run._context import Disclosure, EvidenceWriteRefusal


def test_a_memory_error_on_the_first_attempt_still_publishes_the_second(
    tmp_path: Path, monkeypatch
) -> None:
    evidence, report = tmp_path / "e.json", tmp_path / "r.json"
    first, second = tmp_path / ".e.attempt", tmp_path / ".r.attempt"
    first.write_text("evidence", encoding="utf-8")
    second.write_text("report", encoding="utf-8")
    ctx = SimpleNamespace(
        _attempts=[(first, evidence), (second, report)],
        _manifest=None,
        _unpublished=set(),
        _cleanup_incomplete=False,
        sample=None,  # a real context always has it; shown_* read it first
    )

    def replace(_ctx, attempt: Path, final: Path) -> None:
        if final == evidence:
            raise MemoryError
        final.write_bytes(attempt.read_bytes())

    monkeypatch.setattr(_evidence, "_replace", replace)
    with pytest.raises(MemoryError):
        _evidence.publish_attempts(ctx, Disclosure.ORDINARY)  # type: ignore[arg-type]
    assert report.read_text(encoding="utf-8") == "report"
    assert not evidence.exists()
    assert ctx._attempts == []
    assert not first.exists() and not second.exists()


def _ctx(tmp_path: Path, pairs: list[tuple[str, str]]) -> SimpleNamespace:
    attempts = []
    for attempt_name, final_name in pairs:
        attempt = tmp_path / attempt_name
        attempt.write_text("new", encoding="utf-8")
        attempts.append((attempt, tmp_path / final_name))
    return SimpleNamespace(
        _attempts=attempts,
        _manifest=None,
        _unpublished={final for _a, final in attempts},
        _cleanup_incomplete=False,
        _post_scan_file=ReportDestination(attempts[-1][1], operands.integrity_out()),
        _sink=None,
        integrity_out=attempts[-1][1],
        sample=None,  # a real context always has it; shown_* read it first
    )


@pytest.mark.parametrize(
    "error",
    [MemoryError(), OSError("disk full"), EvidenceWriteRefusal("no"), RuntimeError("x")],
    ids=["memory", "oserror", "refusal", "runtime"],
)
def test_a_failed_report_publish_is_never_shown_as_this_runs(
    tmp_path: Path, monkeypatch, error: BaseException
) -> None:
    ctx = _ctx(tmp_path, [(".r.attempt", "r.json")])
    final = tmp_path / "r.json"
    final.write_text("stale", encoding="utf-8")

    def replace(_ctx, _attempt: Path, _final: Path) -> None:
        raise error

    monkeypatch.setattr(_evidence, "_replace", replace)
    with pytest.raises(type(error)):
        _evidence.publish_attempts(ctx, Disclosure.ORDINARY)  # type: ignore[arg-type]
    assert _deliver.shown_report(ctx) is None  # type: ignore[arg-type]
    assert _deliver.report_unpublished(ctx, "delivered")  # type: ignore[arg-type]
    assert not _deliver.report_unpublished(ctx, "nothing")  # type: ignore[arg-type]
    assert final.read_text(encoding="utf-8") == "stale"


def test_an_attempt_that_cannot_be_unlinked_does_not_stop_the_next_publish(
    tmp_path: Path, monkeypatch
) -> None:
    ctx = _ctx(tmp_path, [(".e.attempt", "e.json"), (".r.attempt", "r.json")])
    first = ctx._attempts[0][0]
    real_unlink = Path.unlink

    def unlink(self: Path, *args, **kwargs) -> None:
        if self == first:
            raise PermissionError("locked")
        real_unlink(self, *args, **kwargs)

    def replace(_ctx, attempt: Path, final: Path) -> None:
        final.write_bytes(attempt.read_bytes())

    monkeypatch.setattr(Path, "unlink", unlink)
    monkeypatch.setattr(_evidence, "_replace", replace)
    monkeypatch.setattr(_evidence, "_record_skipped", lambda _ctx: None)
    _evidence.publish_attempts(ctx, Disclosure.ORDINARY)  # type: ignore[arg-type]
    assert (tmp_path / "r.json").read_text(encoding="utf-8") == "new"
    shown = _deliver.shown_report(ctx)  # type: ignore[arg-type]
    assert shown is not None and shown.path == tmp_path / "r.json"
    assert ctx._unpublished == set()
    assert ctx._cleanup_incomplete, "a leftover attempt file is reported as incomplete cleanup"


def test_a_published_report_is_shown_and_the_set_is_empty(tmp_path: Path, monkeypatch) -> None:
    ctx = _ctx(tmp_path, [(".r.attempt", "r.json")])

    def replace(_ctx, attempt: Path, final: Path) -> None:
        final.write_bytes(attempt.read_bytes())

    monkeypatch.setattr(_evidence, "_replace", replace)
    monkeypatch.setattr(_evidence, "_record_skipped", lambda _ctx: None)
    _evidence.publish_attempts(ctx, Disclosure.ORDINARY)  # type: ignore[arg-type]
    assert ctx._unpublished == set()
    shown = _deliver.shown_report(ctx)  # type: ignore[arg-type]
    assert shown is not None and shown.path == tmp_path / "r.json"
    assert not _deliver.report_unpublished(ctx, "delivered")  # type: ignore[arg-type]
