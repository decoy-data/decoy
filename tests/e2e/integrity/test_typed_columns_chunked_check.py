"""The output check on typed columns says the same with the input in chunks as with it whole.

The source spells its values otherwise than the typed form writes them (leading zeros, month/day/
year dates), so a comparison that reads the text instead of the value shows.
"""

from __future__ import annotations

import json
from pathlib import Path

import decoy_engine
import pytest
import yaml
from typer.testing import CliRunner

from decoy.__main__ import app
from tests.csv_sources import csv_source
from tests.keyed_secret import TEST_MASK_SECRET_REF, secret_env

runner = CliRunner()
# The engine reads an input of this many rows, or more, in chunks.
ROWS = 120_000
INTEGER = {
    "logical_type": "integer",
    "parse_format": {"id": "integer/ascii/v1", "signed": True, "bit_width": 64},
}
DATE = {"logical_type": "date", "parse_format": {"id": "date/strptime/v1", "format": "%m/%d/%Y"}}


# The cap is above every value, so this mask leaves the column as it was.
UNCHANGED = {"strategy": "top_code", "provider_config": {"cap": 10**9, "over_label": "over"}}
CHANGED = {"strategy": "hash", "namespace": "n"}


def _pipeline(folder: Path, number_mask: dict) -> Path:
    rows = "".join(f"{i:07d},{1 + i % 12:02d}/{1 + i % 28:02d}/2020,name{i}\n" for i in range(ROWS))
    (folder / "t.csv").write_text("n,d,s\n" + rows, encoding="utf-8")
    config = {
        "version": 2,
        "global_settings": {"seed": 7, "mask_secret_ref": TEST_MASK_SECRET_REF},
        "post_scan": {"integrity": True},
        "sources": {"t": csv_source(folder / "t.csv")},
        "tables": [
            {
                "name": "t",
                "columns": [
                    {"name": "n", **number_mask, **INTEGER},
                    {
                        "name": "d",
                        "strategy": "date_shift",
                        "namespace": "d",
                        "provider_config": {"min_days": 1, "max_days": 9},
                        **DATE,
                    },
                    {"name": "s", "strategy": "hash", "namespace": "s"},
                ],
            }
        ],
        "targets": {"t": {"type": "file", "format": "csv", "path": str(folder / "out.csv")}},
    }
    path = folder / "p.yaml"
    path.write_text(yaml.safe_dump(config, sort_keys=False), encoding="utf-8")
    return path


def _checked(
    folder: Path, monkeypatch: pytest.MonkeyPatch, number_mask: dict, *, whole: bool
) -> tuple:
    """The exit, how often the engine's chunked lane ran, and the report of one run."""
    from decoy_engine.execution import _pipeline_auto_chunk as lane

    folder.mkdir()
    real, read_in_chunks, calls = decoy_engine.run_pipeline, lane.run_auto_chunk, []

    def run(*args: object, **kwargs: object):
        if whole:
            kwargs["auto_chunk"] = False
        return real(*args, **kwargs)

    def spy(*args: object, **kwargs: object):
        calls.append(None)
        return read_in_chunks(*args, **kwargs)

    # A run the check blocks reports no route, so the lane itself says whether it ran.
    monkeypatch.setattr(decoy_engine, "run_pipeline", run)
    monkeypatch.setattr(lane, "run_auto_chunk", spy)
    report = folder / "report.json"
    result = runner.invoke(
        app,
        [
            "run",
            str(_pipeline(folder, number_mask)),
            "--no-native",
            "--json",
            "--integrity-out",
            str(report),
        ],
    )
    monkeypatch.undo()
    assert report.is_file(), result.stdout[:900]
    found = json.loads(report.read_text(encoding="utf-8"))
    # Two fields are about the run, not about what was found: the config fingerprint follows its
    # paths (each run has its own folder), and the time the report was written.
    found.pop("config_sha256")
    found.pop("generated_at")
    return result.exit_code, len(calls), found


@pytest.mark.parametrize(
    ("number_mask", "exit_code"), [(UNCHANGED, 4), (CHANGED, 0)], ids=["blocked", "clean"]
)
def test_the_report_is_the_same_in_chunks_and_whole(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, number_mask: dict, exit_code: int
) -> None:
    def checked(name: str, *, whole: bool) -> tuple:
        for variable, value in secret_env().items():
            monkeypatch.setenv(variable, value)
        return _checked(tmp_path / name, monkeypatch, number_mask, whole=whole)

    exit_chunked, chunked_calls, chunked = checked("chunked", whole=False)
    exit_whole, whole_calls, whole = checked("whole", whole=True)

    assert chunked_calls > 0, "the run did not read in chunks, so this test says nothing"
    assert whole_calls == 0
    assert (exit_chunked, exit_whole) == (exit_code, exit_code)
    assert chunked == whole
