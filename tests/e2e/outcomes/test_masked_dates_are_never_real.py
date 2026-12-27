"""Issue 68: a masked date is never the real one."""

from __future__ import annotations

import json
import random
from datetime import date, timedelta
from pathlib import Path

import pandas as pd
import pytest
import yaml
from typer.testing import CliRunner

from decoy.__main__ import app

runner = CliRunner()


@pytest.fixture(autouse=True)
def _folder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("DECOY_MASK_SECRET", "6f" * 32)


def _dates(count: int, seed: int) -> list[str]:
    rng = random.Random(seed)
    return [
        (date(2000, 1, 1) + timedelta(days=rng.randrange(9000))).isoformat() for _ in range(count)
    ]


def _mask(values: list[str], rule: dict[str, object]) -> pd.Series:
    """Run a one-column pipeline with `rule` and return the masked column."""
    pd.DataFrame({"value": values}).to_csv("in.csv", index=False)
    cfg = {
        "version": 2,
        "global_settings": {"mask_secret_ref": "env:DECOY_MASK_SECRET"},
        "sources": {"t": {"type": "file", "format": "csv", "has_header": True, "path": "./in.csv"}},
        "tables": [{"name": "t", "columns": [{"name": "value", **rule}]}],
        "targets": {"t": {"type": "file", "format": "csv", "path": "./out.csv"}},
    }
    Path("pipeline.yaml").write_text(yaml.safe_dump(cfg, sort_keys=False))
    result = runner.invoke(app, ["run", "pipeline.yaml", "--json"])
    assert result.exit_code == 0, result.output
    (written,) = json.loads(result.stdout)["outputs"]
    out = pd.read_csv(written["path"], dtype=str, keep_default_na=False)["value"]
    assert len(out) == len(values)
    return out


def _date_rule(strategy: str, **options: object) -> dict[str, object]:
    return {
        "strategy": strategy,
        "namespace": "dates",
        "provider_config": {**options, "date_format": "%Y-%m-%d"},
    }


@pytest.mark.parametrize(
    "window",
    [{"min_days": -30, "max_days": 30}, {"jitter_days": 15}],
    ids=["window", "jitter"],
)
def test_shifted_dates_are_never_the_source_date(window: dict[str, int]):
    """date_shift leaves no cell holding its source date."""
    source = _dates(5000, 68)
    out = _mask(source, _date_rule("date_shift", **window))
    kept = int((out == pd.Series(source)).sum())
    assert kept == 0, f"{kept} of {len(source)} cells kept their date"


BUCKETS = {
    "week": lambda day: day.isocalendar()[:2],
    "month": lambda day: (day.year, day.month),
    "quarter": lambda day: (day.year, (day.month - 1) // 3),
}


@pytest.mark.parametrize("bucket", BUCKETS)
def test_perturbed_dates_differ_and_stay_in_their_bucket(bucket: str):
    """bucket_perturb gives another date in the same week, month or quarter."""
    source = _dates(5000, 69)
    out = _mask(source, _date_rule("bucket_perturb", bucket=bucket))
    of = BUCKETS[bucket]
    kept = int((out == pd.Series(source)).sum())
    left = sum(
        of(date.fromisoformat(old)) != of(date.fromisoformat(new))
        for old, new in zip(source, out, strict=True)
    )
    assert (kept, left) == (0, 0), (
        f"{kept} of {len(source)} cells kept their date, {left} left their {bucket}"
    )


def test_text_mask_defaults_leave_no_source_date_in_the_text():
    """text_mask with no options leaves neither of a sentence's dates in it.

    It has no detector for a date in free text, so its default blanks the words it does not know.
    """
    born, seen = _dates(500, 70), _dates(500, 71)
    source = [f"born {a}, seen {b}" for a, b in zip(born, seen, strict=True)]
    out = _mask(source, {"strategy": "text_mask"})
    kept = sum(a in text or b in text for a, b, text in zip(born, seen, out, strict=True))
    assert kept == 0, f"{kept} of {len(source)} sentences kept a source date"
