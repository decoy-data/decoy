"""The shipped log keeps the last 30 days. Older entries are behind the history tag.

The rule: the newest and the oldest dated heading are at most 30 days apart. The window is
measured from the dates in the file, not from today's date, so a test that read the calendar cannot
make it go red on its own. It goes red when a change adds an entry that is more than 30 days newer
than the oldest one, or adds an old entry beneath newer ones. The change then removes the old
entries, which stay in git history and at the tag.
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
