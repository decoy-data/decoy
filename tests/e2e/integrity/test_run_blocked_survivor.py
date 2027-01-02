"""A run the post-scan check blocks: the terminal shows the survivor's share, and no set-aside
file is left behind.

The engine call is replaced by one that stages a set-aside row in the file the CLI placed and
then raises the error the check gives. One column has 1 hit among 4 covered cells that hold a
value (and one empty cell), so the engine's share is 0.25.
"""

from __future__ import annotations

import json
from pathlib import Path
from unittest import mock

import pytest
import yaml
from typer.testing import CliRunner

from decoy.__main__ import app
from decoy.ui.theme import DECOY_THEME
from tests.e2e.integrity._fixtures import default_report, ner_report, write_pipeline
from tests.keyed_secret import secret_env

runner = CliRunner(env={"COLUMNS": "200"})


def _survivor_error() -> Exception:
    from decoy_engine.verification.postmask import PostScanBlockedError, post_scan_verdict

    report = ner_report()
    report["residual_pii"] = [
        {
            **report["residual_pii"][0],
            "column": "email",
            "detector_id": "email",
            "match_rate": 0.25,
            "sample_match_count": 1,
            "source_compared": True,
            "source_identity_rate": None,
            "source": "regex",
            "model": None,
            "message": "column matched 'email' in 1 replaced rows that still hold their source value",
        }
    ]
    report["detectors"] = [{"source": "regex", "model": None}]
    return PostScanBlockedError(report, post_scan_verdict(report, ner_findings="fail"))


def _project(tmp_path: Path) -> tuple[Path, Path]:
    cfg = write_pipeline(tmp_path, post={"integrity": True})
    rows = tmp_path / "masked" / "set-aside.jsonl"
    raw = yaml.safe_load(cfg.read_text(encoding="utf-8"))
    raw["quarantine"] = {"enabled": True, "output_path": str(rows), "triggers": ["mask_error"]}
    cfg.write_text(yaml.safe_dump(raw, sort_keys=False), encoding="utf-8")
    return cfg, rows


def _blocked(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, *flags: str):
    for name, value in secret_env().items():
        monkeypatch.setenv(name, value)
    cfg, rows = _project(tmp_path)

    def engine(*args: object, **kwargs: object) -> object:
        slot = kwargs.get("quarantine_path")
        assert slot, "the CLI placed no file for the set-aside rows"
        Path(str(slot)).write_bytes(b'{"row": 1}\n')
        raise _survivor_error()

    with mock.patch("decoy_engine.run_pipeline", side_effect=engine):
        return rows, runner.invoke(app, ["run", str(cfg), *flags])


def test_the_blocked_run_says_the_share_of_the_covered_cells(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, result = _blocked(tmp_path, monkeypatch)
    assert result.exit_code == 4, result.output
    text = " ".join(result.output.split())
    assert "25% of the covered cells still hold a email value from the source" in text, text
    report = json.loads(default_report(tmp_path).read_text(encoding="utf-8"))
    (finding,) = report["residual_pii"]
    assert finding["match_rate"] == 0.25


def test_a_blocked_run_with_a_row_to_set_aside_leaves_no_file_of_rows(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    rows, result = _blocked(tmp_path, monkeypatch)
    assert result.exit_code == 4, result.output
    assert default_report(tmp_path).is_file()
    assert not rows.exists()
    left = [p.name for p in tmp_path.rglob("*") if "set-aside" in p.name or p.suffix == ".jsonl"]
    assert left == [], left


def test_the_report_table_shows_the_share_apart_from_the_source_rate() -> None:
    import io
    from types import SimpleNamespace

    from rich.console import Console

    from decoy.ui.summary import render_residual_pii

    out = io.StringIO()
    state = SimpleNamespace(console=Console(file=out, width=200, theme=DECOY_THEME))
    render_residual_pii(state, _survivor_error().report["residual_pii"])
    text = " ".join(out.getvalue().split())
    assert "Hit share" in text and "25%" in text, text


def _finding(**over: object) -> dict:
    return {**_survivor_error().report["residual_pii"][0], **over}


def test_a_failed_finding_of_the_ordinary_scan_gets_no_survivor_line() -> None:
    """Ten email cells in the output, six of them equal to the source: the detector found them in
    every cell (`match_rate` 1.0), and only the identity rate (0.6) is about the source."""
    from decoy.cli.io._integrity_report import survivor_lines

    scan = _finding(match_rate=1.0, sample_match_count=10, source_identity_rate=0.6)
    assert survivor_lines({"residual_pii": [scan]}) == []


@pytest.mark.parametrize(
    "rate,said",
    [
        (0.001, "less than 1%"),
        (0.999, "more than 99%"),
        (0.99, "99%"),
        (0.25, "25%"),
        (1.0, "100%"),
    ],
)
def test_a_small_or_a_near_total_share_is_never_rounded_to_a_false_one(
    rate: float, said: str
) -> None:
    import io
    from types import SimpleNamespace

    from rich.console import Console

    from decoy.cli.io._integrity_report import survivor_lines
    from decoy.ui.summary import render_residual_pii

    finding = _finding(match_rate=rate)
    (line,) = survivor_lines({"residual_pii": [finding]})
    assert f": {said} of the covered cells" in line, line
    out = io.StringIO()
    render_residual_pii(
        SimpleNamespace(console=Console(file=out, width=200, theme=DECOY_THEME)), [finding]
    )
    assert said in out.getvalue()
