"""AT-M4: the recorded source of a smoke row, and the published gate."""

from __future__ import annotations

import hashlib
import importlib.util
import json
import shutil
from pathlib import Path

import pytest
from packaging_tools import candidate as cand
from tests.unit.release.smoke_published._published_fixture import git

ROOT = Path(__file__).resolve().parents[4]
_SPEC = importlib.util.spec_from_file_location(
    "record_smoke_published", ROOT / "scripts" / "release" / "record_smoke.py"
)
record_smoke = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(record_smoke)

SUMS = "c" * 64
RECORD = {
    "schema": cand.SCHEMA,
    "cli_version": "1.0.0",
    "cli_sha": "a" * 40,
    "engine_tag": "v0.27.0",
    "engine_commit": "b" * 40,
    "sha256sums_sha256": SUMS,
}
CHANNEL = b'{"serial": 2}'
DIGEST = hashlib.sha256(CHANNEL).hexdigest()
CANDIDATE = hashlib.sha256(json.dumps(RECORD).encode()).hexdigest()
TARGETS = sorted(cand.release_targets())


def _summary(**changes) -> dict:
    summary = {
        "schema": cand.SUMMARY_SCHEMA,
        "platform": "macos-arm64",
        "cli_version": "1.0.0",
        "engine_version": "0.27.0",
        "sha256sums_sha256": SUMS,
        "steps": dict.fromkeys(cand.PUBLISHED_STEPS, "pass"),
        "seconds": 1.0,
        "source": "published",
        "channel_sha256": DIGEST,
        "candidate_sha256": CANDIDATE,
    }
    summary.update(changes)
    return {k: v for k, v in summary.items() if v is not None}


def _local(**changes) -> dict:
    local = {"source": None, "channel_sha256": None, "candidate_sha256": None}
    local["steps"] = dict.fromkeys(cand.SMOKE_STEPS, "pass")
    return _summary(**(local | changes))


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    repo = tmp_path / "repo"
    repo.mkdir()
    shutil.copyfile(ROOT / "docs" / "release" / "smoke-log.md", repo / "smoke-log.md")
    git(repo, "init", "-q")
    git(repo, "add", "smoke-log.md")
    git(repo, "commit", "-q", "-m", "log")
    (tmp_path / "candidate.json").write_text(json.dumps(RECORD))
    (tmp_path / "version.json").write_bytes(CHANNEL)
    return repo


def _record(repo: Path, summary: dict, capsys) -> tuple[int, str]:
    path = repo.parent / "summary.json"
    path.write_text(json.dumps(summary))
    rc = record_smoke.main(
        [str(path), "--candidate", str(repo.parent / "candidate.json"), "--run", "mac-mini",
         "--log", str(repo / "smoke-log.md"), "--date", "2026-12-04"]
    )  # fmt: skip
    return rc, capsys.readouterr().err


def _gate(repo: Path, capsys) -> tuple[int, str]:
    rc = record_smoke.main(
        ["--published-gate", "--candidate", str(repo.parent / "candidate.json"),
         "--channel", str(repo.parent / "version.json"), "--log", str(repo / "smoke-log.md")]
    )  # fmt: skip
    return rc, capsys.readouterr().err


def _last_cells(repo: Path) -> list[str]:
    line = (repo / "smoke-log.md").read_text().splitlines()[-1]
    return [c.strip() for c in line.strip("|").split("|")]


def test_the_log_header_names_nine_columns() -> None:
    text = (ROOT / "docs" / "release" / "smoke-log.md").read_text("utf-8")
    header = (
        "| Date | CLI SHA | Engine tag | Platform | SHA256SUMS | Run | Note | Source | Channel |"
    )
    assert header in text.split("## Release candidate smoke", 1)[1]


@pytest.mark.parametrize(
    ("summary", "tail"),
    [
        (_local(), ["local", "-"]),
        (_local(source="local"), ["local", "-"]),
        (_summary(), ["published", DIGEST[:16]]),
    ],
    ids=["absent", "local", "published"],
)
def test_a_new_row_has_nine_cells(repo, capsys, summary: dict, tail: list[str]) -> None:
    rc, err = _record(repo, summary, capsys)
    assert rc == 0, err
    cells = _last_cells(repo)
    assert len(cells) == 9 and cells[7:] == tail


@pytest.mark.parametrize(
    "summary",
    [
        _summary(source="Published"),
        _summary(source=True),
        _summary(source="remote"),
        _summary(source="published ", channel_sha256=DIGEST),
        _summary(channel_sha256=None),
        _summary(channel_sha256=DIGEST[:16]),
        _summary(channel_sha256=DIGEST.upper()),
        _summary(channel_sha256=DIGEST + "\n"),
        _summary(channel_sha256=1),
        _local(channel_sha256=DIGEST),
        _summary(candidate_sha256=None),
        _summary(candidate_sha256=CANDIDATE.upper()),
        _summary(candidate_sha256=1),
        _local(candidate_sha256=CANDIDATE),
    ],
    ids=[
        "case",
        "bool",
        "unknown",
        "space",
        "no-channel",
        "short",
        "upper",
        "newline",
        "int",
        "local-with-channel",
        "no-candidate",
        "upper-candidate",
        "int-candidate",
        "local-with-candidate",
    ],
)
def test_loose_source_and_channel_fields_are_refused(repo, capsys, summary: dict) -> None:
    before = (repo / "smoke-log.md").read_text()
    rc, err = _record(repo, summary, capsys)
    assert (rc, err.split()[0]) == (1, "smoke_field_type")
    assert (repo / "smoke-log.md").read_text() == before


@pytest.mark.parametrize(
    "summary",
    [
        _summary(steps={**dict.fromkeys(cand.PUBLISHED_STEPS, "pass"), "online_install": "fail"}),
        _summary(steps=dict.fromkeys(cand.SMOKE_STEPS, "pass")),
        _local(steps=dict.fromkeys(cand.PUBLISHED_STEPS, "pass")),
    ],
    ids=["online-failed", "published-without-its-steps", "local-with-published-steps"],
)
def test_a_row_needs_every_step_of_its_source(repo, capsys, summary: dict) -> None:
    rc, err = _record(repo, summary, capsys)
    assert (rc, err.split()[0]) == (1, "smoke_not_green")


@pytest.mark.parametrize(
    "other",
    [json.dumps(RECORD | {"cli_sha": "e" * 40}), "not json"],
    ids=["another-commit", "not-read-before-the-digest"],
)
def test_a_published_row_is_bound_to_the_candidate_the_smoke_ran(repo, capsys, other: str) -> None:
    """The same versions and sums, but not the bytes the smoke ran with."""
    before = (repo / "smoke-log.md").read_text()
    (repo.parent / "candidate.json").write_text(other)
    rc, err = _record(repo, _summary(), capsys)
    assert (rc, err.split()[0]) == (1, "smoke_candidate_mismatch")
    assert "not the one the smoke ran" in err
    assert (repo / "smoke-log.md").read_text() == before


def _rows(repo, capsys, *summaries: dict) -> None:
    for summary in summaries:
        assert _record(repo, summary, capsys)[0] == 0


def test_the_gate_passes_with_a_published_row_for_every_target(repo, capsys) -> None:
    _rows(repo, capsys, *(_summary(platform=t) for t in TARGETS))
    rc, err = _gate(repo, capsys)
    assert rc == 0, err


@pytest.mark.parametrize(
    "rows",
    [
        [_summary(platform=TARGETS[0])] * 2 + [_summary(platform=TARGETS[1])],
        [_summary(platform=t) for t in TARGETS[:2]] + [_local(platform=TARGETS[2])],
        [_summary(platform=t, channel_sha256="d" * 64) for t in TARGETS],
        [],
    ],
    ids=["duplicate-platform", "local-row", "previous-serial", "no-rows"],
)
def test_the_gate_refuses(repo, capsys, rows: list[dict]) -> None:
    _rows(repo, capsys, *rows)
    rc, err = _gate(repo, capsys)
    assert (rc, err.split()[0]) == (1, "smoke_not_green")


@pytest.mark.parametrize(
    "change",
    [{"cli_sha": "e" * 40}, {"engine_tag": "v0.27.1"}, {"sha256sums_sha256": "f" * 64}],
    ids=["commit", "engine", "sums"],
)
def test_the_gate_refuses_rows_of_another_candidate(repo, capsys, change: dict) -> None:
    _rows(repo, capsys, *(_summary(platform=t) for t in TARGETS))
    (repo.parent / "candidate.json").write_text(json.dumps(RECORD | change))
    assert _gate(repo, capsys)[0] == 1


def test_committed_seven_cell_rows_are_kept_and_read_as_local(repo, capsys) -> None:
    log = repo / "smoke-log.md"
    old = "".join(
        f"| 2026-12-01 | {'a' * 40} | v0.27.0 | {t} | {SUMS[:16]} | mac-mini | - |\n"
        for t in TARGETS
    )
    log.write_text(log.read_text() + old)
    git(repo, "commit", "-q", "-am", "old rows")
    assert _gate(repo, capsys)[0] == 1
    _rows(repo, capsys, *(_summary(platform=t) for t in TARGETS))
    assert old in log.read_text()
    assert _gate(repo, capsys)[0] == 0


def test_the_gate_counts_only_written_rows_of_the_table(repo, capsys) -> None:
    log = repo / "smoke-log.md"
    rows = "".join(
        f"| 2026-12-04 | {'a' * 40} | v0.27.0 | {t} | {SUMS[:16]} | mac-mini | - "
        f"| published | {DIGEST[:16]} |\n"
        for t in TARGETS
    )
    heading = "## Release candidate smoke\n"
    log.write_text(log.read_text().replace(heading, heading + "\n" + rows))
    git(repo, "commit", "-q", "-am", "rows above the table")
    assert _gate(repo, capsys)[0] == 1
    log.write_text(log.read_text() + rows.replace("2026-12-04", "-").replace("mac-mini", "-/-"))
    assert _gate(repo, capsys)[0] == 1


def test_the_gate_refuses_an_edited_log(repo, capsys) -> None:
    log = repo / "smoke-log.md"
    log.write_text(log.read_text() + "a note under the table\n")
    rc, err = _gate(repo, capsys)
    assert (rc, err.split()[0]) == (1, "smoke_log_edited")


@pytest.mark.parametrize(
    "argv",
    [
        ["--published-gate", "--candidate", "c"],
        ["--published-gate", "summary.json", "--candidate", "c", "--channel", "v"],
        ["--candidate", "c"],
        ["summary.json", "--candidate", "c", "--run", "mac-mini", "--channel", "v"],
    ],
    ids=["no-channel", "gate-with-summary", "no-summary", "channel-without-gate"],
)
def test_gate_and_record_usage(capsys, argv: list[str]) -> None:
    assert record_smoke.main(argv) == 2
    assert "usage" in capsys.readouterr().err
