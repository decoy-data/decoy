"""The shipped log keeps the last 30 days. Older entries are behind the history tag.

The window is measured from the newest entry of the file, not from today's date. A test that read
the calendar would go red on its own. This one can only go red for a pull request that adds an
entry newer than the oldest one by more than 30 days, and that pull request removes the old ones.
"""

from __future__ import annotations

import datetime
import re
from pathlib import Path

LOG = Path(__file__).resolve().parents[3] / "docs" / "RECENTLY-SHIPPED.md"
WINDOW_DAYS = 30
HEADING = re.compile(r"^## (\d{4}-\d{2}-\d{2})", re.MULTILINE)


def dated_headings(text: str) -> list[datetime.date]:
    return [datetime.date.fromisoformat(d) for d in HEADING.findall(text)]


def window_findings(text: str, days: int = WINDOW_DAYS) -> list[str]:
    dates = dated_headings(text)
    if not dates:
        return ["the shipped log has no dated section"]
    newest, oldest = max(dates), min(dates)
    if (newest - oldest).days > days:
        return [f"the log spans {(newest - oldest).days} days ({oldest} to {newest}); keep {days}"]
    return []


def test_the_shipped_log_holds_at_most_30_days() -> None:
    assert window_findings(LOG.read_text(encoding="utf-8")) == []


def test_the_log_says_where_older_entries_are() -> None:
    assert "docs-history-2026-12" in LOG.read_text(encoding="utf-8")


def test_a_section_30_days_before_the_newest_is_kept() -> None:
    assert window_findings("## 2026-12-28\n\n## 2026-11-28\n") == []


def test_a_section_31_days_before_the_newest_fails() -> None:
    assert window_findings("## 2026-12-28\n\n## 2026-11-27\n")


def test_the_result_does_not_depend_on_the_calendar() -> None:
    text = "## 2026-01-05\n\n## 2026-01-01\n"
    assert window_findings(text) == []


def test_a_file_without_a_dated_section_fails() -> None:
    assert window_findings("# Recently shipped\n") != []
